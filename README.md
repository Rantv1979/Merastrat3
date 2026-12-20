# Rantv Intraday Terminal and Trading Agent

> **Paper trading / research only. Nothing here sends a broker order, and nothing here is
> financial advice.** Backtest and paper results are not proof of edge — see the sample-size
> warnings below and in [CHANGES-v3.md](CHANGES-v3.md) and
> [BACKTEST-ANALYSIS.md](BACKTEST-ANALYSIS.md) (analysis of the uploaded Renko ORB /
> Opening Candle backtests that motivated v3).

## What changed in v3

- **Opening Candle:** rejection-funnel diagnostics (which filter kills how many candidates)
  and a wider **"Reverse v3 (research — wider sample)"** preset, because Reverse v2 produced
  only 16 trades/year. Reverse v2 is unchanged. Cost sensitivity (1×/2×/3×) in summaries.
- **Renko ORB:** percentage-scaled brick preset **"Renko v2 (scaled brick, research)"**
  (0.08% of spot, min first-15m range 0.30%, cutoff 10:59); legacy fixed-20pt preset unchanged.
  Summaries show expectancy R, profit factor, net at 1×/2× cost.
- **Calendar spreads:** risk-based sizing (default max 10% of budget at risk, not ~97%),
  4-leg friction deducted from scenarios, IV term-structure warning, CE/PE dedupe,
  and a NO-TRADE gate when the best candidate is too weak after friction.
- **Light institutional theme** with 3D raised-key tabs (Inter + JetBrains Mono).

The research presets generate judgeable samples; they are **not claimed profitable**.
See [CHANGES-v3.md](CHANGES-v3.md) for how to test each piece.

| File | Purpose |
|---|---|
| `trading_app_updated.py` | Streamlit terminal (scanner, strategies, paper trading) |
| `option_chain.py` | Option-chain analysis and the paper option-call book (Momentum / Fib 0.50 / 5m Scalp) |
| `trading_agent.py` | Paper-only helper with **two commands only**: `demo` (synthetic prices, no network/login) and `report` (audit a trade-history CSV). There is **no live `run` mode and no AI veto** — those are not implemented. |
| `execution.py` / `risk_budget.py` | Shared v2 measurement/risk helpers: bid/ask fills, friction and charges; correlated-index and daily-loss checks |
| `backtest.py` | Replay backtest of the three option setups on Kite history (paper only) |
| `backtest_gate.py` | Fail-closed pre-trade backtest gate for stock strategies |
| `requirements.txt` | Python packages |
| `.gitignore` | Keeps secrets and trade data out of Git |

## Install

```bash
pip install -r requirements.txt
```

## Run

Check the setup (no login needed, made-up prices — shows spread-paying fills, friction
sensitivity, the correlated-index cap, the daily-loss stop and a time-stop illustration):

```bash
python trading_agent.py demo
```

Audit an exported trade history (trade count, win rate, expectancy with a 95% CI, profit
factor, max drawdown, and explicit insufficient-sample / unproven warnings):

```bash
python trading_agent.py report --csv trade_history.csv
```

Run the app:

```bash
streamlit run trading_app_updated.py
```

## Secrets

Never put keys in a code file. On Streamlit Community Cloud use the app's Secrets settings.
On your own computer use environment variables or `.streamlit/secrets.toml` (ignored by Git).
`trading_agent.py` needs no keys at all: it handles no credentials and makes no network calls.

## Square-off / close times (as in the code)

These are two different clocks for two different books — do not conflate them:

- **Stock paper positions** (`trading_app_updated.py`): entries 09:30–15:00 IST
  (`TRADE_WINDOW_START`/`TRADE_WINDOW_END`); all intraday paper positions are squared off at
  **15:10 IST** (`SQUARE_OFF_TIME`).
- **Option calls** (`option_chain.py`): new calls 09:30–**15:00 IST** (`CALL_START`/`CALL_END`);
  open calls are closed at **15:00 IST**. On expiry day no new call after 13:30 IST.

Recheck these when exchange or broker timings change. The app needs a computer that stays on
during market hours and does not check exchange holidays.

## What changed in v2 (measurement honesty)

Briefly — full list in [CHANGES-v2.md](CHANGES-v2.md):

- Paper fills pay the spread (buy at ask, sell at bid) plus charges, instead of booking LTP.
- Backtest verdicts: fewer than **100 closed trades** is labelled **INSUFFICIENT SAMPLE** —
  never "positive"/"negative" proof. Expectancy is reported in R with a 95% confidence
  interval (mean ± 1.96·SE). Judge a setup on ≥200 forward paper trades.
