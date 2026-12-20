# CHANGES v7 — Institutional Signal Board + sound alerts

Paper/research only. No broker orders anywhere. Profitability remains
**UNPROVEN until ≥200 forward paper trades under frozen rules**; no
strategy is claimed proven or 100%.

## What was asked

Make the scanner a professional institutional one: tabulated BUY/SELL
signals (which stock/index is inside), buy/sell sound alerts, strategies
adapted to current market movement, proven strategies preferred, index
option trades tabulated according to market movement.

## New tab map (7 tabs, light theme + 3D tabs preserved)

| v6 | v7 |
|---|---|
| 01 · Command | 01 · Command |
| — | **02 · Signal Board (NEW)** |
| 02 · Intraday Scanner | 03 · Intraday Scanner |
| 03 · Options OI Desk | 04 · Options OI Desk |
| 04 · Unified Strategy | 05 · Unified Strategy |
| 05 · Paper Book & Journal | 06 · Paper Book & Journal |
| 06 · Backtest Lab | 07 · Backtest Lab |

Tab bodies were NOT moved (execution order is load-bearing); only indices
were remapped. The Signal Board body executes **last** so it consumes the
same refresh's scanner / OI / unified outputs from session state, while
displaying second. `terminal_theme.py` gained a 7th tab colour.

## New files

- `signal_board.py` — pure logic (no Streamlit): `SignalRow` schema
  (time IST, instrument, segment, signal, strategy, regime/trend, strike,
  expiry, entry, SL, T1, T2, RR, lots/qty, risk ₹, score, evidence level,
  status, reason, source, stable-hash signal_id), builders from the real
  engines (`row_from_unified`, `row_from_oi_intent`,
  `row_from_scanner_pick`), 30-min dedupe with in-place updates,
  once-per-signal alert events (BUY PE = sell-side tone), filters, CSV
  export, excluded-strategy guard, synthetic demo scenarios through the
  real engines, plain-text table for the CLI.
- `signal_board_panel.py` — tab 02 UI: header banner (paper-only +
  unproven-until-200 + evidence legend), colour-coded pills by direction
  (green BUY CE/BUY, red BUY PE/SELL, grey NO-TRADE), status/evidence/
  source pills, filters (All / Index Options / Stocks / Active only), CSV
  download, newest-row highlight + banner, WebAudio sound (below).
- `test_signal_board.py` — 59 checks (schema, dedupe/cooldown, alert
  rules, tones, RR guard, evidence tags, excluded strategies, CSV,
  ordering, filters, panel pure helpers).
- `SIGNAL-BOARD.md` — how it works, sound setup, evidence table,
  column guide, Monday Riyadh/IST usage flow. This file.

## Sound alerts

WebAudio via `st.components.v1.html`, inline JS, no external assets,
gain-limited. BUY-side = rising 660→880 Hz; SELL-side (incl. BUY PE) =
falling 880→660 Hz. Toggle (default ON) + **Enable sound / test** button.
Browsers require one click before audio can play — the panel says so.
Fires once per new LIVE ACTIVE signal_id (session seen-set); NO-TRADE /
WATCH / REJECTED / DEMO never beep.

## Strategy set (trend-adaptive, honest evidence)

Selection stays with the Unified router's regime decision; the board maps
router setups to board names + evidence tags in one table
(`STRATEGY_MAP`): trend → Intraday Momentum (VWAP+RVOL+OR hold,
LITERATURE) and filtered ORB (LITERATURE/UNPROVEN-LOCAL); range →
VWAP/Fib 0.50 mean-reversion via debit-spread/calendar (UNPROVEN-LOCAL);
volatile/expiry → debit spread only or stand aside. Excluded and never
emitted (submit raises): Renko standalone (35,620 stock trades, PF 0.82,
net negative after costs), gap-chasing at 09:15 (NSE gap continuation
<50% in all buckets), naked option buying in high IV (variance risk
premium headwind). Scanner stock rows stay WATCH until post-09:30
confirmation — the board does not turn a watchlist into entries.

## Wiring (existing files touched, behaviour preserved)

- `trading_app_updated.py`: 7-tab list + index remap, Signal Board body,
  Unified tab publishes its decision to session (`v7_unified_decision`;
  manual inputs → board labels it DEMO, never live).
- `v5_panels.py`: scanner publishes picks (`v7_scanner_picks`, LIVE only
  on non-DEMO NSE data), OI desk publishes intent/neutral
  (`v7_oi_intent`, LIVE only on the live Kite chain); docstring tab
  numbers updated. No panel behaviour change otherwise.
- `trading_agent.py`: new `board-demo` command (synthetic trend/range/
  volatile boards as aligned tables + alert events + dedupe/NO-TRADE
  proof; plain python3, no Streamlit).
- `terminal_theme.py`: 7th tab accent colour.
- `README.md`: v7 section, board-demo, sound note, test list.

When no live engine output exists, the board shows synthetic DEMO rows
(same logic, labelled DEMO, no sound) with instructions — live rows are
never fabricated.

## Verification

- `python3 test_signal_board.py` — 59 checks, all pass.
- `python trading_agent.py board-demo` — trend day 4 rows/3 alerts,
  range day 1 row/1 alert, volatile day 2 rows (1 ACTIVE debit-spread +
  1 NO-TRADE)/1 alert; dedupe proof: same BUY CE twice = 1 row, 1 alert;
  NO-TRADE alerts = 0.
- Full test suite in the v7 tree: 19/20 files pass. `test_hedge_ui.py`
  fails on missing Jinja2 — confirmed identical on the untouched v6 tree
  (pre-existing/environmental).
- App + panels compile (`py_compile`). Streamlit is not installed in the
  build environment, so the UI was **not screenshot-verified**; first
  visual check is on the user's machine (tab order, pills, sound test).
