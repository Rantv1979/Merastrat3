# Backtest analysis — Renko ORB & Opening Candle (uploaded results, Dec 2026)

Paper trading / research only. Not financial advice. All figures recomputed directly from the
uploaded CSVs (`renko_orb_backtest.csv`, `opening_candle_backtest.csv`). Option P&L in both
files is an estimate (index points × assumed delta 0.50), not real option fills — real results
with bid/ask spreads, theta and IV changes will differ, usually for the worse.

---

## 1. Renko ORB (15-min Renko breakout) — 758 trades

Period 2025-12-23 → 2026-12-18 · 4 indices · fixed 20-point brick · ATM, delta 0.50 ·
cost assumed 2.0 option points/trade.

| Metric | Value |
|---|---|
| Trades | 758 |
| Win rate (net) | 38.1% (289/758) |
| Profit factor (net) | 0.895 |
| Gross estimated option points | **−634** |
| Cost (2 pts × 758) | −1,516 |
| **Net option points** | **−2,150** |
| Mean net / trade | −2.84 pts |
| Mean R (net / gross / cost) | −0.085R / −0.019R / −0.066R |
| Max drawdown (cumulative net pts) | −3,630 pts |

### By index — every index loses net

| Index | n | Win% | PF | Gross pts | Net pts | Mean R |
|---|---|---|---|---|---|---|
| BANKEX | 187 | 35.3% | 0.810 | −796 | **−1,170** | −0.118 |
| BANKNIFTY | 185 | 37.8% | 0.854 | −380 | −750 | −0.080 |
| NIFTY | 188 | 41.5% | 0.933 | +243 | −133 | −0.082 |
| SENSEX | 198 | 37.9% | 0.986 | +299 | −97 | −0.061 |

### By month — regime-dependent, not a steady edge

| Month | n | Win% | PF | Net pts | Mean R |
|---|---|---|---|---|---|
| 2025-12 | 21 | 42.9% | 0.974 | −13 | +0.022 |
| 2026-01 | 67 | 26.9% | 0.561 | −838 | −0.384 |
| 2026-02 | 64 | 35.9% | 0.914 | −145 | −0.155 |
| 2026-03 | 44 | 40.9% | 1.017 | +18 | −0.032 |
| 2026-04 | 72 | 48.6% | 1.207 | +351 | +0.204 |
| 2026-05 | 54 | 40.7% | 1.166 | +246 | +0.007 |
| 2026-06 | 70 | 34.3% | 0.715 | −604 | −0.198 |
| 2026-07 | 67 | 37.3% | 0.861 | −277 | −0.105 |
| 2026-08 | 70 | 27.1% | 0.465 | −1,091 | −0.424 |
| 2026-09 | 52 | 44.2% | 1.112 | +140 | +0.097 |
| 2026-10 | 72 | 31.9% | 0.721 | −544 | −0.218 |
| 2026-11 | 62 | 45.2% | 1.013 | +22 | +0.106 |
| 2026-12 | 43 | 51.2% | 1.546 | +584 | +0.271 |

Good months exist (Apr, Dec) but bad months are bigger. This pattern — a few strong
trend months, long bleeding stretches — is typical of breakout systems without a
regime/day-selection filter.

### Subgroups (in-sample observations — hypotheses, NOT proven filters)

| Subgroup | n | Net pts | Mean R |
|---|---|---|---|
| Entry 09:xx | 527 | −2,452 | −0.113 |
| Entry 10:xx | 226 | +458 | +0.003 |
| Entry 11:xx | 5 | −156 | −1.097 |
| First-15m range Q1 (smallest, 0.15–0.33%) | 190 | −1,084 | −0.204 |
| First-15m range Q2 (0.33–0.46%) | 189 | −977 | −0.106 |
| First-15m range Q3 (0.46–0.62%) | 189 | −284 | −0.037 |
| First-15m range Q4 (largest, >0.62%) | 190 | +195 | +0.006 |
| Stop from prev-day level | 71 | −1,040 | −0.310 |
| Stop from range | 81 | −86 | −0.060 |
| Stop from swing | 606 | −1,025 | −0.078 |
| Target = swing level | 249 | −1,349 | −0.169 |
| Target = RR fallback | 450 | −951 | −0.068 |
| Target = prev-day level | 59 | +149 | +0.140 |
| LONG/CE | 382 | −1,516 | −0.088 |
| SHORT/PE | 376 | −635 | −0.082 |

**Warning:** these subgroups were found by looking at the same data that would judge them.
With this many slices, some will look good by chance. Treat them as hypotheses to test on
forward data (v3 ships them as a clearly-labelled research preset), not as proven filters.

### Diagnosis — signal problem AND cost problem

1. **The signal itself is slightly negative before costs** (gross −634 pts, −0.019R).
   Costs (−0.066R/trade) then triple the loss. Fixing costs alone cannot save it;
   fixing the signal alone cannot either — both must improve.
2. **Early entries are the bleed.** 70% of trades enter in the 09:xx hour at −0.113R;
   10:xx entries are roughly breakeven (+0.003R). The first brick out of a small opening
   range is mostly noise.
3. **Small-range days are toxic.** When the first 15 minutes move little (Q1), breakouts
   fail at −0.204R. The system needs day selection: only trade when the opening range
   shows real movement. This matches the external evidence (ORB edge lives in selection,
   not in the breakout line).