- Stock backtest gate floors raised: `BT_MIN_TRADES` 5 → **20**, `BT_OOS_MIN_TRADES` 3 → **8**
  (5-trade samples across hundreds of stock+strategy pairs manufacture false positives;
  20 is a floor, not proof).
- Portfolio risk budget: correlated indices (NIFTY≈SENSEX, BANKNIFTY≈BANKEX) count as one
  bet, plus a daily-loss stop.
- `trading_agent.py` now actually exists (`demo`/`report` only, see above), and this README's
  square-off times and test list match the code.

## Option tab upgrades (Dec 2026)

- All 4 indices are scanned automatically (NIFTY, BANKNIFTY, SENSEX, BANKEX; FINNIFTY and
  MIDCPNIFTY were dropped because they lost most in the Renko ORB backtest); the
  "Show details for" box only picks which chain is drawn.
- Two setups: Momentum calls and the Fib 0.50 reversal (flat-day setup), tracked separately
  on the paper book.
- Market context panel (Option tab): VIX-implied Day/Week/Month/Year range, previous-day
  Fibonacci pivots, sector heat, and an uploader for the OPTION_ANALYSIS workbook (compared
  with live prices; information only). "Use in scanner" adds two supporting checks (daily move
  not exhausted, sectors agree).
- Monthly trade history (Trade History tab + call history) with CSV download. For persistence
  across restarts set the secrets `GITHUB_TOKEN`, `GITHUB_REPO` (private repo) and optionally
  `JOURNAL_BRANCH` (default `trade-journal`).
- Light theme (`.streamlit/config.toml` + pastel CSS). `openpyxl` is required for the workbook import.

## 5-minute scalp (Dec 2026)

- Third option setup, tagged `5m Scalp` on the paper book (filter it in Trade History). Index
  trend on 5-minute candles (EMA9 above EMA21, EMA21 rising), a shallow pullback to EMA9 that
  holds EMA21, then a strong candle back through EMA9 and the previous candle's extreme.
  Mirror for puts.
- Fast and small: premium stop 15%, T1 1R (stop moves to cost), T2 1.5R, closed after
  25 minutes whatever the P&L. A 15-minute momentum flip or OI flip does not close it.
- Own window 9:35–14:30, own cap (3 per index per day), own loss pause (2 in a row),
  5-minute cooldown; one open call per index is shared with the other setups.
- Stricter data gate: bid-ask spread at most 1.0%, at least 0.12% room to the next level, the
  call is issued within 2 minutes of the trigger candle closing.
- The scalp is replayed by `backtest.py` on 5-minute bars, so live results will differ (live
  it is checked every few seconds). Judge it on forward paper trades (200+), after charges:
  its small R makes costs a big share.

## Backtest: Momentum, Fib 0.50 and 5m Scalp

```bash
python3 backtest.py --days 10
```

Needs `KITE_API_KEY` and `KITE_ACCESS_TOKEN` (the token changes daily), or use the backtest
panel in the app. Each setup is replayed in its own book; `--combined` shares one book as the
live scanner does. `--slippage 0.5` changes the assumed fill cost. **Under 100 closed trades a
setup is labelled INSUFFICIENT SAMPLE** (not positive/negative proof), and expectancy is shown
with a 95% CI. Kite has no expired-option history, so a past day is replayed on the nearest
still-listed expiry — results are indicative, not live-equivalent.

## 15-min Renko Breakout screener (Dec 2026)

New tab Screener (15-min Renko Breakout) (`renko_orb_screener.py`). Paper / research only.

- Universe: Indices (All), Stocks (F&O) or Both. Untick any index, or limit the stocks.
- Range: first 15-minute candle (09:15–09:30) gives High / Low; the Renko grid is anchored at its close.
- Renko brick: indices 20 index points (editable; it only sets the entry grid, so the signal is
  the same for an ATM or an OTM option), stocks 0.2% of price. Built from 1-minute closes.
- Entry: first brick that closes above the High (CE) or below the Low (PE), until 11:00.
  Fill = close of the 1-minute bar that completed the brick.
- Option: ATM (assumed delta 0.50, default) or OTM (0.25). Option P&L = index points × delta,
  an estimate. At ATM the same index move gives twice the option points, so the 2-point cost
  is a smaller share of it.
- Stop and target on 1-minute support / resistance (default). Levels known at the entry bar:
  1-minute swing highs / lows (5 bars each side, only once confirmed), the first-15-minute
  High / Low, today's high / low so far, the previous session's high / low. A broken level can
  turn into support or resistance.
