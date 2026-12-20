# Signal Board (v7) — tabulated BUY/SELL signals with sound alerts

> **Paper trading / research only. Nothing here sends a broker order, and
> nothing here is financial advice. Profitability is UNPROVEN until ≥200
> forward paper trades under frozen rules.** No strategy works 100%. Judge
> a setup on expectancy **after costs** over a real sample, not on win rate.

Tab **02 · Signal Board** is one table for the whole terminal: index-option
signals first (NIFTY / BANKNIFTY / SENSEX / BANKEX), then stock signals,
each row showing which instrument, which strategy, entry / stop / targets,
risk, score, evidence level and status. A new live signal also plays a
sound (see Sound setup).

## How the board works

The board does **not** invent signals. It tabulates outputs from the
existing engines, through `signal_board.py` (pure logic, unit-tested):

| Source engine | Board rows |
|---|---|
| Unified Regime-Adaptive router (`unified_strategy.py`, tab 05) | Regime → strategy choice. TRADE becomes **BUY CE** (direction +1) or **BUY PE** (−1), status ACTIVE. NO_TRADE becomes a grey **NO-TRADE** row (WATCH, or REJECTED when a veto fired). |
| OI desk paper intent (`oi_levels.py`, tab 04) | 1st-OTM contract with strike, entry at the ask, premium stop, wall/1.5R target. OK intent → ACTIVE; vetoed intent → REJECTED with the veto as the reason. |
| Sector scanner (`sector_scanner.py`, tab 03) | Aligned >2% movers inside trending sectors → **BUY** (LONG) / **SELL** (SHORT) stock rows, status **WATCH** — they are a 09:15 watchlist, not entries (see Excluded). |

Rules baked into the board:

- **Dedupe:** the same instrument + strategy + signal re-emitted within
  30 minutes updates the existing row (price/score/status) instead of
  adding a duplicate. After the cooldown it is a new row and may alert again.
- **Alerts:** only a **new ACTIVE** BUY CE / BUY PE / BUY / SELL row alerts,
  once per signal. NO-TRADE, WATCH, REJECTED, EXPIRED and DEMO rows never
  make a sound. **BUY PE is bearish** — it gets the falling (sell-side) tone
  and the red pill, even though the word is "BUY".
- **LIVE vs DEMO:** a row is LIVE only when its engine ran on live data
  (OI desk on the live Kite chain, scanner on live NSE data). The Unified
  tab uses manual inputs, so its row is always labelled **DEMO**. If no
  live engine output exists yet, the board shows a clearly labelled DEMO
  board (synthetic trend/range/volatile days through the same logic) —
  it never fabricates live rows.
- **Refresh:** the terminal auto-refreshes every 30 s; the board renders
  last in each run so it shows that refresh's engine outputs. It does not
  poll faster than the rest of the terminal.
- **CSV:** the download button exports exactly the filtered rows shown.

## Sound setup (important — one click needed)

Browsers block audio until you have clicked on the page once. So, at the
start of every session:

1. Open tab **02 · Signal Board**.
2. Press **Enable sound / test**. You should hear a rising two-tone
   (660→880 Hz, BUY-side) then a falling two-tone (880→660 Hz, SELL-side).
3. Leave **🔔 Sound alerts** ON (default). From then on, each new live
   ACTIVE signal beeps once and shows a green/red banner with the newest
   row highlighted.

No click = no sound, however many signals arrive; that is browser policy,
not a bug. Keep the tab open and the computer awake; a closed/sleeping
browser cannot beep.

## Strategies by market movement (trend-adaptive)

Strategy choice is the Unified router's regime decision; the board only
labels it. Evidence levels are honest tags, not promises:

| Market | Strategy on the board | Evidence |
|---|---|---|
| Trend day | Intraday Momentum continuation (VWAP + RVOL + opening-range hold) | **LITERATURE** — conditional intraday momentum is documented in research; still not a guarantee, and local forward proof is pending |
| Trend day | ORB, **filtered only** (opening-range size + RVOL + price on the right side of VWAP) | **LITERATURE/UNPROVEN-LOCAL** |
| Range day | VWAP / Fib 0.50 mean-reversion, expressed as debit spread / calendar | **UNPROVEN-LOCAL** |
| Volatile / expiry day | Debit spread only (defined risk), or stand aside | **UNPROVEN-LOCAL** |
| Conflict / unclear | **NO-TRADE** — the default state | — |

