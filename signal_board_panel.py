"""Signal Board panel (v7, tab 02) -- Streamlit rendering + sound alerts.

Paper/research only; nothing here sends a broker order. Rows come from the
existing engines via signal_board.py builders:
- Unified router decision published by the Unified Strategy tab
  (session key v7_unified_decision; manual inputs -> labelled DEMO, never
  presented as live market data),
- OI-desk paper intent published by v5_panels.render_oi_desk_panel
  (v7_oi_intent; LIVE only when the desk itself is on the live Kite chain),
- sector-scanner picks published by v5_panels.render_scanner_panel
  (v7_scanner_picks; LIVE only when NSE data is not the DEMO fallback).
Tab bodies execute in code order and the board renders LAST, so it consumes
this refresh's engine outputs. When no LIVE engine output exists, synthetic
DEMO rows (same signal_board logic, clearly labelled) are shown instead --
live rows are never fabricated.

Sound: WebAudio two-tone via st.components.v1.html, no external assets.
BUY-side (BUY CE / BUY) = rising 660->880 Hz; SELL-side (BUY PE / SELL) =
falling 880->660 Hz. Fires once per new LIVE ACTIVE signal_id; NO-TRADE /
WATCH / REJECTED / DEMO rows never make a sound. Browsers block audio
until the user has clicked once -- use the Enable sound / test button.
"""
import html
from datetime import datetime, timedelta, timezone

import signal_board as sb

IST = timezone(timedelta(hours=5, minutes=30))
BOARD_KEY = "v7_signal_board"
SEEN_KEY = "v7_board_seen_alert_ids"
FILTERS = ("All", "Index Options", "Stocks", "Active only")


# ----------------------------------------------------------------- pure bits
def sound_html(tones):
    """Inline WebAudio player for a list of 'buy'/'sell' tones. Small,
    gain-limited, no external assets. Unknown tones are ignored."""
    seq = [t for t in (tones or []) if t in ("buy", "sell")]
    if not seq:
        return ""
    notes = {"buy": [660, 880], "sell": [880, 660]}
    flat = [f for t in seq for f in notes[t]]
    return (
        "<script>(function(){try{"
        "var C=window.AudioContext||window.webkitAudioContext;if(!C)return;"
        "var ctx=new C();var freqs=" + str(flat) + ";"
        "freqs.forEach(function(f,i){var o=ctx.createOscillator(),"
        "g=ctx.createGain();o.type='sine';o.frequency.value=f;"
        "var t=ctx.currentTime+i*0.22;"
        "g.gain.setValueAtTime(0.0001,t);"
        "g.gain.exponentialRampToValueAtTime(0.15,t+0.02);"
        "g.gain.exponentialRampToValueAtTime(0.0001,t+0.20);"
        "o.connect(g);g.connect(ctx.destination);o.start(t);o.stop(t+0.21);});"
        "}catch(e){}})();</script>")


def _pill(text, bg, fg):
    return (f"<span style='background:{bg};color:{fg};border-radius:999px;"
            f"padding:2px 9px;font-weight:800;font-size:11px;white-space:nowrap'>"
            f"{html.escape(str(text))}</span>")


def signal_pill(signal):
    tone = sb.tone_for_signal(signal)
    if tone == "buy":
        return _pill(signal, "#dcfce7", "#14532d")
    if tone == "sell":
        return _pill(signal, "#fee2e2", "#7f1d1d")
    return _pill(signal, "#e5e7eb", "#374151")


def status_pill(status):
    colours = {"ACTIVE": ("#0e7490", "#ffffff"), "WATCH": ("#fef3c7", "#92400e"),
               "REJECTED": ("#fee2e2", "#7f1d1d"), "EXPIRED": ("#e5e7eb", "#4b5563")}
    bg, fg = colours.get(status, ("#e5e7eb", "#374151"))
    return _pill(status, bg, fg)


def _num(v, fmt="{:,.2f}"):
    return "—" if v is None else fmt.format(v)


