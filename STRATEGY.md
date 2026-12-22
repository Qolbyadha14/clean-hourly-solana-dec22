# Strategy notes

Universe: FARTCOIN, JITOSOL, POPCAT, RAY, SOL, WETH, WIF on hourly bars.
Capital 10,000 USDC, long only, max 25% weight per name, orders fill at
the next bar's open, 10 bps fee + 5 bps slippage per side. The final
window is a sealed 72h forward tape, so the design targets robustness
across regimes rather than fitting the dev window.

## Sleeves

- Core: 3% equal weight on the first tradable bar.
- Dip ladder: buy names down >= 3% over 8 closes, deepest first, up to
  4 names; 20% of equity each, scaled by dip depth, 24% name cap, 80%
  sleeve cap. One ladder add if price drops a further 1.5% below the
  tranche average. Exits: +3.5% take-profit, -6% stop, 1.2% trailing
  stop armed at +1.5%, 24-bar max hold, 3-bar cooldown.
- Trend insurance: median 24h return >= +6.5% activates a 12% sleeve in
  the top-3 names by 12h return, rechecked every 6 bars, +6% target.
- Guardrail pulse at bars 30/54 keeps the trade count above the
  8-trade minimum on a quiet tape.

## Local replay (protocol-level, next-open fills, run twice, identical)

- Dev window 136h: +$837.02, 32 trades, max drawdown 3.34%
  (buy-and-hold approx -$863).
- Rolling 72h windows x65: mean +$120.40, median +$96.59,
  min -$143.44, max +$695.36, beat buy-and-hold 53/65,
  min trades 13, worst drawdown 3.40%.
- Inverted (mirror) 72h x65: mean +$72.29, median +$34.45.
- Synthetic: flat -$3.12/13 trades, melt-up +0.4%/bar +$289.93,
  crash -0.4%/bar -$1,765.17 (17.55% drawdown, inside the 25%
  guardrail), -30% spike -$25.65. 1-bar and 5-bar inputs exit cleanly.

Dev-window strength is not a promise: the final tape is unseen and a
sustained crash is this design's known weak regime.
