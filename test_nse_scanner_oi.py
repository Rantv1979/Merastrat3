"""Tests for v5 core: nse_data parsers/fetch-fallback, sector_scanner,
oi_levels, unified_adapter. Pure/synthetic only -- the fetch tests use a fake
session, so no network and no broker. Run: python3 test_nse_scanner_oi.py
"""
import os
import sys
import tempfile
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import nse_data
from nse_data import parse_sector_heatmap, parse_movers, fetch_sector_heatmap
from sector_scanner import StockRow, rank_sectors, select_movers, normalize_sector
from oi_levels import (compute_oi_levels, make_snapshot, wall_shift,
                       momentum_direction, select_first_otm, build_paper_intent,
                       OIHistory, IST)
from unified_adapter import to_unified_fields, build_unified_inputs
from unified_strategy import UnifiedInputs

FAIL = []
def check(name, cond):
    print(("PASS " if cond else "FAIL ") + name)
    if not cond:
        FAIL.append(name)

# ---------------------------------------------------------------- NSE fixtures
# Realistic allIndices shape: advances/declines are strings, broad indices mixed in.
ALL_INDICES = {"data": [
    {"index": "NIFTY 50", "indexSymbol": "NIFTY 50", "last": 26120.45,
     "variation": 118.3, "percentChange": 0.45, "open": 26050.0, "high": 26180.0,
     "low": 26010.0, "previousClose": 26002.15, "advances": "34", "declines": "16",
     "unchanged": "0"},
    {"index": "NIFTY IT", "indexSymbol": "NIFTY IT", "last": 41250.10,
     "variation": 577.0, "percentChange": 1.42, "open": 40700.0, "high": 41300.0,
     "low": 40650.0, "previousClose": 40673.10, "advances": "8", "declines": "2",
     "unchanged": "0"},
    {"index": "NIFTY BANK", "indexSymbol": "NIFTY BANK", "last": 51280.0,
     "variation": 437.0, "percentChange": 0.86, "open": 50900.0, "high": 51350.0,
     "low": 50850.0, "previousClose": 50843.0, "advances": "9", "declines": "3",
     "unchanged": "0"},
    {"index": "NIFTY REALTY", "indexSymbol": "NIFTY REALTY", "last": 968.35,
     "variation": -11.3, "percentChange": -1.15, "open": 978.0, "high": 982.0,
     "low": 965.0, "previousClose": 979.65, "advances": "1", "declines": "9",
     "unchanged": "0"},
    {"index": "NIFTY FMCG", "indexSymbol": "NIFTY FMCG", "last": 58920.0,
     "variation": 47.0, "percentChange": 0.08, "open": 58850.0, "high": 59010.0,
     "low": 58790.0, "previousClose": 58873.0, "advances": "9", "declines": "6",
     "unchanged": "0"},
    {"index": "INDIA VIX", "indexSymbol": "INDIA VIX", "last": 13.42,
     "variation": -0.21, "percentChange": -1.54, "previousClose": 13.63,
     "advances": "0", "declines": "0", "unchanged": "0"},
], "timestamp": "20-Dec-2026 09:15:00"}

sectors = parse_sector_heatmap(ALL_INDICES)
check("heatmap parses sectors, drops broad/VIX",
      [s.name for s in sectors] == ["NIFTY IT", "NIFTY BANK", "NIFTY REALTY", "NIFTY FMCG"])
check("heatmap typed fields + breadth share",
      sectors[0].pct_change == 1.42 and sectors[0].advances == 8
      and abs(sectors[0].breadth_share - 0.8) < 1e-9)
check("heatmap include_broad keeps NIFTY 50",
      parse_sector_heatmap(ALL_INDICES, include_broad=True)[0].name == "NIFTY 50")
check("heatmap garbage payload -> []", parse_sector_heatmap({"nope": 1}) == []
      and parse_sector_heatmap(None) == [])