def table_html(rows, newest_id=None):
    """Colour-coded board table (light theme, 3D-ish raised panel)."""
    head = ["Time IST", "Instrument", "Signal", "Strategy", "Regime/Trend",
            "Strike", "Expiry", "Entry", "SL", "T1", "T2", "RR", "Lots/Qty",
            "Risk ₹", "Score", "Evidence", "Status", "Source", "Reason"]
    th = "".join(f"<th style='text-align:left;padding:7px 8px;white-space:nowrap'>"
                 f"{h}</th>" for h in head)
    body = []
    for r in rows or []:
        flash = ("background:#fef9c3;box-shadow:inset 0 0 0 2px #eab308"
                 if newest_id and r.signal_id == newest_id else "")
        cells = [
            html.escape(r.time_ist), f"<b>{html.escape(r.instrument)}</b>",
            signal_pill(r.signal), html.escape(r.strategy),
            html.escape(r.regime or "—"), _num(r.strike, "{:,.0f}"),
            html.escape(str(r.expiry or "—")), _num(r.entry), _num(r.stop_loss),
            _num(r.target1), _num(r.target2), _num(r.rr_ratio),
            _num(r.lots_or_qty, "{:g}"), _num(r.risk_rs, "{:,.0f}"),
            _num(r.score, "{:.1f}"),
            _pill(r.evidence_level, "#e0f2fe", "#075985"),
            status_pill(r.status),
            _pill(r.source, "#dcfce7" if r.source == "LIVE" else "#ffedd5",
                  "#14532d" if r.source == "LIVE" else "#9a3412"),
            html.escape(r.reason or "")]
        body.append(f"<tr style='{flash};border-top:1px solid #dde3ec'>"
                    + "".join(f"<td style='padding:6px 8px;vertical-align:top'>"
                              f"{c}</td>" for c in cells) + "</tr>")
    if not body:
        body.append(f"<tr><td colspan='{len(head)}' style='padding:10px'>"
                    "No rows for this filter.</td></tr>")
    return (
        "<div style='overflow-x:auto;background:#ffffff;border:1px solid #dde3ec;"
        "border-radius:14px;box-shadow:0 6px 16px rgba(15,23,42,.12),"
        "inset 0 1px 0 rgba(255,255,255,.8);padding:4px'>"
        "<table style='border-collapse:collapse;font-size:12px;color:#16233a;"
        "font-family:Inter,system-ui,sans-serif;width:100%'>"
        f"<thead><tr style='background:#eef1f6'>{th}</tr></thead>"
        f"<tbody>{''.join(body)}</tbody></table></div>")


def collect_engine_rows(session, now=None):
    """Session payloads -> (rows, live_present, notes). Pure given a mapping.

    Missing engines produce NO fabricated row here; the caller shows the
    WATCH/empty instruction. Manual-input unified decisions are DEMO."""
    now = now or datetime.now(IST)
    stamp = now.strftime("%Y-%m-%d %H:%M")
    rows, notes = [], []
    unified = session.get("v7_unified_decision") if hasattr(session, "get") else None
    if isinstance(unified, dict) and unified.get("decision") is not None:
        rows.append(sb.row_from_unified(
            unified["decision"], unified.get("index", "NIFTY"), stamp,
            source="DEMO", expiry=unified.get("expiry")))
        notes.append("Unified router row is from manual inputs on tab 05 "
                     "Unified Strategy -- labelled DEMO, not live market data.")
    else:
        notes.append("Unified router has not published a decision yet "
                     "(tab 05 Unified Strategy).")
    oi = session.get("v7_oi_intent") if hasattr(session, "get") else None
    if isinstance(oi, dict) and oi.get("intent") is not None:
        rows.append(sb.row_from_oi_intent(
            oi["intent"], stamp, source=oi.get("source", "DEMO"),
            expiry=oi.get("expiry"), lots_or_qty=oi.get("lot")))
    elif isinstance(oi, dict):
        rows.append(sb.watch_row(
            oi.get("index", "NIFTY"),
            "OI desk (tab 04) ran: no aligned momentum, no paper intent -- "
            "standing aside.", stamp, source=oi.get("source", "DEMO")))
    else:
        notes.append("OI desk has not published an intent yet (tab 04 Options OI Desk).")
    scan = session.get("v7_scanner_picks") if hasattr(session, "get") else None
    if isinstance(scan, dict):
        for pick in scan.get("picks") or []:
            rows.append(sb.row_from_scanner_pick(
                pick, stamp, source=scan.get("source", "DEMO")))
        if not (scan.get("picks") or []):
            notes.append("Sector scanner (tab 03) ran: no aligned >threshold "
                         "movers right now -- a valid, common answer.")
    else:
        notes.append("Sector scanner has not published picks yet "
                     "(tab 03 Intraday Scanner).")
    live = any(r.source == "LIVE" for r in rows)
    return rows, live, notes


