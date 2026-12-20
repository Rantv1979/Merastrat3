"""Tests for signal_board.py + signal_board_panel pure helpers (v7).
Run: python3 test_signal_board.py . No Streamlit needed."""
import csv
import io
import sys

import signal_board as sb
import signal_board_panel as sbp
from sector_scanner import ScannerPick
from unified_strategy import Signal, UnifiedInputs, decide

FAIL = []
COUNT = [0]
def check(name, cond):
    COUNT[0] += 1
    print(("PASS " if cond else "FAIL ") + name)
    if not cond:
        FAIL.append(name)

def row(**kw):
    base = dict(time_ist="2026-01-05 09:45", instrument="NIFTY",
                segment="INDEX OPTION", signal="BUY CE",
                strategy=sb.STRATEGY_MAP["Momentum"][0], regime="TREND_UP",
                strike=26200, expiry="2026-01-08", entry=100.0, stop_loss=70.0,
                target1=145.0, target2=160.0, lots_or_qty=1, risk_rs=1950.0,
                score=80.0, evidence_level="LITERATURE", status="ACTIVE",
                reason="test", source="LIVE")
    base.update(kw)
    return sb.SignalRow(**base)

# --- schema
r = row()
check("row fields complete", set(r.to_dict()) == set(sb.ROW_FIELDS)
      and len(sb.ROW_FIELDS) == 21)
check("signal_id stable hash", row().signal_id == r.signal_id and len(r.signal_id) == 12)
check("rr auto-computed 1.5", r.rr_ratio == 1.5)
check("segment inferred stock", sb.SignalRow(
    time_ist="2026-01-05 09:45", instrument="RELIANCE", segment="",
    signal="BUY", strategy="x").segment == "STOCK")
try:
    row(signal="MAYBE"); check("bad signal rejected", False)
except ValueError:
    check("bad signal rejected", True)
try:
    row(status="OPEN"); check("bad status rejected", False)
except ValueError:
    check("bad status rejected", True)

# --- RR guard
check("rr div-zero guard", sb.compute_rr(100, 100, 150) is None)
check("rr missing guard", sb.compute_rr(None, 70, 145) is None
      and sb.compute_rr(100, None, 145) is None)
check("rr sell-side geometry", sb.compute_rr(100, 110, 85) == 1.5)

# --- tones
check("BUY CE buy tone", sb.tone_for_signal("BUY CE") == "buy")
check("BUY buy tone", sb.tone_for_signal("BUY") == "buy")
check("BUY PE sell-side tone", sb.tone_for_signal("BUY PE") == "sell")
check("SELL sell tone", sb.tone_for_signal("SELL") == "sell")
check("NO-TRADE no tone", sb.tone_for_signal("NO-TRADE") is None)

# --- alerts: only new ACTIVE buy/sell, once
b = sb.SignalBoard()
a = b.submit(row())
check("new ACTIVE alerts once", len(a) == 1 and a[0].tone == "buy")
check("repeat within cooldown: no alert, no duplicate",
      b.submit(row(time_ist="2026-01-05 09:55", entry=101.0)) == []
      and len(b.rows) == 1 and b.rows[0].entry == 101.0)
check("status update not duplicate",
      b.submit(row(time_ist="2026-01-05 10:00", status="EXPIRED")) == []
      and len(b.rows) == 1 and b.rows[0].status == "EXPIRED")
b2 = sb.SignalBoard()
check("WATCH no alert", b2.submit(row(status="WATCH")) == [])
check("WATCH->ACTIVE update alerts once",
      len(b2.submit(row(time_ist="2026-01-05 09:50", status="ACTIVE"))) == 1
      and len(b2.rows) == 1)
check("REJECTED no alert", sb.SignalBoard().submit(row(status="REJECTED")) == [])
check("NO-TRADE no alert", sb.SignalBoard().submit(
    sb.watch_row("SENSEX", "conflict", "2026-01-05 09:45", source="LIVE")) == [])
check("BUY PE alert is sell-side",
      sb.SignalBoard().submit(row(signal="BUY PE"))[0].tone == "sell")
