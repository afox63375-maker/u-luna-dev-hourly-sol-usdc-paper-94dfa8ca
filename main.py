"""Half-weight exact mix with a causal washout rider.

Strategy (deterministic, causal, standard library only):

* Base book: every symbol in the universe carries an exact target weight of
  7% of equity (49% invested across the seven symbols, the rest in cash).
  The book is rebalanced back to those exact weights whenever a position
  drifts more than 0.25% of equity away from its target, which harvests
  cross-sectional volatility without churning on noise smaller than the
  round-trip cost (10 bps fee + 5 bps slippage + pool impact).
* Washout rider: when a symbol's close is at least 5% below its close
  24 bars earlier, its target weight is raised by 8 percentage points per
  bar for as long as the washout condition holds, up to a 24.9% cap
  (inside the 25% weight cap).  The extra weight is funded from the cash
  reserve, so a broad sell-off deploys the reserve into the washed-out
  names in tranches instead of all at once.
* Rider exit: the extra weight is removed when the symbol has bounced 3%
  from the close that first triggered the rider, when 24 bars have passed
  since that trigger, or when it has fallen a further 7% (the washout is
  a trend, not a dip).  The base weight is always kept.

All decisions use only closes up to and including the current bar, integer
basis-point arithmetic, and no clock, environment, network or randomness,
so the two graded executions produce identical action logs.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

BPS = 10_000
BASE_WEIGHT_BPS = 700          # exact base target per symbol: 7% of equity
TRANCHE_BPS = 800              # rider adds 8 points of target per washout bar
MAX_TARGET_BPS = 2_490         # stay inside the 2_500 bps weight cap
MAX_TOTAL_BPS = 9_900          # never target more than 99% invested
REBALANCE_MIN_BPS = 25         # ignore drift under 0.25% of equity
LOOKBACK_BARS = 24             # washout measured over the trailing day
WASHOUT_DROP_BPS = 500         # trigger at -5% over the lookback
TAKE_PROFIT_BPS = 300          # rider exits after a +3% bounce
STOP_LOSS_BPS = 700            # rider exits after a further -7% fall
RIDER_MAX_BARS = 24            # rider exits after one day regardless
MAX_SLIPPAGE_BPS = 350         # refuse fills gapping >3.5% from the close


class WashoutRider:
    """Per-symbol rider state plus the close history the signals need."""

    def __init__(self, symbols):
        self.symbols = list(symbols)
        self.closes = {symbol: [] for symbol in self.symbols}
        self.boost_bps = {symbol: 0 for symbol in self.symbols}
        self.trigger = {}  # symbol -> (seq, close) of the first washout bar

    def observe(self, state):
        for symbol in self.symbols:
            close = state.close(symbol)
            if close is not None:
                self.closes[symbol].append(close)

    def _rider_expired(self, state, symbol, close):
        seq, entry_close = self.trigger[symbol]
        if state.seq - seq >= RIDER_MAX_BARS:
            return True
        if close * BPS >= entry_close * (BPS + TAKE_PROFIT_BPS):
            return True
        if close * BPS <= entry_close * (BPS - STOP_LOSS_BPS):
            return True
        return False

    def _update_riders(self, state):
        for symbol in self.symbols:
            history = self.closes[symbol]
            if not history:
                continue
            close = history[-1]
            if symbol in self.trigger and self._rider_expired(state, symbol, close):
                del self.trigger[symbol]
                self.boost_bps[symbol] = 0
            if len(history) > LOOKBACK_BARS:
                day_ago = history[-1 - LOOKBACK_BARS]
                if close * BPS <= day_ago * (BPS - WASHOUT_DROP_BPS):
                    room = MAX_TARGET_BPS - BASE_WEIGHT_BPS - self.boost_bps[symbol]
                    if room > 0:
                        self.boost_bps[symbol] += min(TRANCHE_BPS, room)
                    if symbol not in self.trigger:
                        self.trigger[symbol] = (state.seq, close)

    def targets_bps(self):
        targets = {
            symbol: min(MAX_TARGET_BPS, BASE_WEIGHT_BPS + self.boost_bps[symbol])
            for symbol in self.symbols
        }
        total = sum(targets.values())
        if total > MAX_TOTAL_BPS:
            targets = {
                symbol: weight * MAX_TOTAL_BPS // total
                for symbol, weight in targets.items()
            }
        return targets


def _sell_qty(state, symbol, value_units, held_qty):
    """Quantity worth about value_units at the latest close, capped at held."""
    info = state.symbols[symbol]
    close = state.close(symbol)
    if close is None or close <= 0 or held_qty <= 0:
        return 0
    quote_scale = state.hello["capital"]["quote_scale"]
    qty = (
        value_units
        * 10 ** (info["qty_scale"] + info["price_scale"])
        // (close * 10 ** quote_scale)
    )
    return min(qty, held_qty)


def build_orders(state, rider):
    """Orders that move every position to its exact target weight.

    Sells are listed before buys; a sell's proceeds never fund a buy in the
    same reply, so buys are sized against the cash already on hand and any
    shortfall simply waits for the next bar, when the proceeds have landed.
    """
    equity = state.equity
    if equity <= 0:
        return []
    min_trade = max(1_000_000, equity * REBALANCE_MIN_BPS // BPS)
    targets = rider.targets_bps()

    deltas = {}
    for symbol in rider.symbols:
        held = state.positions.get(symbol)
        current = state.value(symbol, held.qty) if held else 0
        deltas[symbol] = equity * targets[symbol] // BPS - current

    orders = []
    for symbol in rider.symbols:
        if deltas[symbol] < -min_trade:
            held = state.positions.get(symbol)
            qty = _sell_qty(state, symbol, -deltas[symbol], held.qty if held else 0)
            if qty > 0:
                orders.append(
                    {
                        "side": "sell",
                        "symbol": symbol,
                        "qty": qty,
                        "max_slippage_bps": MAX_SLIPPAGE_BPS,
                    }
                )

    cash = state.cash
    for symbol in rider.symbols:
        if deltas[symbol] > min_trade and cash >= 1_000_000:
            notional = min(deltas[symbol], cash)
            orders.append(
                {
                    "side": "buy",
                    "symbol": symbol,
                    "notional_quote_units": notional,
                    "max_slippage_bps": MAX_SLIPPAGE_BPS,
                }
            )
            cash -= notional
    return orders


def main():
    rider = None

    def on_hello(state):
        nonlocal rider
        rider = WashoutRider([entry["symbol"] for entry in state.hello["symbols"]])

    def on_batch(state, batch):
        rider.observe(state)
        if state.warming_up:
            return []
        rider._update_riders(state)
        return build_orders(state, rider)

    makefun_bars.run(on_batch, on_hello=on_hello)


if __name__ == "__main__":
    main()
