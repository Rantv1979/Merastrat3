# Intra-Option-Strategy v2 — what changed, and how good is it now?

Paper trading / research only. Nothing here is financial advice, and no version of
this code sends broker orders.

## The honest headline

v2 does **not** claim the strategy is now profitable. Profitability is **UNPROVEN**
until at least **200 forward paper trades per setup** are collected with the frozen
v2 rules (honest fills, risk caps, time stops) and judged after costs.

What v2 does is fix the measuring instruments. The audit found the old system
measured itself optimistically: fills at LTP (spread never paid), a stale-ATM bug,
no portfolio risk cap across correlated indices, no time stop against theta, and
evidence gates that approved strategies on 5 trades. v2 makes paper results
*trustworthy* — which means they will initially look **worse**. That is the point:
a smaller honest number you can act on beats a bigger fictional one.

## Worked example: old vs new friction

Synthetic quote: bid ₹99.25 / ask ₹100.75 / LTP ₹100 (1.5% spread, qty 65):

| | Old model | v2 |
|---|---|---|
| Entry fill | ₹100.00 (LTP) | ₹100.75 (ask) |
| Exit fill at unchanged LTP | ₹100.00 (LTP) | ₹99.25 (bid) |
| Price P&L if market goes nowhere | ₹0 | **−₹1.50/unit** (the spread) |
| Assumed round-trip friction | ₹0.50/unit flat slippage (+ charges) | **₹2.50/unit** all-in (spread ₹1.50 + charges ≈₹1.00/unit) |
| Friction sensitivity | not reported | 1× ₹2.50 · 2× ₹4.00 · 3× ₹5.50 per unit |

So on a marginal trade the old model understated friction by roughly **5×**.
Any setup whose gross edge is under ~₹2.50/unit on such quotes was never edge;
it was uncharged spread. Run `python trading_agent.py demo` to see this live.

## Changes

### 1. Honest fills — new `execution.py`, integrated in `option_chain.py`
- Paper entries fill at the **ask**, exits at the **bid**. If no two-sided quote
  exists, fills fall back to mid/LTP ± half the estimated spread and are flagged
  `estimated` with the source recorded — never silently at LTP.
- Configurable charges model (`ChargesConfig`): brokerage both orders, STT 0.15%
  on sell premium, exchange charge, GST — documented approximations, tune to your
  broker's contract note. (The paper book keeps its existing single charges
  deduction; `estimate_charges` is for analysis/demo, not double-deducted.)
- `round_trip_friction` + `friction_sensitivity` (1×/2×/3×): if an edge dies at
  2× friction, it was never edge.
- Call records now store entry/exit bid/ask/mid/spread %, fill source, IV, delta,
  gamma, theta, vega, DTE, plus **MAE** (max adverse excursion) alongside MFE/high,
  and `pnl_r`/`risk_amt` for R-based judging.

### 2. Stale-ATM bug fixed (`trading_app_updated.py`)
The scan window/ATM was rebuilt only when spot moved >3 strike-steps, so "ATM"
calls could be 3 strikes away with bias/gates anchored to the wrong strike.
Now rebuilt when spot moves ≥1 strike-step.

### 3. Portfolio risk budget — new `risk_budget.py`, gated in the paper book
- Correlated groups {NIFTY, SENSEX} and {BANKNIFTY, BANKEX}: **max 1 open call
  per group** (they are the same bet), **max 2 open calls total**, same-direction cap.
- **Daily realised-loss stop at −3R**: after that, no new calls that day.
- Every block returns a clear reason and is journalled (below).

### 4. Time stops (`option_chain.py`)
Momentum max hold **60 min**, Fib 0.50 reversal **90 min**, exit reason
`TIME_STOP`. A thesis that hasn't worked in an hour is paying theta for a view
the market already rejected. Scalp rules unchanged.

### 5. Rejected-signal journal
The paper book now records rejections (timestamp, index, setup, direction,
reason, spot, spread %) in a bounded list (1,000, deduped per 15 min so 30-second
scans don't flood it), persisted additively (sidecar JSON + CSV mirror; existing
history format unchanged) with a `rejections_csv()` export. You can finally ask
"are my gates helping or hurting?" — previously rejected signals vanished.

### 6. Stricter evidence gates
- `backtest_gate.py`: minimum trades **5 → 20**, out-of-sample minimum **3 → 8**
  (a 5-trade win rate has ~22pp standard error; across ~218 stocks × ~13
  strategies that gate was a multiple-testing machine). 20 is a floor, not proof.
- `backtest.py`: results with **<100 closed trades are labelled
  "INSUFFICIENT SAMPLE"** instead of positive/negative verdicts, and summaries
  now include expectancy in R with a 95% confidence interval.