b3 = sb.SignalBoard(cooldown_min=30)
b3.submit(row())
late = b3.submit(row(time_ist="2026-01-05 10:30"))
check("after cooldown: new row + new alert + new id",
      len(b3.rows) == 2 and len(late) == 1
      and b3.rows[0].signal_id != b3.rows[1].signal_id)
check("emitted ids tracked", len(b3.emitted_alert_ids) == 2)
b4 = sb.SignalBoard()
b4.submit(row())
check("expire_before marks EXPIRED", b4.expire_before("2026-01-05 10:00") == 1
      and b4.rows[0].status == "EXPIRED")

# --- excluded strategies never emitted
for name in ("Renko standalone", "Renko ORB", "Gap-chasing at 09:15",
             "Naked option buying in high IV"):
    try:
        sb.SignalBoard().submit(row(strategy=name))
        check(f"excluded blocked: {name}", False)
    except ValueError:
        check(f"excluded blocked: {name}", True)
check("excluded list has reasons", len(sb.EXCLUDED_STRATEGIES) == 3
      and all(e["reason"] for e in sb.EXCLUDED_STRATEGIES)
      and "35,620" in sb.EXCLUDED_STRATEGIES[0]["reason"]
      and "0.82" in sb.EXCLUDED_STRATEGIES[0]["reason"])

# --- strategy mapping / evidence
check("momentum LITERATURE", sb.board_strategy_for("Momentum", "TREND_UP")[1] == "LITERATURE")
check("ORB filtered evidence",
      sb.board_strategy_for("Opening Breakout", "TREND_UP")[1] == "LITERATURE/UNPROVEN-LOCAL")
check("fib range UNPROVEN-LOCAL",
      sb.board_strategy_for("Fib 0.50", "RANGE", "calendar")[1] == "UNPROVEN-LOCAL")
check("volatile debit-spread label",
      "debit spread" in sb.board_strategy_for("Momentum", "VOLATILE", "debit_spread")[0])
check("header unproven-200", ">=200" in sb.BOARD_HEADER and "UNPROVEN" in sb.BOARD_HEADER)

# --- builders from real engines
trend = decide(UnifiedInputs(
    first15_range_pct=0.55, expected_day_range_pct=0.9, vwap_slope_pct=0.12,
    breadth_pct_long=72, sector_agreement=0.6, india_vix=13, iv_percentile=40,
    dte=3, spread_pct=0.4, oi_bias=0.5, breakeven_move_pct=0.25,
    capital=500000, max_loss_per_lot=2500, momentum=Signal(1, 0.85)))
ur = sb.row_from_unified(trend, "NIFTY", "2026-01-05 09:45", source="LIVE")
check("unified TRADE -> ACTIVE BUY CE", ur.signal == "BUY CE" and ur.status == "ACTIVE"
      and ur.regime == "TREND_UP" and ur.evidence_level == "LITERATURE"
      and ur.lots_or_qty == 1 and ur.risk_rs == 3750.0)
conflict = decide(UnifiedInputs(
    first15_range_pct=0.55, expected_day_range_pct=0.9, vwap_slope_pct=0.12,
    breadth_pct_long=35, sector_agreement=-0.5, momentum=Signal(1, 0.9)))
cr = sb.row_from_unified(conflict, "SENSEX", "2026-01-05 09:45", source="LIVE")
check("unified conflict -> NO-TRADE WATCH, no alert",
      cr.signal == "NO-TRADE" and cr.status == "WATCH"
      and sb.SignalBoard().submit(cr) == [])
pick = ScannerPick(symbol="DEMOIT1", sector="NIFTY IT", direction="LONG",
                   last=4231.5, pct_change=3.21, rvol=2.1, score=5.7,
                   sector_pct_change=1.10, reason="aligned")
pr = sb.row_from_scanner_pick(pick, "2026-01-05 09:20", source="LIVE")
check("scanner pick unconfirmed = WATCH BUY, no alert",
      pr.signal == "BUY" and pr.status == "WATCH" and pr.segment == "STOCK"
      and sb.SignalBoard().submit(pr) == [])
pr2 = sb.row_from_scanner_pick(pick, "2026-01-05 09:50", source="LIVE",
                               confirmed=True)