### Excluded — never on the board

- **Renko standalone.** Local evidence is negative: 35,620 stock trades,
  profit factor 0.82, net negative after costs (indices: 758 trades,
  PF 0.895). Renko is confirmation-only inside the router, never a trigger.
- **Gap-chasing at 09:15.** NSE gap continuation is <50% in all buckets.
  09:15 movers are a watchlist; entries only after 09:30 with
  opening-range hold + VWAP confirmation.
- **Naked option buying in high IV.** Rich IV is a variance-risk-premium
  headwind — premium bleeds even when direction is right. The router
  forces a debit spread (or NO-TRADE) when IV is rich or unknown.

## Reading the table, column by column

| Column | Meaning |
|---|---|
| Time IST | When the signal row was first created (Indian time). |
| Instrument | Index (NIFTY/BANKNIFTY/SENSEX/BANKEX) or stock symbol. Index options are listed before stocks. |
| Signal | **BUY CE** bullish / **BUY PE** bearish (index options); **BUY** / **SELL** (stocks); **NO-TRADE** grey. Green pill = bullish, red = bearish. |
| Strategy | Board strategy name (see table above), incl. expression (debit spread / calendar) when defined-risk. |
| Regime/Trend | Router regime (TREND_UP / TREND_DOWN / RANGE / VOLATILE / NO_TRADE) or sector trend for stocks. |
| Strike / Expiry | Option contract, when the OI desk or caller supplied one; "—" means not supplied, never guessed. |
| Entry | Paper entry reference (option premium at the ask, or stock price). Fills pay the spread — LTP is never used as a fill. |
| SL | Stop-loss in the same units as Entry (premium stop for options). |
| T1 / T2 | Target 1 / Target 2, same units. T2 is a 2R reference when shown for OI intents. |
| RR | Reward:risk to T1 = \|T1−Entry\| / \|Entry−SL\|. "—" when prices are missing. RR < 1 means the wall is too close to pay costs. |
| Lots/Qty | Size from the router risk plan (0.75% of capital per trade) or the OI desk lot. |
| Risk ₹ | Rupees at risk if SL hits, from the risk plan. |
| Score | Router evidence score /100 (index rows) or scanner score (stock rows). **Not a probability.** |
| Evidence | LITERATURE / LITERATURE/UNPROVEN-LOCAL / UNPROVEN-LOCAL (see above). |
| Status | **ACTIVE** = actionable paper signal now; **WATCH** = watchlist, wait for confirmation; **REJECTED** = an engine vetoed it (reason column says why); **EXPIRED** = too old. |
| Source | **LIVE** = engine ran on live data; **DEMO** = synthetic/manual — layout and learning only, never beeps, never journal it as a real paper trade. |
| Reason | Short plain-language why: regime evidence, veto, or scanner alignment. |

Filters: **All / Index Options / Stocks / Active only**.

## Monday usage flow (Riyadh → IST)

IST is 2.5 hours ahead of Riyadh.

| Riyadh | IST | Do this |
|---|---|---|
| 06:15 | 08:45 | Start the terminal, log in to Kite, open tab 02 Signal Board, press **Enable sound / test**, leave sound ON. Check the board shows DEMO (normal before open). |
| 06:45 | 09:15 | Market opens. Scanner builds the 09:15 watchlist (tab 03). **No entries** — gap-chasing is excluded. Watch which sectors trend. |
| 07:00 | 09:30 | Earliest entries. Board rows turning ACTIVE (with a beep) are paper signals: check regime, RR ≥ ~1.5, evidence tag, and that Source = LIVE before recording anything in the paper book (tab 06). |
| 07:00–11:00 | 09:30–13:30 | Main window. NO-TRADE rows are information, not failure — most days the correct output is few or no trades. |
| 12:00 | 14:30 | No new entries after this (router veto). |
| 12:40 | 15:10 | Square-off. All intraday paper positions closed; download the board CSV and journal the day. |

After ~200 forward paper trades under these frozen rules, the journal —
not hope — decides whether any of this has edge after costs.

## Try it without login

```bash
python trading_agent.py board-demo   # synthetic trend/range/volatile boards + alerts + dedupe proof
python3 test_signal_board.py         # board logic tests (no Streamlit needed)
```
