# CHANGES v3 — backtest-driven fixes + light 3D terminal

Paper trading / research only. Not financial advice. Built from v2 after analysing the
uploaded backtests — see `BACKTEST-ANALYSIS.md` for the full numbers. Headlines:
Renko ORB 758 trades, PF 0.895, net −2,150 option pts (mean −0.085R); Opening Candle
Reverse v2 only 16 trades/year, PF 0.892, net −10.1 pts; calendar panel recommended
risking ~97% of budget. **No v3 research preset is claimed profitable** — they generate
honest, judgeable samples. Profitability remains unproven until ≥200 forward paper
trades per setup under frozen rules.

## 1. Opening Candle (`opening_candle_screener.py`)

- **Rejection funnel:** `run_backtest` now also returns `funnel` (per-symbol + TOTAL:
  days, every rejection reason, trades before cap, daily-cap removals, trades kept) and
  the backtest tab renders it — including when zero trades survive. `NO_ENTRY` was hiding
  five different rejections; they are now split (`no_touch_before_cutoff`,
  `confirm_closed_back`, `confirm_no_next_bar`, `confirm_past_target`,
  `reward_cost_too_small`, `ambiguous_bar_skipped`). Existing return keys unchanged.
- **New preset "Reverse v3 (research — wider sample)":** Reverse v2 with exactly three
  widenings — `near_pct 0.08→0.15`, `min_range_pct 0.22→0.12`, `entry_cutoff 09:30→10:00`.
  Confirm mode, Fib 0.5, stop_rr 1.0, reward/cost ≥3 and caps unchanged. Reverse v2 is
  byte-identical for comparison. `first_minutes` selectbox now shows the preset's value.
- **Cost honesty:** `cost_opt` stays 2.0 for comparability with your uploaded results
  (documented as probably optimistic), and summaries now show net at 1×/2×/3× cost,
  profit factor and expectancy. If a result only works at 1×, it doesn't work.

**How to test:** Opening Candle tab → run Reverse v2, read the funnel (which filter kills
the most?); then run Reverse v3 on the same period. Expect materially more trades
(direction: from ~16/year toward a judgeable sample). Compare expectancy after 2× cost,
not win rate.

## 2. Renko ORB (`renko_orb_screener.py`)

- **Scaled brick:** new `brick_mode` setting. Legacy preset keeps fixed 20-pt brick,
  filter off, 11:00 cutoff — identical to your uploaded backtest. New preset
  **"Renko v2 (scaled brick, research)"**: brick = 0.08% of spot for every index
  (NIFTY ≈20.5 pts, SENSEX ≈66 pts — comparable noise thresholds), minimum first-15m
  range 0.30%, entry cutoff 10:59. The range filter and cutoff are in-sample hypotheses
  from your 758 trades (small-range quartile −0.204R; 09:xx entries −0.113R vs 10:xx
  +0.003R) — labelled as such in the UI, not proven.
- **Summary metrics:** expectancy R, expectancy option pts, profit factor, net at
  1×/2× cost. Empty-results case now shows skip reasons instead of a blank.

**How to test:** Renko tab → Legacy preset should reproduce ~758 trades / PF ~0.90 on the
same data; then Renko v2 research preset on the same period. Expect fewer, later,
larger-range trades. Judge on expectancy R at 2× cost — and remember the filter was
chosen from this same data, so only forward trades can validate it.

## 3. Calendar spreads (`hedge.py` + calendar panel)

- **Risk-based sizing:** recommended lots = floor(max-risk ÷ max-loss-per-lot), default
  max risk **10% of budget** (UI-configurable). Lots-by-budget shown separately, labelled
  not recommended. Your screenshot case (₹6,497 debit, ₹1L budget) now recommends
  **1 lot (~₹6,848 at risk)** instead of 15 lots / ~97% of budget. If one lot exceeds
  the cap: status `too_big`, no recommendation.
- **4-leg friction deducted:** entry+exit spreads (quoted bid/ask where available, else
  0.75 pts/leg/execution) plus charges. Scenario P&Ls and max loss now include friction;
  before-friction figures still exposed for comparison.
- **IV term structure:** near vs far IV computed; warning + ranking penalty when far IV
  exceeds near IV by >0.5 vol points (paying up for volatility).
- **CE/PE dedupe:** same strike+expiries collapses to the cheaper/tighter one, with a
  duplicates-removed note.
- **NO-TRADE gate:** if the best candidate's after-friction average scenario P&L per
  rupee at risk is below the threshold (default 10% of max loss, UI-configurable), the
  panel recommends NO TRADE and shows the least-bad candidate as not recommended.
  Strong BULLISH/BEARISH OI view now triggers a mismatch warning (calendars want range).

**How to test:** open the calendar panel with a ₹1,00,000 budget — recommended capital at
risk should be ≤₹10,000; table should have no CE/PE duplicate pairs; scenario P&Ls are
after friction. Try raising "Min score" to see the NO-TRADE gate engage.

## 4. Light institutional theme + 3D tabs (`terminal_theme.py`, `.streamlit/config.toml`)

Ivory background, white panels, navy ink, cyan accent; Inter for UI, JetBrains Mono with
tabular numerals for figures. Tabs are raised physical keys: bevel gradient, layered
shadows with a coloured side wall, hover lift, active tab raised highest in its saturated
colour. Hero banner stays navy for contrast. Same public API (`THEME_CSS`, `hero_html`,
`TAB_COLORS`); no logic changes. Caveat: not screenshot-verified (Streamlit not installed
in the build environment) — check tab wrapping and dataframe colours on first run.

## 5. Tests

New `test_opening_renko_v3.py` (65 checks: funnel reconciliation, preset values, scaled
brick, range filter, cost sensitivity) and extended `test_hedge.py` (sizing cap, too_big,
friction, dedupe, no-trade gate, IV warning). Full suite results are in the delivery
message; `test_hedge_ui.py` fails pre-existing on missing Jinja2 (also on v2/original).

## Forward-validation protocol (unchanged, still the point)

1. Freeze the preset you are testing. No mid-test tuning.
2. Paper trade forward; ≥200 trades per setup before judging.
3. Judge expectancy R after real bid/ask fills and charges; check 2× friction survival.
4. Kill any setup whose forward expectancy is ≤0 after that sample, or whose profit
   depends on the top 5 days.
5. Only then consider real money, sized so a −3R day is survivable without emotion.

## Run

```bash
pip install -r requirements.txt
python trading_agent.py demo          # no login, synthetic sanity check
streamlit run trading_app_updated.py  # terminal
python3 test_opening_renko_v3.py && python3 test_hedge.py && python3 test_renko_orb.py
```
