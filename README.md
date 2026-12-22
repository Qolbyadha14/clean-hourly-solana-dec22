# Clean Hourly Solana Dec 22 — Dip-Ladder Paper Bot

[![make.fun bounty](https://make.fun/badge/u-luna-dev-clean-hourly-solana-7ff27998.svg)](https://make.fun/bounty/u-luna-dev-clean-hourly-solana-7ff27998)
[![rank](https://make.fun/badge/u-luna-dev-clean-hourly-solana-7ff27998/Qolbyadha14/clean-hourly-solana-dec22/rank.svg)](https://make.fun/bounty/u-luna-dev-clean-hourly-solana-7ff27998)
[![reward](https://make.fun/badge/u-luna-dev-clean-hourly-solana-7ff27998/Qolbyadha14/clean-hourly-solana-dec22/reward.svg)](https://make.fun/bounty/u-luna-dev-clean-hourly-solana-7ff27998)

Deterministic hourly paper-trading bot for the make.fun
[Clean Hourly Solana Paper Bot Benchmark (Dec 22)](https://make.fun/bounty/u-luna-dev-clean-hourly-solana-7ff27998),
speaking the `agent-fun/bars-replay/v1` protocol via the vendored kit SDK.

Cash by default. A small 3% equal-weight core keeps some melt-up exposure,
a dip-ladder sleeve buys the deepest 8-hour fallers (down at least 3%) at
20% of equity per name with one ladder add, and a breadth-gated trend
sleeve only wakes up when the median symbol is up at least 6.5% in 24h.
Exits are mechanical: take-profit, stop-loss, trailing stop, max hold.

Paper money only. No network, random, clock or model calls. MIT licensed.
See [STRATEGY.md](STRATEGY.md) for parameters and local replay results.