check("scanner pick confirmed = ACTIVE + alert",
      pr2.status == "ACTIVE" and len(sb.SignalBoard().submit(pr2)) == 1)
short = ScannerPick(symbol="DEMOREAL1", sector="NIFTY REALTY",
                    direction="SHORT", last=826.2, pct_change=-2.8, score=5.0,
                    reason="aligned down")
check("scanner SHORT -> SELL sell-side",
      sb.row_from_scanner_pick(short, confirmed=True).signal == "SELL")

# --- ordering + filters + CSV
b5 = sb.SignalBoard()
b5.submit_many([pr2, row(), row(instrument="BANKNIFTY", signal="BUY PE",
                                time_ist="2026-01-05 09:46")])
ordered = b5.sorted_rows()
check("indices first, then stocks",
      [x.segment for x in ordered] == ["INDEX OPTION", "INDEX OPTION", "STOCK"])
check("filter index options", len(sb.filter_rows(ordered, "Index Options")) == 2)
check("filter stocks", len(sb.filter_rows(ordered, "Stocks")) == 1)
check("filter active only", len(sb.filter_rows(ordered, "Active only")) == 3
      and len(sb.filter_rows([pr], "Active only")) == 0)
check("filter all", len(sb.filter_rows(ordered, "All")) == 3)
text = sb.rows_to_csv(ordered)
parsed = list(csv.DictReader(io.StringIO(text)))
check("csv header + rows", text.splitlines()[0].split(",") == sb.ROW_FIELDS
      and len(parsed) == 3 and parsed[0]["instrument"] in ("NIFTY", "BANKNIFTY")
      and parsed[0]["evidence_level"] != "")
check("csv empty board header only",
      sb.rows_to_csv([]).strip().split(",") == sb.ROW_FIELDS)

# --- demo scenarios through real engines
scenarios = sb.demo_scenarios()
check("demo 3 scenarios", len(scenarios) == 3)
all_rows = [r for _t, bd, _a in scenarios for r in bd.rows]
check("demo rows all DEMO + evidence tagged",
      all(r.source == "DEMO" and r.evidence_level in sb.EVIDENCE_LEGEND
          for r in all_rows))
check("demo has BUY CE, BUY PE, NO-TRADE",
      {"BUY CE", "BUY PE", "NO-TRADE"} <= {r.signal for r in all_rows})
check("demo alerts only ACTIVE buy/sell",
      all(a.tone in ("buy", "sell") for _t, _bd, alerts in scenarios
          for a in alerts))
check("demo no excluded strategy",
      not any(sb.is_excluded_strategy(r.strategy) for r in all_rows))

# --- panel pure helpers (no Streamlit)
check("sound buy rising 660->880", "660" in sbp.sound_html(["buy"])
      and sbp.sound_html(["buy"]).index("660") < sbp.sound_html(["buy"]).index("880"))
check("sound sell falling 880->660",
      sbp.sound_html(["sell"]).index("880") < sbp.sound_html(["sell"]).index("660"))
check("sound empty for no tones", sbp.sound_html([]) == ""
      and sbp.sound_html(["no-trade"]) == "")
check("pill colours by direction", "#dcfce7" in sbp.signal_pill("BUY CE")
      and "#fee2e2" in sbp.signal_pill("BUY PE")
      and "#e5e7eb" in sbp.signal_pill("NO-TRADE"))
html_out = sbp.table_html([row()], newest_id=row().signal_id)
check("table html has instrument + highlight", "NIFTY" in html_out
      and "fef9c3" in html_out)
rows, live, notes = sbp.collect_engine_rows({})
check("empty session: no fabricated live rows", rows == [] and live is False
      and len(notes) == 3)
rows, live, _n = sbp.collect_engine_rows(
    {"v7_unified_decision": {"decision": trend, "index": "NIFTY"}})
check("manual unified labelled DEMO not live",
      len(rows) == 1 and rows[0].source == "DEMO" and live is False)

print(f"\n{COUNT[0]} checks, " + ("all passed" if not FAIL else f"{len(FAIL)} FAILED: {FAIL}"))
sys.exit(1 if FAIL else 0)