# Realistic live-analysis-variations shape: grouped, allSec preferred.
VARIATIONS = {
    "NIFTY": {"data": [{"symbol": "TCS", "series": "EQ", "openPrice": 4100.0,
                        "highPrice": 4250.0, "lowPrice": 4090.0, "ltp": 4231.5,
                        "netPrice": 131.5, "prev_price": 4100.0,
                        "trade_quantity": 2210000, "turnover": 934000000.0,
                        "perChange": 3.21}], "timestamp": "20-Dec-2026 09:15"},
    "allSec": {"data": [
        {"symbol": "TCS", "series": "EQ", "openPrice": 4100.0, "highPrice": 4250.0,
         "lowPrice": 4090.0, "ltp": 4231.5, "netPrice": 131.5, "prev_price": 4100.0,
         "trade_quantity": 2210000, "turnover": 934000000.0, "perChange": 3.21},
        {"symbol": "INFY", "series": "EQ", "openPrice": 1820.0, "highPrice": 1905.0,
         "lowPrice": 1815.0, "ltp": 1898.0, "netPrice": 78.0, "prev_price": 1820.0,
         "trade_quantity": 3100000, "turnover": 588000000.0, "perChange": 4.29},
        {"symbol": "DLF", "series": "EQ", "openPrice": 850.0, "highPrice": 855.0,
         "lowPrice": 820.0, "ltp": 826.2, "netPrice": -23.8, "prev_price": 850.0,
         "trade_quantity": 1400000, "turnover": 116000000.0, "perChange": -2.80},
    ], "timestamp": "20-Dec-2026 09:15"},
}
movers = parse_movers(VARIATIONS)
check("movers prefer allSec group", [m.symbol for m in movers] == ["TCS", "INFY", "DLF"])
check("movers typed fields", movers[0].last == 4231.5 and movers[0].pct_change == 3.21
      and movers[0].volume == 2210000)
check("movers flat list accepted",
      parse_movers(VARIATIONS["allSec"]["data"])[1].symbol == "INFY")

# ---------------------------------------------------------------- fetch fallback (fake session, no network)
class FakeResp:
    def __init__(self, status, payload=None):
        self.status_code, self._payload = status, payload
    def json(self):
        return self._payload

class FakeSession:
    def __init__(self, api_status, payload=None):
        self.headers, self.api_status, self.payload = {}, api_status, payload
        self.home_calls = self.api_calls = 0
    def get(self, url, timeout=None):
        if "/api/" in url:
            self.api_calls += 1
            return FakeResp(self.api_status, self.payload)
        self.home_calls += 1
        return FakeResp(200, {})

nse_data.clear_cache()
sleeps = []
blocked = FakeSession(403)
result = fetch_sector_heatmap(session=blocked, _sleep=sleeps.append)
check("403 -> DEMO fallback, labelled + stale + error",
      result.source == "DEMO" and result.is_demo and result.stale
      and result.error and result.data)
check("403 retries max 2 with backoff + homepage handshake each time",
      blocked.api_calls == 3 and blocked.home_calls == 3 and sleeps == [1.0, 2.0])

nse_data.clear_cache()
good = FakeSession(200, ALL_INDICES)
live = fetch_sector_heatmap(session=good, _sleep=lambda s: None)
check("200 -> NSE source, fresh", live.source == "NSE" and not live.stale
      and live.data[0].name == "NIFTY IT")
again = fetch_sector_heatmap(session=good, _sleep=lambda s: None)
check("5-min cache: second fetch makes no API call",
      good.api_calls == 1 and again.source == "NSE")
nse_data.clear_cache()

# ---------------------------------------------------------------- sector ranking
ranking = rank_sectors(sectors)
check("trending up = IT, BANK (strongest first)",
      [s.name for s in ranking.trending_up] == ["NIFTY IT", "NIFTY BANK"])
check("trending down = REALTY; FMCG flat",
      [s.name for s in ranking.trending_down] == ["NIFTY REALTY"]
      and ranking.ranked[-1].direction in ("FLAT", "DOWN"))
# breadth tilt: +0.6% broad beats +0.8% narrow, and narrow is not a trend
tilt = rank_sectors([
    {"name": "NIFTY NARROW", "pct_change": 0.8, "advances": 2, "declines": 8},
    {"name": "NIFTY BROAD", "pct_change": 0.6, "advances": 9, "declines": 1}])
check("breadth tilt outranks narrow move; narrow not trending",
      tilt.ranked[0].name == "NIFTY BROAD"
      and [s.name for s in tilt.trending_up] == ["NIFTY BROAD"])
check("sector name normalisation", normalize_sector("NIFTY IT") == "IT"
      and normalize_sector("Information Technology") == "IT"
      and normalize_sector("Banking") == "BANK")

# ---------------------------------------------------------------- >2% selection
stocks = [
    StockRow("TCS", sector="IT", last=4231.5, pct_change=3.21, volume=2210000, rvol=2.1),
    StockRow("INFY", sector="Information Technology", last=1898.0, pct_change=4.29,
             volume=3100000, rvol=1.4),
    StockRow("WIPRO", sector="IT", last=545.0, pct_change=1.50, volume=900000, rvol=1.1),
    StockRow("TECHM", sector="IT", last=1610.0, pct_change=-2.60, volume=700000, rvol=1.8),
    StockRow("DLF", sector="REALTY", last=826.2, pct_change=-2.80, volume=1400000, rvol=1.9),
    StockRow("LODHA", sector="REALTY", last=1420.0, pct_change=2.50, volume=600000, rvol=1.2),
    StockRow("ITC", sector="FMCG", last=512.0, pct_change=4.00, volume=5000000, rvol=2.5),
    StockRow("HDFCBANK", sector="BANK", last=1745.0, pct_change=2.05, volume=2800000, rvol=0.9),
]
picks = select_movers(ranking, stocks, threshold_pct=2.0, snapshot_time="09:15")
picked = {p.symbol: p for p in picks}
check("aligned >2% picks only (long IT/BANK, short REALTY)",
      set(picked) == {"TCS", "INFY", "DLF", "HDFCBANK"})