4. **Fixed 20-point brick is a scaling artefact.** 20 pts = 0.078% of NIFTY (~25,750)
   but only 0.024% of SENSEX (~85,000) — SENSEX/BANKEX bricks trigger on noise three
   times smaller in percentage terms. BANKEX, the worst performer, is exactly where this
   bites. v3 adds a percentage-scaled brick (~0.08% of spot for every index).
5. **Sample size is adequate** (758 trades) — this verdict is trustworthy: as configured,
   Renko ORB has no edge. That is useful knowledge, not failure.

---

## 2. Opening Candle — Reverse v2 — only 16 trades in a year

Period of trades 2025-12-29 → 2026-11-19 · BANKEX 7, BANKNIFTY 6, SENSEX 3, **NIFTY 0**.

| Metric | Value |
|---|---|
| Trades | 16 |
| Win rate | 56.2% (9/16) |
| Profit factor (net) | 0.892 |
| Gross estimated option points | +21.9 |
| Net after 2-pt cost | **−10.1** |
| Avg win / avg loss (net) | +9.31 / −13.41 pts |
| Mean R (net) | −0.073R |

### Diagnosis — sample-size problem first, economics second

1. **16 trades proves nothing either way.** The win-rate error bar at n=16 is roughly
   ±24 percentage points. A year of testing produced no statistical power — that is the
   main defect, ahead of profitability.
2. **Why so few? Filters multiply.** Reverse v2 stacks: near-pivot ≤0.08%, first-candle
   (1-minute!) range ≥0.22%, Fib-0.5 confirmation entry, 09:30 cutoff, reward ≥3× cost,
   daily cap 2, stop after 2 losses. Each is defensible alone; together they reject
   ~99% of index-days. Zero NIFTY trades in a year is the symptom.
3. **1:1 stop/target cannot pay costs.** Gross avg win ≈ +11.3 vs gross avg loss ≈ −11.4
   (a fair coin), so the 2-pt cost flips expectancy negative. At the observed avg
   win/loss, breakeven needs a ~59% win rate; 56% at n=16 is indistinguishable from luck.
   Either the win rate must be genuinely higher (better selection) or targets must be
   larger than stops — costs make "fair" trades losing trades.
4. **v3 response:** a funnel diagnostic showing exactly which filter kills how many
   candidates, plus a wider "Reverse v3 (research)" preset (near 0.15%, range 0.12%,
   cutoff 10:00) whose purpose is generating a judgeable sample — explicitly **not**
   claimed profitable. Reverse v2 is kept unchanged for comparison.

---

## 3. Calendar spread screenshot — why it looked unreasonable

Recommended: SELL 25,750 CE 22 Dec + BUY 25,750 CE 29 Dec, debit ₹6,497/lot,
15 lots, capital at risk ≈ ₹97,455 of a ~₹1,00,000 budget. Estimated P&L at near expiry:
flat +₹5,337, −1%/+1% −₹1,341/+₹454, −3%/+3% −₹6,032/−₹3,928. OI view: BULLISH.

Problems, in order of severity:

1. **Sizing uses ~97% of the budget.** Lots = floor(budget ÷ debit). One calendar trade
   should risk a small fraction of capital (v3 default: max 10% of budget), not nearly
   all of it. The debit being "the most you can lose" does not make losing it acceptable.
2. **CE and PE calendars at the same strike/expiries are near-duplicates** (put-call
   parity) listed as separate candidates. They are the same economics twice; v3 dedupes.
3. **Ranking ignores friction.** Four legs round-trip (entry + exit) pay spread and
   charges on every leg; none was deducted from scenario P&Ls. On a ₹6,497 debit,
   realistic 4-leg friction is a meaningful percentage of the flat-market estimate.
4. **IV term structure ignored.** A calendar profits when near-expiry IV falls relative
   to far-expiry IV. If far IV is already higher than near IV, you are paying up for
   volatility; the estimate assumed IV unchanged, which flatters the flat scenario
   (+82% on debit). v3 computes near/far IV and warns/penalises paying up.
5. **View mismatch.** OI view BULLISH, but a calendar earns when the index stays near
   the strike — a range-bound trade. The panel noted this in small print while still
   recommending it. v3 surfaces the mismatch and adds a **no-trade gate**: if the best
   candidate's after-friction scenario P&L per rupee at risk is below threshold, the
   recommendation is NO TRADE, not the least-bad calendar.

---

## 4. Bottom line

| System | Main problem | Evidence strength | v3 action |
|---|---|---|---|
| Renko ORB | Signal slightly negative + costs; early/small-range entries; unscaled brick | Strong (n=758) | Scaled brick, range filter + later cutoff as research preset, expectancy/PF/cost-sensitivity reporting |
| Opening Candle Reverse v2 | Filters stack → 16 trades/year → no statistical power; 1:1 RR can't pay costs | None (n=16) | Funnel diagnostics + wider research preset to generate sample |
| Calendar spread | 97%-of-budget sizing, duplicates, no friction/IV/no-trade logic | Structural (by inspection) | 10%-risk sizing, 4-leg friction, IV term-structure warning, dedupe, no-trade gate |

None of the v3 research presets is claimed profitable. They exist to generate honest,
judgeable samples. Promote nothing to real money without ≥200 forward paper trades per
setup under frozen rules, expectancy after real bid/ask fills, and the kill/promote
criteria in the R&D plan.
