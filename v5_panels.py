"""V5 institutional panels: NSE sector heatmap, 09:15 mover scanner, OI desk.

Paper/research only -- nothing here sends a broker order. Every panel labels
its data source and staleness; DEMO data is always labelled DEMO.

Research guardrails baked in (see DEEP-RESEARCH-v5.md):
- 09:15 movers are a WATCHLIST; no entries 09:15-09:30 (gap continuation is
  contradicted on NSE data; require opening-range + VWAP confirmation).
- OI walls/PCR are context and vetoes, never triggers (OI refreshes ~3 min,
  change-in-OI is vs prior close, writer/buyer ambiguity).
- 1st-OTM is a gated paper arm shown next to ATM; it must beat ATM net after
  costs over >=200 frozen paper trades to be kept.
- Stale OI snapshot (>7 min) blocks new paper intents.
"""
import html
import math
from datetime import datetime, timezone, timedelta

import nse_data
import sector_scanner as ss
import oi_levels as oil

IST = timezone(timedelta(hours=5, minutes=30))

# Symbol -> sector for scanner alignment (NSE movers carry no sector field).
# Demo symbols map to the demo heatmap sectors so offline mode works end to end.
SECTOR_MAP = {
    "DEMODELT": "IT", "DEMOEPS": "IT", "DEMOFIN": "BANK",
    "DEMOALPHA": "REALTY", "DEMOBETA": "MEDIA", "DEMOGAMMA": "REALTY",
    "RELIANCE": "ENERGY", "TCS": "IT", "INFY": "IT", "HCLTECH": "IT",
    "TECHM": "IT", "WIPRO": "IT", "HDFCBANK": "BANK", "ICICIBANK": "BANK",
    "SBIN": "BANK", "KOTAKBANK": "BANK", "AXISBANK": "BANK",
    "BAJFINANCE": "FINANCIAL SERVICES", "BAJAJFINSV": "FINANCIAL SERVICES",
    "HINDUNILVR": "FMCG", "ITC": "FMCG", "NESTLEIND": "FMCG",
    "MARUTI": "AUTO", "M&M": "AUTO", "BAJAJ-AUTO": "AUTO",
    "SUNPHARMA": "PHARMA", "DRREDDY": "PHARMA", "CIPLA": "PHARMA",
    "TATASTEEL": "METAL", "JSWSTEEL": "METAL", "HINDALCO": "METAL",
    "NTPC": "ENERGY", "ONGC": "ENERGY", "POWERGRID": "ENERGY", "BPCL": "ENERGY",
    "BHARTIARTL": "MEDIA", "LT": "INFRASTRUCTURE", "ADANIPORTS": "INFRASTRUCTURE",
    "TITAN": "CONSUMER DURABLES", "ASIANPAINT": "CONSUMER DURABLES",
    "HDFCLIFE": "FINANCIAL SERVICES", "SBILIFE": "FINANCIAL SERVICES",
    "GRASIM": "CEMENT", "ULTRACEMCO": "CEMENT", "APOLLOHOSP": "HEALTHCARE",
    "TATACONSUM": "FMCG", "ADANIENT": "METAL",
}


def _source_line(st, result, what):
    ts = getattr(result, "fetched_at", None)
    when = ts.strftime("%H:%M:%S IST") if hasattr(ts, "strftime") else "—"
    badge = "🟠 DEMO DATA (not live)" if result.is_demo else "🟢 NSE"
    stale = " · ⚠️ STALE (last good cache)" if getattr(result, "stale", False) else ""
    err = f" · {html.escape(str(result.error))}" if getattr(result, "error", None) else ""
    st.caption(f"{what} · Source: {badge} · updated {when} · refreshes every 5 min{stale}{err}")


def _tile_colour(pct):
    """Green/red intensity by |pct|, capped; light-theme friendly."""
    a = min(abs(pct or 0.0), 2.0) / 2.0
    if (pct or 0) >= 0:
        return f"background:rgba(22,163,74,{0.10 + 0.55 * a:.2f});color:#052e16"
    return f"background:rgba(220,38,38,{0.10 + 0.55 * a:.2f});color:#450a0a"