# ------------------------------------------------------------------- panel
def render_signal_board_panel(st):
    st.markdown("#### 📋 Signal Board — tabulated index-option & stock signals")
    st.warning(sb.BOARD_HEADER)
    st.caption("Evidence: " + " · ".join(
        f"**{k}** = {v}" for k, v in sb.EVIDENCE_LEGEND.items()) +
        ". Green = bullish (BUY CE / BUY), red = bearish (BUY PE / SELL), "
        "grey = NO-TRADE. Index options first, then stocks. The page "
        "auto-refreshes every 30 s (existing terminal refresh); the board "
        "does not poll faster than that.")

    c1, c2, c3 = st.columns([1, 1, 2])
    sound_on = c1.toggle("🔔 Sound alerts", value=True, key="v7_board_sound")
    test_clicked = c2.button("Enable sound / test", key="v7_board_sound_test")
    mode = c3.radio("Filter", FILTERS, horizontal=True, key="v7_board_filter")
    st.caption("⚠️ Browser policy: sound can only play after you click once "
               "on this page -- press **Enable sound / test** at the start "
               "of the session (you should hear rising BUY then falling "
               "SELL tones). After that, each NEW live ACTIVE signal beeps "
               "once. NO-TRADE / WATCH / REJECTED / DEMO rows never beep.")
    if test_clicked:
        st.components.v1.html(sound_html(["buy", "sell"]), height=0)

    rows, live, notes = collect_engine_rows(st.session_state)
    board = st.session_state.setdefault(BOARD_KEY, sb.SignalBoard())
    seen = st.session_state.setdefault(SEEN_KEY, set())

    if live:
        alerts = board.submit_many(rows)
        display = board.sorted_rows()
        st.success("🟢 LIVE rows below come from engines that have run this "
                   "session (OI desk live Kite chain and/or NSE scanner). "
                   "Scanner stock rows stay WATCH until opening-range + "
                   "VWAP confirmation after 09:30 IST.")
    else:
        demo_board, _demo_alerts = sb.build_demo_board()
        # Engine rows that exist but are DEMO/manual are shown too, merged
        # through the same dedupe; synthetic demo rows fill the board so the
        # layout is visible before login. All labelled DEMO, none beep.
        demo_board.submit_many(rows)
        display = demo_board.sorted_rows()
        alerts = []
        st.info("🟠 DEMO board (not live) -- no live engine output in this "
                "session yet. Log in to Kite and let tab 04 Options OI Desk "
                "load a live chain, and/or wait for live NSE scanner data "
                "on tab 03; live rows will replace this demo board. "
                "DEMO rows never make a sound.")
    for note in notes:
        st.caption("• " + note)

    # Sound + banner: once per new LIVE ACTIVE signal_id, never repeats.
    new_alerts = [a for a in alerts if a.signal_id not in seen]
    for a in new_alerts:
        seen.add(a.signal_id)
        st.markdown(
            f"<div style='background:{'#dcfce7' if a.tone == 'buy' else '#fee2e2'};"
            f"border:2px solid {'#16a34a' if a.tone == 'buy' else '#dc2626'};"
            f"border-radius:12px;padding:10px 14px;font-weight:800'>"
            f"{'🟢' if a.tone == 'buy' else '🔴'} NEW SIGNAL: "
            f"{html.escape(a.message)} · {html.escape(a.time_ist)} IST</div>",
            unsafe_allow_html=True)
    if new_alerts and sound_on:
        st.components.v1.html(
            sound_html([a.tone for a in new_alerts]), height=0)

    filtered = sb.filter_rows(display, mode)
    newest_id = new_alerts[-1].signal_id if new_alerts else None
    st.markdown(table_html(filtered, newest_id=newest_id),
                unsafe_allow_html=True)
    st.download_button("⬇ Download board CSV", data=sb.rows_to_csv(filtered),
                       file_name="signal_board.csv", mime="text/csv",
                       key="v7_board_csv")
    with st.expander("Strategy evidence & excluded strategies (why some "
                     "setups never appear)"):
        st.markdown(
            "| Market | Board strategy | Evidence |\n|---|---|---|\n"
            "| Trend day | Intraday Momentum (VWAP + RVOL + opening-range hold) | LITERATURE |\n"
            "| Trend day | ORB, filtered (range size + RVOL + VWAP side) | LITERATURE/UNPROVEN-LOCAL |\n"
            "| Range day | VWAP / Fib 0.50 mean-reversion, debit-spread/calendar | UNPROVEN-LOCAL |\n"
            "| Volatile / expiry | Debit spread only, or stand aside | UNPROVEN-LOCAL |\n")
        for ex in sb.EXCLUDED_STRATEGIES:
            st.markdown(f"- **Excluded — {ex['name']}:** {ex['reason']}")
        st.caption("Strategy choice is the Unified router's regime decision "
                   "(tab 05); the board only tabulates it. Square-off "
                   "15:10 IST; no new entries before 09:30 IST.")
    return display