### 7. Institutional terminal UI
- `terminal_theme.py` rewritten as a dark institutional theme (deep navy/black
  panels, thin borders, monospace numerals, restrained cyan accent, dense
  professional layout), same public API (`THEME_CSS`, `hero_html`, `TAB_COLORS`
  now 11 entries). Readability CSS covers markdown, sidebar, metrics, expanders,
  inputs, dataframes and the app's inline cards.
- Main tabs renamed in order: `01 · Command`, `02 · Signals`, `03 · Option Chain`,
  `04 · Paper Book`, `05 · Journal`, `06 · Backtest Lab`, `07 · RSI Extreme`,
  `08 · Live Market`, `09 · Pre-Market`, `10 · Opening Candle`, `11 · Renko ORB`
  (same count/order/render mapping — labels only).
- New `.streamlit/config.toml` with matching dark theme.
- Known cosmetic limit: Plotly chart interiors keep their own colours until the
  figure templates are darkened in app code; worth a visual pass on first run.

### 8. `trading_agent.py` created (README promised it; it didn't exist)
- `python trading_agent.py demo` — synthetic prices, no network/login; shows
  ask/bid fills, friction sensitivity, correlated-group block, daily-loss stop,
  time stop.
- `python trading_agent.py report --csv trade_history.csv` — trade count, win
  rate, expectancy (R if present) with 95% CI, profit factor, max drawdown, and
  sample-size warnings (<100 insufficient, <200 unproven).
- No live `run`, no AI veto — README now says so explicitly instead of claiming
  features that aren't there. Square-off times in README corrected to the actual
  code clocks (option calls close 15:00 IST; stock paper square-off 15:10 IST).

### 9. Tests
- New `test_execution_risk.py` (26 checks): fills/costs/friction, risk caps,
  daily-loss stop, time stops, gate thresholds.
- Existing tests updated where behaviour intentionally changed, with rationale
  comments (gate fixtures, INSUFFICIENT SAMPLE verdict, zero-spread quote
  fixtures in `test_calls.py`/`test_scalp.py` so level arithmetic is isolated;
  spread cost itself is covered by the new test).
- Result: **13 of 14 test files pass**. `test_hedge_ui.py` fails in this
  environment on a missing `Jinja2` dependency — it fails identically on the
  original repo, so it is pre-existing/environmental, not a v2 regression
  (`pip install jinja2` to run it).

## Old vs new — expected effects

| | Old | v2 | Expected effect |
|---|---|---|---|
| Fills | LTP both ways | Ask in, bid out | Paper P&L drops initially; becomes real |
| Friction assumed | ₹0.50/unit | Actual spread + charges (~₹2.50 in example) | Marginal setups exposed |
| ATM strike | Up to 3 strikes stale | Refreshed every strike-step | Signals trade the intended strike |
| Concurrent risk | 4 correlated calls possible | Max 2, max 1 per correlated pair | One move can't hit 4× |
| Bad day | Kept trading | Stops at −3R realised | Drawdown days capped |
| Holding losers | Until stop/target/EOD | 60/90-min time stops | Less theta bleed |
| Rejected signals | Vanished | Journalled with reasons | Gates become measurable |
| "Proven" strategy | 5 trades / 30-trade verdicts | 20-trade gate, <100 = insufficient | Fewer false discoveries |
| UI | Light, colourful | Dark institutional terminal | Professional, dense, readable |

**How good is the strategy now?** Unknown — and now honestly measurable. v2
removes known biases that flattered results and caps known ways of losing
(correlated stacking, averaging down a bad day, theta bleed, wrong strike).
Whether Momentum / Fib / Scalp have positive expectancy after real friction is
exactly what the forward test below decides. Anyone claiming more than that
today would be guessing.

## Run it

```bash
pip install -r requirements.txt
python trading_agent.py demo                      # no login, synthetic
streamlit run trading_app_updated.py              # the terminal
python trading_agent.py report --csv trade_history.csv
python test_execution_risk.py .                   # new v2 tests
python test_calls.py . && python test_scalp.py .  # core call logic
```

## Forward-testing protocol (do not skip)

1. Freeze v2 rules/config. No threshold tuning during the test — log ideas, apply later.
2. Paper-trade forward until **≥200 closed trades per setup** (Momentum, Fib, Scalp separately).
3. Judge on expectancy in R after costs with confidence intervals (`report --csv`),
   profit factor, max drawdown, and % of profit from the top-5 days — not win rate.
4. Check the rejection journal: did blocked trades (risk caps, gates) would-have-won or lost?
5. Promote a setup only if expectancy R > 0 with the CI clear of zero and it survives
   2× friction. Kill it if the edge vanishes at 2× friction or the top-5 days are
   >50% of profit.
6. Only after a setup passes forward paper testing should real money even be discussed,
   and then at minimum size. Paper only until then.