def render_heatmap_panel(st):
    """01 Command: NSE sector heatmap + trending sectors."""
    st.markdown("#### 🗺️ Sector heatmap (NSE)")
    res = nse_data.fetch_sector_heatmap()
    _source_line(st, res, "Sector indices")
    if not res.data:
        st.warning("No sector data available right now.")
        return None
    ranking = ss.rank_sectors(res.data)
    tiles = []
    for r in ranking.ranked:
        breadth = "—" if r.breadth_share is None else f"{r.breadth_share * 100:.0f}% adv"
        tiles.append(
            f"<div style='{_tile_colour(r.pct_change)};border:1px solid rgba(15,23,42,.15);"
            f"border-radius:12px;padding:12px 14px;box-shadow:0 3px 8px rgba(15,23,42,.12),"
            f"inset 0 1px 0 rgba(255,255,255,.7)'>"
            f"<div style='font-weight:800;font-size:13px'>{html.escape(str(r.name))}</div>"
            f"<div style='font-family:monospace;font-size:20px;font-weight:800'>{r.pct_change:+.2f}%</div>"
            f"<div style='font-size:11px;opacity:.8'>{breadth} · {r.direction}</div></div>")
    st.markdown(
        "<div style='display:grid;grid-template-columns:repeat(auto-fill,minmax(170px,1fr));"
        "gap:10px;margin:6px 0 10px'>" + "".join(tiles) + "</div>",
        unsafe_allow_html=True)
    up = ", ".join(f"{r.name} ({r.pct_change:+.2f}%)" for r in ranking.trending_up) or "none"
    dn = ", ".join(f"{r.name} ({r.pct_change:+.2f}%)" for r in ranking.trending_down) or "none"
    c1, c2 = st.columns(2)
    c1.success(f"**Trending up:** {up}")
    c2.error(f"**Trending down:** {dn}")
    st.caption("Heatmap = triage and breadth veto, not a buy signal by itself. "
               "Intraday sector-rotation edge is unproven (see DEEP-RESEARCH-v5.md).")
    return ranking


def render_scanner_panel(st):
    """03 Intraday Scanner (v7 numbering; Signal Board is 02): 09:15 snapshot, |move| >= threshold (default 2%,
    up OR down), only from trending sectors, aligned direction."""
    st.markdown("#### 🎯 09:15 mover scanner — |move| ≥ 2% from trending sectors")
    st.caption("Watchlist only until 09:30. Research: gap continuation is contradicted on NSE "
               "data — require opening-range hold + VWAP + volume confirmation before any paper entry.")
    c1, c2, c3 = st.columns(3)
    threshold = c1.slider("Move threshold (%)", 1.0, 5.0, 2.0, 0.25, key="v5_scan_thr",
                          help="Absolute move: up >= +threshold OR down <= -threshold")
    top_n = c2.slider("Max picks", 3, 20, 10, 1, key="v5_scan_topn")
    min_rvol = c3.slider("Min relative volume (0 = off)", 0.0, 3.0, 0.0, 0.25, key="v5_scan_rvol")
    heat = nse_data.fetch_sector_heatmap()
    gain = nse_data.fetch_movers("gainers")
    lose = nse_data.fetch_movers("losers")
    _source_line(st, heat, "Sectors")
    _source_line(st, gain, "Gainers")
    _source_line(st, lose, "Losers")
    ranking = ss.rank_sectors(heat.data)
    stocks = []
    for m in list(gain.data) + list(lose.data):
        stocks.append(ss.StockRow(symbol=m.symbol, sector=SECTOR_MAP.get(m.symbol, ""),
                                  last=m.last, pct_change=m.pct_change, volume=m.volume,
                                  open=m.open, high=m.high, low=m.low))
    picks = ss.select_movers(ranking, stocks, threshold_pct=threshold, top_n=top_n,
                             min_rvol=(min_rvol or None), sector_map=SECTOR_MAP)
    # v7: publish for the Signal Board (tab 02). LIVE only if NSE data is
    # not the DEMO fallback; picks stay WATCH on the board until confirmed.
    st.session_state["v7_scanner_picks"] = {
        "picks": picks,
        "source": "DEMO" if (heat.is_demo or gain.is_demo or lose.is_demo) else "LIVE",
        "at": datetime.now(IST).isoformat()}
    if not picks:
        st.info("No aligned movers right now. That is a valid answer — most days the "
                "correct scanner output is a short watchlist or none. "
                "(Live NSE movers need a symbol→sector map; unmapped symbols are skipped.)")
        return picks
    rows = [{"Symbol": p.symbol, "Sector": p.sector, "Direction": p.direction,
             "Move %": round(p.pct_change, 2), "Sector %": round(p.sector_pct_change, 2),
             "Price": p.last, "Score": round(p.score, 2), "Why": p.reason} for p in picks]
    st.dataframe(rows, width="stretch", hide_index=True)
    st.caption("Long candidates: strong sector + stock up ≥ threshold. Short candidates: "
               "weak sector + stock down ≥ threshold. Paper/research only.")
    return picks