- Stop = nearest level behind the entry that is at least 0.10% of price away, minus 0.25 brick.
  If the nearest valid level is wider than 0.35% the trade is skipped (`WIDE_STOP`).
- Target = nearest level ahead (less 0.1 brick) that pays 1.5 to 3 × the risk; if there is
  none (price at the day's extreme) it falls back to 1.5 × risk. The `sl_src` / `tp_src`
  columns show which kind of level was used.
- The percentages and R limits are starting values, not tuned on data. The old rules (5-minute
  candle stop, 4-brick target) are still selectable in Strategy settings.
- One trade per symbol per day, time exit 15:15, cost 2 option points per index trade, a bar
  touching both stop and target counts as a loss.
- Option P&L is an estimate (index points × delta). Kite has no expired-option history, so
  judge it on forward paper trades.

## Tests

Run from this folder. Tests that read the app source take the folder as an argument (`.`):

```bash
python3 test_backtest.py
python3 test_calls.py .
python3 test_fib_greek.py
python3 test_futures_seed.py
python3 test_hedge.py
python3 test_hedge_ui.py .
python3 test_journal_sync.py .
python3 test_market_context.py .
python3 test_modules.py
python3 test_renko_orb.py .
python3 test_scalp.py .
python3 test_scan.py .
python3 test_strategy_rules.py .
```

Smoke scripts (also in this folder): `smoke_app.py`, `smoke_backtest_panel.py`,
`smoke_chain_panel.py`, `smoke_context_panel.py`, `smoke_futures_app.py`.

## v4: Unified Regime-Adaptive (URA) strategy
One unified intraday + options strategy combining all setups as a regime router
(trend → Momentum, range → Fib/Opening Reverse, volatile → debit spreads only,
conflict → NO-TRADE; Renko confirmation-only). See `UNIFIED-STRATEGY.md`.
Try `python trading_agent.py unified-demo` (no login) or the Unified Strategy tab in the terminal.
Paper/research only; unproven until ≥200 forward paper trades under frozen rules.

## v5: Heatmap, scanner, OI desk, 6-tab terminal
NSE sector heatmap (5-min cached, DEMO/stale-labelled fallback), 09:15 scanner
for stocks with |move| >= 2% (up or down) from trending sectors, and an
Options OI Desk (5-minute OI support/resistance snapshots, PCR, wall shifts,
gated 1st-OTM paper intent). Twelve tabs decluttered to six institutional tabs.
See `CHANGES-v5.md` and `DEEP-RESEARCH-v5.md`.
Try `python trading_agent.py scanner-demo` (no login). Paper/research only.

## v6 — Institutional Decision Engine
Bug fixes (missing-IV fail-closed, paper-close schema crash), OI desk live
Kite wiring with source/staleness labels, market-data quality gates, auction/
volume-profile, OFI-lite snapshot imbalance, futures basis, options
volatility, execution-quality shortfall, 7-layer decision engine and
validation tools. See V6-INSTITUTIONAL.md and CHANGES-v6.md.
Demo: `python trading_agent.py institutional-demo` (paper only, synthetic).

## v7 — Institutional Signal Board + sound alerts

New tab **02 · Signal Board** (7 tabs total; scanner/OI/unified/paper/
backtest shift to 03–07): one tabulated board, index options first then
stocks, with instrument, BUY CE / BUY PE / BUY / SELL / NO-TRADE, strategy,
regime, strike/expiry, entry/SL/T1/T2, RR, lots, risk ₹, score, evidence
level (LITERATURE / LITERATURE/UNPROVEN-LOCAL / UNPROVEN-LOCAL), status
and LIVE/DEMO source. Rows come from the existing engines (Unified router,
OI-desk paper intent, sector scanner) — deduped within 30 minutes, and
only a new LIVE ACTIVE signal alerts, once. **Sound:** BUY-side rising
660→880 Hz, SELL-side (incl. BUY PE) falling 880→660 Hz; press
**Enable sound / test** once per session (browser policy requires a click
before audio). NO-TRADE/WATCH/DEMO never beep. Excluded forever: Renko
standalone (local evidence negative), 09:15 gap-chasing, naked buying in
high IV. See [SIGNAL-BOARD.md](SIGNAL-BOARD.md) and
[CHANGES-v7.md](CHANGES-v7.md). Paper/research only; unproven until ≥200
forward paper trades under frozen rules.

```bash
python trading_agent.py board-demo   # synthetic tabulated board + alerts (no login)
python3 test_signal_board.py         # 59 board checks (no Streamlit needed)
```
