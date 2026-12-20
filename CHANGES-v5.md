# V5 changes — heatmap, scanner, OI desk, decluttered terminal

Paper/research only. Nothing here sends a broker order. Profitability is
**unproven** until ≥200 forward paper trades under frozen rules.

## In simple terms
The terminal now opens like a desk: a colour heatmap shows which sectors are
hot or cold, a scanner lists only stocks that moved **2% or more (up or down —
confirmed: absolute move ≥2%)** inside those trending sectors, and an OI desk
shows where option writers have built walls (support/resistance), refreshed in
5-minute snapshots, with a gated 1st-OTM paper-trade intent. Twelve cluttered
tabs became six. Research (DEEP-RESEARCH-v5.md) also added brakes: 09:15
movers are a watchlist until 09:30, OI walls are context/vetoes not triggers,
and stale data blocks new paper entries.

## What research changed (headline)
- Legacy NSE option-chain endpoint is dead (404); current v3 path documented.
  No public NSE API exists; terms prohibit systematic automated collection —
  so NSE is used respectfully: 5-min cached polling, backoff, stale/DEMO
  labelling, and the terminal works without it. Kite stays primary for
  tradable quotes/OI; NSE adds sector/breadth/movers aggregation.
- Gap continuation is contradicted on NSE data (547,951 gaps): >2% at open is
  a watchlist, not an entry. Require opening-range + VWAP hold after 09:30.
- OI max-pain/wall pinning tests fail (45–50%); OI refreshes ~3 min and
  change-in-OI is vs prior close. Walls/PCR = vetoes/context only.
- 1st-OTM must beat ATM net after costs over ≥200 frozen paper trades to stay.

## New modules
- `nse_data.py` — cached (5-min TTL) NSE sector heatmap + gainers/losers,
  cookie handshake, backoff, pure parsers, DEMO/stale fallback, never raises.
- `sector_scanner.py` — sector ranking (move + breadth), trending sectors,
  aligned |move| ≥2% selection (long from strong sectors, short from weak),
  ranked picks with plain-English reasons, cap 10.
- `oi_levels.py` — OI support/resistance walls, secondary walls, PCR,
  OI-change walls/bias, max pain, 5-min snapshot history + wall shift,
  momentum read, 1st-OTM selection with spread/economics/stale vetoes,
  paper intent (entry at ask, premium stop, wall/1.5R target, time stop,
  15:10 square-off).
- `unified_adapter.py` — scanner/OI outputs → UnifiedInputs fields
  (sector_agreement, oi_bias, distance_to_wall_pct, breadth_pct_long).
- `v5_panels.py` — Streamlit panels: heatmap grid, mover scanner, OI desk
  (demo chain labelled when no Kite; live chain can be injected).
- `trading_agent.py scanner-demo` — synthetic end-to-end demo, no network.

## Tab map (old 12 → new 6)
| New tab | Contains |
|---|---|
| 01 · Command | Sector heatmap + trending sectors, dashboard, Live Market, Pre-Market |
| 02 · Intraday Scanner | 09:15 ≥2% mover scanner, Signals scanner, RSI Extreme |
| 03 · Options OI Desk | OI S/R desk + 1st-OTM paper intent, full option chain & paper calls |
| 04 · Unified Strategy | URA router (was tab 12) |
| 05 · Paper Book & Journal | Paper book + journal/history merged |
| 06 · Backtest Lab | Backtest gate + Opening Candle + Renko ORB screeners |

No strategy code was deleted; bodies were not moved (execution order is
load-bearing — every tab body runs each 30s refresh), only indices remapped
and folded panels given sub-headers. Light theme + 3D tabs preserved
(TAB_COLORS trimmed to 6). Every new panel shows source + updated time +
staleness; DEMO data is always labelled.

## How to test
```bash
pip install -r requirements.txt
python trading_agent.py scanner-demo   # no login, synthetic
python trading_agent.py unified-demo
python3 test_nse_scanner_oi.py
streamlit run trading_app_updated.py   # heatmap/scanner/OI desk work logged-out (DEMO-labelled)
```
Live check: log in to Kite for the full chain/paper calls; NSE heatmap/movers
fetch on first view and cache 5 min — if NSE refuses (403), panels show
STALE/DEMO instead of crashing. Visual pass needed on first run (UI was not
screenshot-verified in the build environment).

## Honest limits
- Live NSE fetch not exercised against the real site during build (fake-session
  tests only); first run from your network is the check.
- NSE movers carry no sector field; a built-in symbol→sector map covers common
  names, unmapped symbols are skipped by design.
- OI desk currently renders its demo chain unless live rows are injected;
  wiring the Kite chain locals into the panel is the next integration step.
- Scanner/OI rules are hypotheses with guardrails, not proven edge.