def _demo_chain(spot=26150.0, step=50.0):
    """Synthetic chain for offline OI-desk demo. Labelled DEMO wherever shown."""
    rows = []
    for i in range(-6, 7):
        k = round((spot + i * step) / step) * step
        dist = abs(k - spot)
        for typ in ("CE", "PE"):
            itm = (typ == "CE" and k < spot) or (typ == "PE" and k > spot)
            prem = max(8.0, 130.0 - dist * 0.55 + (dist * 0.9 if itm else 0))
            oi = int(900000 * (1.6 if (typ == "PE" and k == 26000) or
                                 (typ == "CE" and k == 26300) else 1.0)
                     / (1 + dist / 150.0))
            rows.append({"strike": k, "type": typ, "symbol": f"NIFTY{int(k)}{typ}",
                         "ltp": round(prem, 2), "bid": round(prem - 0.75, 2),
                         "ask": round(prem + 0.75, 2),
                         "spread_pct": round(1.5 / prem * 100, 2), "oi": oi,
                         "oi_chg": int(oi * (0.08 if typ == "PE" else -0.03)),
                         "volume": 50000, "iv_pct": 12.5,
                         "delta": 0.5 if dist < step else (0.35 if not itm else 0.65)})
    return rows



# ---------------------------------------------------------------------------
# Live-chain bridge (v6).
#
# Tab execution order in trading_app_updated.py is load-bearing and is NOT
# changed: the OI desk renders BEFORE render_option_chain_tab() in the same
# Streamlit run. So the chain tab PUBLISHES its live Kite chain here
# (publish_live_chain) and the desk reads the previous refresh's payload
# (live_chain_from_session), always labelled with its fetch timestamp and
# STALE once older than oi_levels.MAX_SNAPSHOT_AGE_MIN (7 min). On the
# first run after login the desk therefore shows DEMO for one refresh
# (~30 s auto-refresh), then LIVE KITE. Without login nothing is published
# and the desk stays on the labelled DEMO chain -- it never crashes.
# Remaining limitation: the desk shows the index/expiry selected in the
# chain tab's "Show details for" box (that is the chain that was fetched);
# it has no index selector of its own, by design (one Kite quote call).
OI_BRIDGE_KEY = "v5_oi_live_chain"
_OI_ROW_FIELDS = ("strike", "type", "symbol", "lot", "ltp", "bid", "ask",
                  "spread_pct", "oi", "oi_chg", "volume", "iv_pct", "delta",
                  "quote_age_s")


def _clean_value(value):
    """Session-safe scalar: finite float / str / None (NaN and numpy types
    from a DataFrame become plain Python values)."""
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value
    try:
        out = float(value)
    except (TypeError, ValueError):
        return str(value)
    return out if math.isfinite(out) else None


def _normalise_rows(chain_rows):
    """DataFrame / list[dict] -> list of plain dicts with only OI-desk fields."""
    if chain_rows is None:
        return []
    if hasattr(chain_rows, "to_dict") and hasattr(chain_rows, "columns"):
        try:
            chain_rows = chain_rows.to_dict("records")
        except Exception:
            return []
    rows = []
    for row in chain_rows or []:
        if not hasattr(row, "get"):
            continue
        rows.append({k: _clean_value(row.get(k)) for k in _OI_ROW_FIELDS})
    return [r for r in rows if r.get("strike") is not None
            and str(r.get("type") or "").upper() in ("CE", "PE")]