check("pick directions aligned with sector",
      picked["TCS"].direction == "LONG" and picked["DLF"].direction == "SHORT")
check("below-threshold / counter-trend / flat-sector excluded",
      not ({"WIPRO", "TECHM", "LODHA", "ITC"} & set(picked)))
check("picks ranked best-first with plain-English reason",
      picks[0].score >= picks[-1].score and "09:15" in picks[0].reason
      and "paper only" in picks[0].reason)
check("top_n cap", len(select_movers(ranking, stocks, top_n=2)) == 2)
check("min_rvol gate excludes unverified/weak volume",
      {p.symbol for p in select_movers(ranking, stocks, min_rvol=1.5)} == {"TCS", "DLF"})
check("min_price gate", "HDFCBANK" not in
      {p.symbol for p in select_movers(ranking, stocks, min_price=1800)})
check("sector_map attaches sector to NSE movers",
      {p.symbol for p in select_movers(ranking, movers,
       sector_map={"TCS": "IT", "INFY": "IT", "DLF": "REALTY"})}
      == {"TCS", "INFY", "DLF"})
check("no sector known -> no pick", select_movers(ranking, movers) == [])

# ---------------------------------------------------------------- OI levels
SPOT = 26120.0
def chain_row(strike, typ, oi, oi_chg, bid, ask, delta):
    mid = (bid + ask) / 2
    return {"strike": strike, "type": typ, "symbol": f"NIFTY{int(strike)}{typ}",
            "lot": 65, "ltp": mid, "oi": oi, "oi_chg": oi_chg, "volume": 100000,
            "bid": bid, "ask": ask, "spread_pct": (ask - bid) / mid * 100,
            "iv_pct": 12.5, "delta": delta}

CHAIN = [
    chain_row(25900, "PE", 1000000, 120000, 42.0, 42.6, -0.22),
    chain_row(26000, "PE", 1800000, 300000, 68.0, 68.8, -0.34),
    chain_row(26100, "PE", 700000, 80000, 105.0, 106.2, -0.46),
    chain_row(26200, "PE", 500000, 20000, 152.0, 153.5, -0.58),
    chain_row(26100, "CE", 600000, 40000, 138.0, 139.4, 0.55),
    chain_row(26200, "CE", 800000, 60000, 118.0, 119.5, 0.44),
    chain_row(26300, "CE", 1500000, 100000, 82.0, 82.9, 0.33),
    chain_row(26400, "CE", 900000, 50000, 54.0, 54.7, 0.23),
]
levels = compute_oi_levels(CHAIN, SPOT)
check("support = max PE OI below spot", levels.support == 26000)
check("resistance = max CE OI above spot", levels.resistance == 26300)
check("secondary walls", levels.secondary_supports[0].strike == 25900
      and levels.secondary_resistances[0].strike == 26400)
check("PCR = PE OI / CE OI", abs(levels.pcr - 4000000 / 3800000) < 1e-9
      and levels.total_ce_oi == 3800000 and levels.total_pe_oi == 4000000)
check("OI-change walls + bias (PE build dominates)",
      levels.oi_change_support.strike == 26000
      and levels.oi_change_resistance.strike == 26300
      and levels.oi_change_bias > 0.3)
check("max pain computed", levels.max_pain in (26000, 26100, 26200, 26300))

now = datetime.now(IST)
snap1 = make_snapshot(CHAIN, SPOT, timestamp=now - timedelta(minutes=5))
shifted = [dict(r, oi=(2200000 if (r["strike"] == 26100 and r["type"] == "PE")
                       else 400000 if (r["strike"] == 26200 and r["type"] == "CE")
                       else r["oi"])) for r in CHAIN]
snap2 = make_snapshot(shifted, SPOT, timestamp=now)
shift = wall_shift(snap1, snap2)
check("wall shift: support stepped up 26000 -> 26100",
      shift.support_from == 26000 and shift.support_to == 26100
      and shift.support_shift == 100 and any("support" in n for n in shift.notes))
check("snapshot staleness", snap1.is_stale(now, max_age_min=7) is False
      and make_snapshot(CHAIN, SPOT, timestamp=now - timedelta(minutes=10)).is_stale(now))

