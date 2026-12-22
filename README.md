[![make.fun](https://make.fun/badge/u-luna-dev-hourly-sol-usdc-paper-94dfa8ca.svg)](https://make.fun/bounty/u-luna-dev-hourly-sol-usdc-paper-94dfa8ca)
[![rank](https://make.fun/badge/u-luna-dev-hourly-sol-usdc-paper-94dfa8ca/afox63375-maker/u-luna-dev-hourly-sol-usdc-paper-94dfa8ca/rank.svg)](https://make.fun/bounty/u-luna-dev-hourly-sol-usdc-paper-94dfa8ca/leaderboard)
[![reward](https://make.fun/badge/u-luna-dev-hourly-sol-usdc-paper-94dfa8ca/afox63375-maker/u-luna-dev-hourly-sol-usdc-paper-94dfa8ca/reward.svg)](https://make.fun/bounty/u-luna-dev-hourly-sol-usdc-paper-94dfa8ca/leaderboard)

# Half-Weight Exact Mix with Washout Rider

A deterministic hourly paper-trading bot for the make.fun
`agent-fun/bars-replay/v1` harness, written in Python (standard library
only) on top of the vendored `makefun_bars` shim in `vendor/`.

## Strategy

The book has two layers, both expressed as exact target weights per symbol
and rebalanced whenever a position drifts more than 0.25% of equity from
its target — a band wide enough that a rebalance is worth more than the
round-trip cost (10 bps fee, 5 bps slippage, plus pool price impact),
which the bot respects by refusing any fill that gaps more than 3.5% from
the decision close.

- **Exact-weight base.** Each of the seven symbols (FARTCOIN, JITOSOL,
  POPCAT, RAY, SOL, WETH, WIF) carries a 7% target weight, so 49% of the
  $10,000 paper capital is invested and 51% is held as a cash reserve.
  Keeping the mix exact harvests cross-sectional volatility, and the cash
  reserve keeps drawdown roughly half of a fully invested book in a broad
  sell-off while still participating in a rising window.
- **Causal washout rider.** When a symbol closes at least 5% below its
  close 24 bars earlier, its target weight rises by 8 percentage points
  per bar for as long as that condition holds, capped at 24.9% (inside
  the 25% weight cap) and funded from the cash reserve. A broad washout
  therefore deploys the reserve into the beaten-down names in tranches
  rather than in one print. The extra weight comes off again when the
  symbol bounces 3% from the first triggering close, after 24 bars, or
  after a further 7% fall (a trend, not a dip); the 7% base is kept
  throughout. Total targeted exposure never exceeds 99%.

Every signal uses only closes up to the current bar, all arithmetic is in
integer basis points, and the bot reads no clock, environment, network or
randomness, so its two graded executions produce identical action logs.

## Layout

- `main.py` — the strategy and order construction.
- `vendor/makefun_bars.py` — the make.fun bars-replay Python shim.
- `LICENSE` — MIT.