def publish_live_chain(st, chain_rows, spot, index="NIFTY", lot=None,
                       expiry=None, source="LIVE KITE", fetched_at=None):
    """Publish a live Kite chain for the OI desk (see bridge note above).

    Called by trading_app_updated.render_option_chain_tab after
    option_chain.build_chain succeeds. Never raises: returns False and
    publishes nothing when the payload is unusable, leaving any previous
    payload to age into a labelled STALE state."""
    try:
        rows = _normalise_rows(chain_rows)
        spot = _clean_value(spot)
        if not rows or not spot or spot <= 0:
            return False
        if lot is None:
            lot = next((r.get("lot") for r in rows if r.get("lot")), None)
        when = fetched_at or datetime.now(IST)
        if when.tzinfo is None:
            when = when.replace(tzinfo=IST)
        st.session_state[OI_BRIDGE_KEY] = {
            "rows": rows, "spot": float(spot), "index": str(index or "NIFTY"),
            "lot": _clean_value(lot), "expiry": str(expiry) if expiry else None,
            "source": str(source or "LIVE KITE"),
            "fetched_at": when.astimezone(IST).isoformat(),
        }
        return True
    except Exception:
        return False


def clear_live_chain(st):
    """Drop the bridge payload (e.g. Kite logout) so the desk cannot keep
    presenting a logged-out session's chain as live. Never raises."""
    try:
        st.session_state.pop(OI_BRIDGE_KEY, None)
    except Exception:
        pass


def live_chain_from_session(st, now=None):
    """Bridge payload + age/staleness, or None when absent/malformed.

    Returns dict(rows, spot, index, lot, expiry, source, fetched_at
    [datetime IST], age_min, stale). Stale = older than
    oi_levels.MAX_SNAPSHOT_AGE_MIN; a stale payload is still returned so
    the desk can show it LABELLED STALE (paper intents are vetoed by the
    snapshot-age gate), rather than silently swapping in DEMO data."""
    try:
        payload = st.session_state.get(OI_BRIDGE_KEY)
        if not isinstance(payload, dict):
            return None
        rows = _normalise_rows(payload.get("rows"))
        spot = _clean_value(payload.get("spot"))
        fetched = datetime.fromisoformat(str(payload.get("fetched_at")))
        if fetched.tzinfo is None:
            fetched = fetched.replace(tzinfo=IST)
        if not rows or not spot or spot <= 0:
            return None
        now = now or datetime.now(IST)
        if now.tzinfo is None:
            now = now.replace(tzinfo=IST)
        age_min = max(0.0, (now - fetched).total_seconds() / 60.0)
        return {"rows": rows, "spot": float(spot),
                "index": str(payload.get("index") or "NIFTY"),
                "lot": _clean_value(payload.get("lot")),
                "expiry": payload.get("expiry"),
                "source": str(payload.get("source") or "LIVE KITE"),
                "fetched_at": fetched, "age_min": age_min,
                "stale": age_min > oil.MAX_SNAPSHOT_AGE_MIN}
    except Exception:
        return None


