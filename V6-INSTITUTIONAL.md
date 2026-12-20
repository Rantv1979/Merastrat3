# V6 — Institutional Decision Engine (simple terms first)

Paper/research only. Nothing here places orders. Profitability is UNPROVEN
until 200+ forward paper trades under frozen rules.

## The simple idea
V5 asked: "Do the indicators say buy?" V6 asks seven questions in order,
and any critical "no" or "I don't know" means **NO-TRADE**:

| Layer | Question it answers |
|---|---|
| 1 Regime | What kind of day is it — trend, range, volatile, unclear? |
| 2 Location / auction | Where has price been accepted (POC/VAH/VAL, VWAP, initial balance)? Is a breakout holding or failing? |
| 3 Participation | Is observable buying/selling pressure supporting the move? (OFI-lite snapshot imbalance, breadth) |
| 4 Options intelligence | IV percentile/skew/term structure, OI positioning, futures basis — context, never a trigger alone |
| 5 Setup validation | Does a named setup fit this regime and location? |
| 6 Execution quality | Does the idea survive spread, slippage and charges? |
| 7 Risk & audit | Sizing, daily stop, correlated caps — and is everything journalled? |

The evidence score /100 is **NOT a probability**. 80/100 does not mean 80%
chance of winning. Calibration buckets (decision_engine.calibration) will
show what each score band actually delivered once journal data exists.

## What the external review got right — and what we changed differently
Right, and implemented:
- Missing IV was silently treated as average (50th percentile). Fixed
  fail-closed: unknown IV scores 0 volatility evidence, naked premium is
  banned, debit spread or NO-TRADE only.
- A real crash bug in paper-book closing when the stop field was missing
  (schema drift sl vs sl_now). Fixed with regression tests.
- OI desk must run on live labelled data, not a demo chain. Wired via a
  session-state bridge from the Kite chain tab (source + fetch time + age
  shown; stale >7 min blocks paper intents; DEMO intents cannot be journalled).
- One timestamped data schema with freshness gates; stale critical data vetoes.
- Auction/volume-profile, liquidity acceptance, futures basis, options
  volatility, execution-quality (implementation shortfall) measurement.
- Validation: walk-forward, ablation, cost stress 1x/2x/3x, regime breakdown,
  calibration — a filter that only makes the scanner quieter is not an improvement.

Where we disagree or limit scope (documented, deliberate):
- **OFI-lite is not institutional order detection.** With 5-level depth
  snapshots we measure snapshot imbalance only. True OFI needs timestamped
  incremental book events; displayed depth can be cancelled. The module
  refuses single snapshots and labels itself accordingly.
- **No dealer-gamma / GEX claims.** Aggregate OI cannot identify who holds
  positions or how they hedge; we report positioning context only.
- **Research signals don't trade.** Trend continuation, failed-auction
  reversal, VWAP reversion and volatility expansion return labelled
  RESEARCH signals for forward measurement, not entries.
- Renko remains confirmation-only (negative standalone evidence), calendar
  remains a range/theta structure, naked buying stays banned on
  volatile/event/expiry days and on unknown IV.

## New modules
- `market_data.py` — measurement schema, freshness gates (quote 15s, OI 420s,
  heatmap 360s), quality score, fail-closed helper; wired through
  `unified_adapter.attach_data_quality` into the router veto.
- `auction_engine.py` — POC/VAH/VAL (70% value area), initial balance,
  VWAP deviation, value migration, liquidity map, acceptance classifier
  (attempt/rejection/sustained/failed), 4 research signals.
- `orderflow_engine.py` — OFI-lite snapshot imbalance, spread expansion,
  replenishment; insufficient-data refusal.
- `futures_intelligence.py` — basis, annualised basis, OI/price quadrant,
  spot-futures divergence.
- `options_volatility.py` — IV percentile/rank, skew, term structure,
  IV vs realised, theta/gamma summary; unknown fails closed.
- `execution_quality.py` — decision price vs fill, spread cost, slippage,
  implementation shortfall (Rs + bps); journalled additively on paper close.
- `decision_engine.py` — 7 layers PASS/FAIL/UNKNOWN, critical-layer rule,
  layer table, score calibration buckets.
- `validation.py` — walk-forward splits, ablation with CI, cost stress,
  regime breakdown.

## Try it
```
python trading_agent.py institutional-demo   # synthetic day, all 7 layers
python test_institutional_v6.py             # 29 checks
streamlit run trading_app_updated.py        # tab 04 = institutional dashboard
```

## Validation protocol (unchanged discipline)
Freeze constants. Collect forward paper trades incl. every NO-TRADE and
rejection with layer states. Judge at 200+ trades: net expectancy R with
confidence interval, profit factor, max drawdown, MAE/MFE, cost sensitivity
1x/2x/3x, regime breakdown, calibration by score bucket, ablation of each
new layer vs the v5 baseline. Kill any component that doesn't improve net
expectancy out-of-sample. One good Monday proves nothing.