history = OIHistory(maxlen=2)
history.add(snap1); history.add(snap2); history.add(snap2)
check("OIHistory keeps last N", len(history) == 2 and history.latest() is snap2)
with tempfile.TemporaryDirectory() as tmp:
    path = os.path.join(tmp, "oi.json")
    history.save_json(path)
    loaded = OIHistory.load_json(path)
    check("OIHistory JSON round-trip", len(loaded) == 2
          and loaded.latest().levels.support == 26100
          and loaded.latest().timestamp == snap2.timestamp)

check("momentum bullish (above VWAP+open, PE build)",
      momentum_direction(SPOT, vwap=26080, open_price=26050,
                         oi_change_bias=levels.oi_change_bias).direction == "BULLISH")
check("momentum conflict -> NEUTRAL",
      momentum_direction(SPOT, vwap=26080, open_price=26050,
                         oi_change_bias=-0.6).direction == "NEUTRAL")
check("momentum bearish", momentum_direction(25980, vwap=26080, open_price=26050,
      oi_change_bias=-0.5).direction == "BEARISH")

# ---------------------------------------------------------------- 1st OTM + intent
ce = select_first_otm(CHAIN, SPOT, "BULLISH", expected_move_pct=1.2, qty=65)
check("1st OTM CE above spot, entry at ask",
      ce.ok and ce.strike == 26200 and ce.entry_price == 119.5 and ce.delta == 0.44)
pe = select_first_otm(CHAIN, SPOT, "BEARISH", expected_move_pct=1.2, qty=65)
check("1st OTM PE below spot, entry at ask",
      pe.ok and pe.strike == 26100 and pe.entry_price == 106.2)
wide = [dict(r, bid=110.0, ask=125.0) if (r["strike"] == 26200 and r["type"] == "CE")
        else r for r in CHAIN]
wide_sel = select_first_otm(wide, SPOT, "BULLISH")
check("spread > 1.5% veto", not wide_sel.ok
      and any("spread" in v for v in wide_sel.vetoes))
check("expected-move < breakeven+2x friction veto",
      not select_first_otm(CHAIN, SPOT, "BULLISH",
                           expected_move_pct=0.30, qty=65).ok)

intent = build_paper_intent(CHAIN, SPOT, "BULLISH", snapshot=snap2, now=now,
                            expected_move_pct=1.2, qty=65)
check("paper intent ok: ask entry, premium stop, wall target, 15:10 square-off",
      intent.ok and intent.status == "PAPER_INTENT" and intent.entry_price == 119.5
      and intent.stop_premium == round(119.5 * 0.7, 2)
      and intent.target_level == 26300 and intent.reward_risk > 1.0
      and intent.square_off == "15:10" and intent.invalidation_level == 26100)
stale_intent = build_paper_intent(
    CHAIN, SPOT, "BULLISH", now=now, expected_move_pct=1.2, qty=65,
    snapshot=make_snapshot(CHAIN, SPOT, timestamp=now - timedelta(minutes=10)))
check("stale snapshot (>7 min) blocks entry", not stale_intent.ok
      and any("min old" in v for v in stale_intent.vetoes))
check("intent to_dict serialisable shape",
      intent.to_dict()["status"] == "PAPER_INTENT"
      and intent.to_dict()["selection"]["strike"] == 26200)

# ---------------------------------------------------------------- adapter
fields = to_unified_fields(ranking, snap1)
check("adapter returns exactly the 4 UnifiedInputs fields",
      set(fields) == {"sector_agreement", "oi_bias",
                      "distance_to_wall_pct", "breadth_pct_long"})
check("adapter: bullish sectors -> agreement + breadth up",
      fields["sector_agreement"] > 0.2 and fields["breadth_pct_long"] > 50)
check("adapter: PE-build/PCR>1 -> positive oi_bias", fields["oi_bias"] > 0)
check("adapter: nearest wall distance % (support 26000)",
      abs(fields["distance_to_wall_pct"] - (120 / SPOT * 100)) < 0.01)
check("adapter: no data -> neutral defaults",
      to_unified_fields() == {"sector_agreement": 0.0, "oi_bias": 0.0,
                              "distance_to_wall_pct": 1.0, "breadth_pct_long": 50.0})
base = UnifiedInputs(index="NIFTY", spot=SPOT)
built = build_unified_inputs(base, ranking, snap1, spread_pct=0.4)
check("build_unified_inputs applies fields, base unmutated",
      built.sector_agreement == fields["sector_agreement"]
      and built.spread_pct == 0.4 and base.sector_agreement == 0.0)

print("\n" + ("all passed" if not FAIL else f"{len(FAIL)} FAILED: {FAIL}"))
sys.exit(1 if FAIL else 0)