def render_oi_desk_panel(st, chain_rows=None, spot=None, index="NIFTY", lot=65,
                         source_label=None, fetched_at=None):
    """04 Options OI Desk (v7 numbering; Signal Board is 02): 5-min OI S/R, PCR, wall shift, 1st-OTM paper intent.

    Data source, in order: (1) explicit chain_rows+spot injected by the
    caller, (2) the live Kite chain published to session state by the
    option-chain tab (previous refresh -- see bridge note above),
    (3) a clearly labelled DEMO chain so the desk renders without login.
    The source and fetch timestamp are always shown; LIVE data older than
    7 minutes is labelled STALE and its paper intents are vetoed.
    """
    st.markdown("#### 🧱 OI support / resistance desk (5-minute snapshots)")
    now = datetime.now(IST)
    demo = False
    stale = False
    expiry = None
    if chain_rows is not None and spot:
        rows = _normalise_rows(chain_rows)
        if not rows:                      # injected but unusable -> bridge/demo
            chain_rows = None
        else:
            chain_rows = rows
            source_label = source_label or "LIVE KITE"
            fetched_at = fetched_at or now
            if fetched_at.tzinfo is None:
                fetched_at = fetched_at.replace(tzinfo=IST)
    if not (chain_rows is not None and spot):
        bridge = live_chain_from_session(st, now=now)
        if bridge is not None:
            chain_rows, spot = bridge["rows"], bridge["spot"]
            index = bridge["index"]
            if bridge["lot"]:
                lot = int(bridge["lot"])
            source_label = bridge["source"]
            fetched_at = bridge["fetched_at"]
            stale = bridge["stale"]
            expiry = bridge["expiry"]
            expiry_txt = f" · expiry {bridge['expiry']}" if bridge["expiry"] else ""
            when = fetched_at.strftime("%H:%M:%S IST")
            if stale:
                st.caption(f"⚠️ STALE — {source_label} {index} chain from {when} "
                           f"({bridge['age_min']:.1f} min old){expiry_txt} · spot {spot:,.2f} · "
                           "new paper intents are blocked until a fresh chain arrives")
            else:
                st.caption(f"🟢 {source_label} · {index}{expiry_txt} · spot {spot:,.2f} · "
                           f"chain fetched {when} ({bridge['age_min']:.1f} min ago; desk renders "
                           "before the chain tab, so this is the previous refresh) · "
                           "snapshots every 5 min · stale >7 min blocks new paper intents")
        else:
            demo = True
            index, spot = "NIFTY", 26150.0
            chain_rows = _demo_chain(spot)
            fetched_at = now
            st.caption("🟠 DEMO chain (not live) · log in to Kite for live OI "
                       "(appears here one refresh after the chain tab first loads) · "
                       "OI refreshes ~every 3 min at source; snapshots kept every 5 min")
    else:
        age_min = max(0.0, (now - fetched_at).total_seconds() / 60.0)
        stale = age_min > oil.MAX_SNAPSHOT_AGE_MIN
        st.caption(f"{'⚠️ STALE — ' if stale else '🟢 '}{source_label} · {index} · "
                   f"spot {spot:,.2f} · chain fetched "
                   f"{fetched_at.strftime('%H:%M:%S IST')} ({age_min:.1f} min ago) · "
                   "snapshots every 5 min · stale >7 min blocks new paper intents")

    # Snapshot history is kept per source+index: comparing a DEMO snapshot
    # with a live one (or NIFTY with BANKNIFTY) would invent wall shifts.
    # The snapshot carries the chain's FETCH time, so the 7-minute
    # staleness gate in build_paper_intent measures the data, not the render.
    hist_key = f"v5_oi_history_{'DEMO' if demo else 'LIVE'}_{index}"
    hist = st.session_state.setdefault(hist_key, oil.OIHistory(maxlen=50))
    snap = oil.make_snapshot(chain_rows, spot, timestamp=fetched_at, index=index,
                             source="DEMO" if demo else (source_label or "LIVE KITE"))
    last = hist.latest()
    if last is None:
        hist.add(snap)
    elif snap.timestamp <= last.timestamp:
        snap = last            # same/older payload re-rendered: do not duplicate
    elif snap.age_minutes(last.timestamp) >= 4.5:
        hist.add(snap)
    else:
        snap = last            # keep the ~5-minute snapshot cadence
    lv = snap.levels
    age = snap.age_minutes(now)
    c = st.columns(5)
    c[0].metric("Support (max PE OI)", f"{lv.support:,.0f}" if lv.support else "—")
    c[1].metric("Resistance (max CE OI)", f"{lv.resistance:,.0f}" if lv.resistance else "—")
    c[2].metric("PCR (PE/CE OI)", f"{lv.pcr:.2f}" if lv.pcr else "—")
    c[3].metric("Max pain", f"{lv.max_pain:,.0f}" if lv.max_pain else "—")
    c[4].metric("Snapshot age", f"{age:.1f} min", delta="STALE" if age > 7 else "fresh",
                delta_color="inverse" if age > 7 else "normal")
    prev = hist.previous()
    if prev is not None:
        shift = oil.wall_shift(prev, snap)
        st.caption("Wall shift vs previous snapshot: " +
                   ("; ".join(shift.notes) if shift.notes else "no wall movement"))
    st.caption("OI walls are context/vetoes, not triggers: writer-vs-buyer ambiguity and "
               "lagging updates mean a wall can break violently. Max-pain pinning is folklore.")

    c1, c2, c3 = st.columns(3)
    # Widget keys carry the index so switching index resets VWAP/open defaults
    # instead of reusing the previous index's typed values.
    vwap = c1.number_input("VWAP", value=float(spot), step=5.0, key=f"v5_oi_vwap_{index}")
    day_open = c2.number_input("Day open", value=float(spot), step=5.0, key=f"v5_oi_open_{index}")
    exp_move = c3.slider("Expected move (%)", 0.1, 2.0, 0.6, 0.05, key="v5_oi_expmove")
    mom = oil.momentum_direction(spot, vwap=vwap, open_price=day_open,
                                 oi_change_bias=lv.oi_change_bias)
    st.markdown(f"**Momentum read:** {mom.direction} (score {mom.score:+.1f}) — " +
                "; ".join(mom.reasons))
    if mom.direction == "NEUTRAL":
        st.info("No aligned momentum — no 1st-OTM paper intent. Standing aside is the trade.")
        st.session_state["v7_oi_intent"] = {
            "intent": None, "index": index, "expiry": expiry, "lot": lot,
            "source": "DEMO" if demo else "LIVE",
            "at": now.isoformat()}
        return None
    intent = oil.build_paper_intent(chain_rows, spot, mom.direction, snapshot=snap, now=now,
                                    index=index, expected_move_pct=exp_move, qty=lot,
                                    require_fresh_snapshot=True)
    sel = intent.selection
    if sel is not None:
        st.markdown(f"**1st OTM pick:** {sel.symbol or sel.strike} · strike {sel.strike:,.0f} · "
                    f"bid {sel.bid} / ask {sel.ask} · spread {sel.spread_pct}% · "
                    f"delta {sel.delta} · IV {sel.iv}")
    if intent.ok:
        st.success(f"PAPER intent (no order sent): BUY {intent.symbol} @ ask {intent.entry_price} · "
                   f"stop premium {intent.stop_premium} · target {intent.target_premium} · "
                   f"invalidation {intent.invalidation_level} · {intent.reward_risk:.2f}R · "
                   f"time stop {intent.time_stop_min} min · square-off {intent.square_off} IST")
        if demo:
            # A DEMO intent must never enter the paper journal: it would
            # pollute the forward-test record with synthetic trades.
            st.caption("🟠 DEMO intent — shown for layout only, NOT recordable. "
                       "Log in to Kite for a recordable live paper intent.")
        elif st.button("Record paper intent in journal", key="v5_oi_record"):
            st.session_state.setdefault("v5_paper_intents", []).append(
                {**intent.to_dict(), "source": source_label or "LIVE KITE",
                 "chain_fetched_at": fetched_at.isoformat(),
                 "recorded_at": now.isoformat()})
            st.success("Recorded in session journal (paper only).")
    else:
        st.warning("Paper intent VETOED: " + "; ".join(intent.vetoes or ["no setup"]))
    for r in intent.reasons:
        st.caption("• " + r)
    # v7: publish for the Signal Board (tab 02). LIVE only on the live
    # Kite chain; a DEMO intent is labelled DEMO and never beeps.
    st.session_state["v7_oi_intent"] = {
        "intent": intent, "index": index, "expiry": expiry, "lot": lot,
        "source": "DEMO" if demo else "LIVE", "at": now.isoformat()}
    intents = st.session_state.get("v5_paper_intents") or []
    if intents:
        with st.expander(f"Recorded paper intents ({len(intents)})"):
            st.dataframe(intents, width="stretch", hide_index=True)
    return intent
