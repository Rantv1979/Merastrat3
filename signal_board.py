"""Institutional Signal Board (v7) -- pure logic, paper/research only.

Tabulates BUY/SELL-family signals from the EXISTING engines into one board:
the Unified Regime-Adaptive router (unified_strategy.Decision), the OI-desk
paper intent (oi_levels.PaperIntent) and the sector scanner
(sector_scanner.ScannerPick). This module does NOT re-implement any router,
scanner or OI logic -- it only translates their outputs into board rows,
dedupes repeats inside a cooldown, and decides which rows may raise an
alert event (the Streamlit panel turns alert events into sound).

Honesty rules baked in:
- No strategy here is claimed proven or 100%. Every row carries an
  evidence_level tag (LITERATURE / LITERATURE/UNPROVEN-LOCAL /
  UNPROVEN-LOCAL). Judge on expectancy AFTER costs, not win rate.
- Profitability is UNPROVEN until >=200 forward paper trades under frozen
  rules (BOARD_HEADER, shown on the board).
- EXCLUDED_STRATEGIES are never emitted: submit() raises on them.
- NO-TRADE / WATCH / REJECTED / EXPIRED rows never alert. Only a NEW
  ACTIVE buy/sell-family row alerts, once per signal_id. BUY PE is a
  bearish (sell-side) signal for tone/colour purposes.
- Paper only: no broker orders, no network, no Streamlit import.
"""
import csv
import hashlib
import io
from dataclasses import dataclass, field, fields
from datetime import datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))

BOARD_HEADER = ("PAPER ONLY -- no broker orders. Profitability is UNPROVEN until "
                ">=200 forward paper trades under frozen rules. No strategy works "
                "100%; judge expectancy after costs, not win rate.")
EVIDENCE_LEGEND = {
    "LITERATURE": "supported by published intraday research (conditional, not a guarantee)",
    "LITERATURE/UNPROVEN-LOCAL": "literature-supported idea, not yet proven on our own forward paper trades",
    "UNPROVEN-LOCAL": "local hypothesis only -- no local forward evidence yet",
}
INDEX_INSTRUMENTS = ("NIFTY", "BANKNIFTY", "SENSEX", "BANKEX")
SIGNALS = ("BUY CE", "BUY PE", "BUY", "SELL", "NO-TRADE")
STATUSES = ("ACTIVE", "WATCH", "REJECTED", "EXPIRED")
SOURCES = ("LIVE", "DEMO")
DEFAULT_COOLDOWN_MIN = 30

# Router setup name (unified_strategy.Decision.setup) ->
# (board strategy name, evidence_level). Trend-adaptive selection itself is
# the router's job (regime -> eligible setups); this is only the labelling.
# "Momentum" in a VOLATILE regime is relabelled by board_strategy_for().
STRATEGY_MAP = {
    "Momentum": ("Intraday Momentum (VWAP + RVOL + opening-range hold)", "LITERATURE"),
    "Opening Breakout": ("ORB, filtered (range size + RVOL + VWAP side)",
                         "LITERATURE/UNPROVEN-LOCAL"),
    "5m Scalp": ("5m Scalp pullback (trend direction only)", "UNPROVEN-LOCAL"),
    "Fib 0.50": ("VWAP / Fib 0.50 mean-reversion (range day)", "UNPROVEN-LOCAL"),
    "Opening Reverse": ("Opening Reverse / VWAP mean-reversion (range day)",
                        "UNPROVEN-LOCAL"),
}
SCANNER_STRATEGY = ("Sector momentum continuation (09:15 scanner, confirm after 09:30)",
                    "UNPROVEN-LOCAL")
OI_STRATEGY = ("OI-desk 1st-OTM momentum (paper intent)", "UNPROVEN-LOCAL")
NO_TRADE_STRATEGY = ("No trade -- stand aside", "UNPROVEN-LOCAL")

# Never emitted by the board, with the reason recorded for the UI/docs.
EXCLUDED_STRATEGIES = (
    {"name": "Renko standalone",
     "reason": "local evidence negative: 35,620 stock trades, PF 0.82, net "
               "negative after costs (indices: 758 trades, PF 0.895). "
               "Confirmation-only inside the router, never a trigger."},
    {"name": "Gap-chasing at 09:15",
     "reason": "NSE gap continuation <50% in all buckets; 09:15 movers are a "
               "watchlist, entries only after 09:30 with opening-range + "
               "VWAP confirmation."},
    {"name": "Naked option buying in high IV",
     "reason": "variance risk premium headwind: rich IV makes naked premium "
               "bleed; use a debit spread or stand aside (router enforces "
               "this via expression selection)."},
)
_EXCLUDED_MARKERS = ("renko standalone", "renko orb standalone", "gap-chas",
                     "gap chas", "naked option buying in high iv",
                     "naked buying in high iv")


def is_excluded_strategy(name):
    text = str(name or "").strip().lower()
    if text == "renko" or text.startswith("renko "):
        return True
    return any(marker in text for marker in _EXCLUDED_MARKERS)


def board_strategy_for(setup, regime=None, expression=None):
    """(board strategy, evidence_level) for a router setup + regime."""
    if not setup:
        return NO_TRADE_STRATEGY
    if regime == "VOLATILE":
        return ("Volatile-day debit spread only (defined risk; stand aside "
                "if no strong aligned momentum)", "UNPROVEN-LOCAL")
    name, evidence = STRATEGY_MAP.get(setup, (str(setup), "UNPROVEN-LOCAL"))
    if expression in ("debit_spread", "calendar"):
        name = f"{name} via {expression.replace('_', ' ')}"
    return name, evidence


def tone_for_signal(signal):
    """'buy' (bullish, rising tone) / 'sell' (bearish, falling) / None.

    BUY PE is bearish despite the word BUY -- you are buying a put because
    you expect the index to fall."""
    if signal in ("BUY CE", "BUY"):
        return "buy"
    if signal in ("BUY PE", "SELL"):
        return "sell"
    return None


def compute_rr(entry, stop_loss, target1):
    """Reward:risk to target1, or None when it cannot be computed honestly
    (missing prices or zero risk distance -- never divide by zero)."""
    try:
        entry, stop_loss, target1 = float(entry), float(stop_loss), float(target1)
    except (TypeError, ValueError):
        return None
    risk = abs(entry - stop_loss)
    if risk <= 0:
        return None
    return round(abs(target1 - entry) / risk, 2)


def _fmt_time(value):
    if isinstance(value, datetime):
        dt = value if value.tzinfo else value.replace(tzinfo=IST)
        return dt.astimezone(IST).strftime("%Y-%m-%d %H:%M")
    if value is None:
        return datetime.now(IST).strftime("%Y-%m-%d %H:%M")
    return str(value)


def _parse_time(text):
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%H:%M", "%H:%M:%S"):
        try:
            dt = datetime.strptime(str(text).strip(), fmt)
        except (TypeError, ValueError):
            continue
        if fmt.startswith("%H"):
            today = datetime.now(IST).date()
            dt = dt.replace(year=today.year, month=today.month, day=today.day)
        return dt.replace(tzinfo=IST)
    try:
        dt = datetime.fromisoformat(str(text))
        return dt if dt.tzinfo else dt.replace(tzinfo=IST)
    except (TypeError, ValueError):
        return None


def _stable_id(instrument, strategy, signal, source, time_ist):
    date_part = str(time_ist)[:10]
    raw = f"{instrument}|{strategy}|{signal}|{source}|{date_part}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


@dataclass
class SignalRow:
    time_ist: str
    instrument: str
    segment: str                 # INDEX OPTION / STOCK
    signal: str                  # BUY CE / BUY PE / BUY / SELL / NO-TRADE
    strategy: str
    regime: str = ""             # router regime / trend description
    strike: float = None
    expiry: str = None
    entry: float = None
    stop_loss: float = None
    target1: float = None
    target2: float = None
    rr_ratio: float = None
    lots_or_qty: float = None
    risk_rs: float = None
    score: float = None
    evidence_level: str = "UNPROVEN-LOCAL"
    status: str = "WATCH"        # ACTIVE / WATCH / REJECTED / EXPIRED
    reason: str = ""
    source: str = "DEMO"         # LIVE / DEMO
    signal_id: str = ""

    def __post_init__(self):
        self.time_ist = _fmt_time(self.time_ist)
        self.instrument = str(self.instrument or "").strip().upper()
        if self.segment not in ("INDEX OPTION", "STOCK"):
            self.segment = ("INDEX OPTION" if self.instrument in INDEX_INSTRUMENTS
                            else "STOCK")
        if self.signal not in SIGNALS:
            raise ValueError(f"unknown signal {self.signal!r}; expected one of {SIGNALS}")
        if self.status not in STATUSES:
            raise ValueError(f"unknown status {self.status!r}; expected one of {STATUSES}")
        if self.source not in SOURCES:
            raise ValueError(f"unknown source {self.source!r}; expected one of {SOURCES}")
        if self.rr_ratio is None:
            self.rr_ratio = compute_rr(self.entry, self.stop_loss, self.target1)
        if not self.signal_id:
            self.signal_id = _stable_id(self.instrument, self.strategy,
                                        self.signal, self.source, self.time_ist)

    @property
    def tone(self):
        return tone_for_signal(self.signal)

    def to_dict(self):
        return {f.name: getattr(self, f.name) for f in fields(self)}


ROW_FIELDS = [f.name for f in fields(SignalRow)]


@dataclass
class AlertEvent:
    signal_id: str
    instrument: str
    signal: str
    tone: str                    # buy / sell
    time_ist: str
    strategy: str
    message: str = ""

    def to_dict(self):
        return {f.name: getattr(self, f.name) for f in fields(self)}


class SignalBoard:
    """Deduped board + once-per-signal alert emission.

    Same instrument+strategy+signal re-submitted within cooldown_min
    updates the existing row (status/prices/score/reason) instead of
    duplicating it. An alert fires only when a row first becomes ACTIVE
    with a buy/sell-family signal and that signal_id has never alerted.
    """

    def __init__(self, cooldown_min=DEFAULT_COOLDOWN_MIN):
        self.cooldown_min = cooldown_min
        self.rows = []
        self.emitted_alert_ids = set()

    def _find_duplicate(self, row):
        new_t = _parse_time(row.time_ist)
        for existing in reversed(self.rows):
            if (existing.instrument, existing.strategy, existing.signal) != \
                    (row.instrument, row.strategy, row.signal):
                continue
            old_t = _parse_time(existing.time_ist)
            if new_t is None or old_t is None:
                return existing          # unparseable time: dedupe, don't spam
            if abs((new_t - old_t).total_seconds()) <= self.cooldown_min * 60:
                return existing
            return None                  # latest match is outside cooldown
        return None

    def _maybe_alert(self, row):
        if row.status != "ACTIVE" or row.tone is None:
            return []
        if row.signal_id in self.emitted_alert_ids:
            return []
        self.emitted_alert_ids.add(row.signal_id)
        return [AlertEvent(
            signal_id=row.signal_id, instrument=row.instrument,
            signal=row.signal, tone=row.tone, time_ist=row.time_ist,
            strategy=row.strategy,
            message=f"{row.signal} {row.instrument} -- {row.strategy} "
                    f"({row.source}, paper only)")]

    def submit(self, row):
        """Add/update a row -> list[AlertEvent] (0 or 1). Raises on excluded
        strategies so the board can never emit them."""
        if is_excluded_strategy(row.strategy):
            raise ValueError(f"excluded strategy must never reach the board: "
                             f"{row.strategy!r}")
        dup = self._find_duplicate(row)
        if dup is not None:
            keep_id, keep_time = dup.signal_id, dup.time_ist
            for name in ROW_FIELDS:
                if name not in ("signal_id", "time_ist"):
                    setattr(dup, name, getattr(row, name))
            dup.signal_id, dup.time_ist = keep_id, keep_time
            return self._maybe_alert(dup)
        if any(r.signal_id == row.signal_id for r in self.rows):
            # Same identity after the cooldown: a genuinely new occurrence.
            n = 2
            while any(r.signal_id == f"{row.signal_id}-{n}" for r in self.rows):
                n += 1
            row.signal_id = f"{row.signal_id}-{n}"
        self.rows.append(row)
        return self._maybe_alert(row)

    def submit_many(self, rows):
        alerts = []
        for row in rows or []:
            alerts.extend(self.submit(row))
        return alerts

    def sorted_rows(self):
        """Index options first, then stocks; ACTIVE before WATCH/REJECTED/
        EXPIRED inside each segment; higher score first."""
        status_rank = {"ACTIVE": 0, "WATCH": 1, "REJECTED": 2, "EXPIRED": 3}
        return sorted(self.rows, key=lambda r: (
            0 if r.segment == "INDEX OPTION" else 1,
            status_rank.get(r.status, 9),
            -(r.score or 0.0), r.instrument, r.time_ist))

    def expire_before(self, cutoff):
        """Mark rows older than cutoff (datetime or 'YYYY-MM-DD HH:MM')
        EXPIRED. Returns how many changed. Expired rows never alert."""
        cut = cutoff if isinstance(cutoff, datetime) else _parse_time(cutoff)
        if cut is None:
            return 0
        changed = 0
        for row in self.rows:
            t = _parse_time(row.time_ist)
            if t is not None and t < cut and row.status != "EXPIRED":
                row.status = "EXPIRED"
                changed += 1
        return changed


def filter_rows(rows, mode="All"):
    """Pure board filters: All / Index Options / Stocks / Active only."""
    rows = list(rows or [])
    key = str(mode or "All").strip().lower()
    if key in ("all", ""):
        return rows
    if key in ("index options", "index", "indices"):
        return [r for r in rows if r.segment == "INDEX OPTION"]
    if key in ("stocks", "stock"):
        return [r for r in rows if r.segment == "STOCK"]
    if key in ("active only", "active"):
        return [r for r in rows if r.status == "ACTIVE"]
    raise ValueError(f"unknown filter {mode!r}")


def rows_to_csv(rows):
    """CSV text: header (ROW_FIELDS) + one line per row, None -> empty."""
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=ROW_FIELDS)
    writer.writeheader()
    for row in rows or []:
        data = row.to_dict() if hasattr(row, "to_dict") else dict(row)
        writer.writerow({k: ("" if data.get(k) is None else data.get(k))
                         for k in ROW_FIELDS})
    return buf.getvalue()


# ------------------------------------------------------------- row builders
def _short(text, limit=180):
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[:limit - 1] + "…"


def row_from_unified(decision, instrument="NIFTY", time_ist=None, source="DEMO",
                     intent=None, strike=None, expiry=None, entry=None,
                     stop_loss=None, target1=None, target2=None):
    """unified_strategy.Decision (+ optional oi_levels.PaperIntent for
    strike/prices) -> SignalRow. Consumes the router decision as-is."""
    strategy, evidence = board_strategy_for(
        getattr(decision, "setup", None), getattr(decision, "regime", None),
        getattr(decision, "expression", None))
    plan = getattr(decision, "risk_plan", None) or {}
    if intent is not None:
        strike = strike if strike is not None else getattr(intent, "strike", None)
        entry = entry if entry is not None else getattr(intent, "entry_price", None)
        stop_loss = stop_loss if stop_loss is not None else getattr(intent, "stop_premium", None)
        target1 = target1 if target1 is not None else getattr(intent, "target_premium", None)
    if getattr(decision, "action", None) == "TRADE" and getattr(decision, "direction", 0):
        signal = "BUY CE" if decision.direction > 0 else "BUY PE"
        status = "ACTIVE"
        reason = _short("; ".join(getattr(decision, "reasons", []) or []))
    else:
        signal = "NO-TRADE"
        vetoes = getattr(decision, "vetoes", []) or []
        status = "REJECTED" if vetoes else "WATCH"
        reason = _short("; ".join(vetoes or getattr(decision, "reasons", []) or [])
                        or "no eligible setup -- default is no trade")
        if not getattr(decision, "setup", None):
            strategy, evidence = NO_TRADE_STRATEGY
    return SignalRow(
        time_ist=time_ist, instrument=instrument, segment="INDEX OPTION",
        signal=signal, strategy=strategy, regime=getattr(decision, "regime", "") or "",
        strike=strike, expiry=expiry, entry=entry, stop_loss=stop_loss,
        target1=target1, target2=target2,
        lots_or_qty=plan.get("lots"), risk_rs=plan.get("risk_amount"),
        score=getattr(decision, "score", None), evidence_level=evidence,
        status=status, reason=reason, source=source)


def row_from_oi_intent(intent, time_ist=None, source="DEMO", expiry=None,
                       regime="", lots_or_qty=None, risk_rs=None, score=None):
    """oi_levels.PaperIntent -> SignalRow (ok -> ACTIVE, vetoed -> REJECTED)."""
    strategy, evidence = OI_STRATEGY
    opt = getattr(intent, "option_type", None)
    signal = f"BUY {opt}" if opt in ("CE", "PE") else "NO-TRADE"
    ok = bool(getattr(intent, "ok", False))
    vetoes = getattr(intent, "vetoes", []) or []
    reason = _short("; ".join(vetoes if not ok else
                              (getattr(intent, "reasons", []) or [])))
    entry = getattr(intent, "entry_price", None)
    stop = getattr(intent, "stop_premium", None)
    target2 = None
    if entry is not None and stop is not None and entry > stop:
        target2 = round(entry + 2.0 * (entry - stop), 2)   # 2R reference
    return SignalRow(
        time_ist=time_ist, instrument=getattr(intent, "index", "NIFTY"),
        segment="INDEX OPTION", signal=signal, strategy=strategy,
        regime=regime or (getattr(intent, "direction", "") or ""),
        strike=getattr(intent, "strike", None), expiry=expiry,
        entry=entry, stop_loss=stop,
        target1=getattr(intent, "target_premium", None), target2=target2,
        lots_or_qty=lots_or_qty, risk_rs=risk_rs, score=score,
        evidence_level=evidence, status="ACTIVE" if ok else "REJECTED",
        reason=reason, source=source)


def row_from_scanner_pick(pick, time_ist=None, source="DEMO", confirmed=False,
                          stop_loss=None, target1=None, target2=None,
                          lots_or_qty=None, risk_rs=None):
    """sector_scanner.ScannerPick -> SignalRow.

    Scanner picks are a 09:15 WATCHLIST (gap-chasing is excluded): status
    stays WATCH until the caller confirms opening-range + VWAP holding
    after 09:30 (confirmed=True), only then ACTIVE/alertable."""
    strategy, evidence = SCANNER_STRATEGY
    direction = str(getattr(pick, "direction", "") or "").upper()
    signal = "BUY" if direction == "LONG" else "SELL" if direction == "SHORT" else "NO-TRADE"
    sector = getattr(pick, "sector", "") or ""
    regime = f"Sector {'UP' if direction == 'LONG' else 'DOWN' if direction == 'SHORT' else '?'}"
    if sector:
        regime = f"{regime} ({sector})"
    return SignalRow(
        time_ist=time_ist or getattr(pick, "snapshot_time", None),
        instrument=getattr(pick, "symbol", ""), segment="STOCK",
        signal=signal, strategy=strategy, regime=regime,
        entry=getattr(pick, "last", None), stop_loss=stop_loss,
        target1=target1, target2=target2, lots_or_qty=lots_or_qty,
        risk_rs=risk_rs, score=getattr(pick, "score", None),
        evidence_level=evidence,
        status="ACTIVE" if (confirmed and signal != "NO-TRADE") else "WATCH",
        reason=_short(getattr(pick, "reason", "")), source=source)


def watch_row(instrument, reason, time_ist=None, source="DEMO", regime=""):
    """Explicit WATCH/NO-TRADE placeholder when an engine has not run yet --
    shown instead of fabricating a live row."""
    strategy, evidence = NO_TRADE_STRATEGY
    return SignalRow(time_ist=time_ist, instrument=instrument,
                     segment=("INDEX OPTION" if str(instrument).upper()
                              in INDEX_INSTRUMENTS else "STOCK"),
                     signal="NO-TRADE", strategy=strategy, regime=regime,
                     evidence_level=evidence, status="WATCH",
                     reason=_short(reason), source=source)


# ------------------------------------------------------------- demo / table
def _demo_chain(spot=26120.0):
    def row(strike, typ, oi, oi_chg, bid, ask, delta):
        mid = (bid + ask) / 2
        return {"strike": strike, "type": typ, "symbol": f"NIFTY{int(strike)}{typ}",
                "lot": 65, "ltp": mid, "oi": oi, "oi_chg": oi_chg,
                "volume": 100000, "bid": bid, "ask": ask,
                "spread_pct": (ask - bid) / mid * 100, "iv_pct": 12.5,
                "delta": delta}
    return [row(25900, "PE", 1000000, 120000, 42.0, 42.6, -0.22),
            row(26000, "PE", 1800000, 300000, 68.0, 68.8, -0.34),
            row(26100, "PE", 700000, 80000, 105.0, 106.2, -0.46),
            row(26200, "PE", 500000, 20000, 152.0, 153.5, -0.58),
            row(26100, "CE", 600000, 40000, 138.0, 139.4, 0.55),
            row(26200, "CE", 800000, 60000, 118.0, 119.5, 0.44),
            row(26300, "CE", 1500000, 100000, 82.0, 82.9, 0.33),
            row(26400, "CE", 900000, 50000, 54.0, 54.7, 0.23)]


def demo_scenarios():
    """Synthetic trend / range / volatile / conflict days run through the
    REAL engines (router, OI intent, sector scanner), labelled DEMO.
    Returns [(title, SignalBoard, [AlertEvent]), ...]."""
    from oi_levels import build_paper_intent, make_snapshot
    from sector_scanner import StockRow, rank_sectors, select_movers
    from unified_strategy import Signal, UnifiedInputs, decide

    day = datetime.now(IST).strftime("%Y-%m-%d")
    scenarios = []

    # Trend day: NIFTY momentum CE (with OI intent prices) + BANKNIFTY PE +
    # confirmed scanner stock + one unconfirmed watchlist stock.
    board = SignalBoard()
    trend_inp = UnifiedInputs(
        index="NIFTY", first15_range_pct=0.55, expected_day_range_pct=0.9,
        vwap_slope_pct=0.12, breadth_pct_long=72, sector_agreement=0.6,
        india_vix=13, iv_percentile=40, dte=3, spread_pct=0.4, oi_bias=0.5,
        breakeven_move_pct=0.25, capital=500000, max_loss_per_lot=2500,
        momentum=Signal(1, 0.85))
    chain, spot = _demo_chain(), 26120.0
    snap = make_snapshot(chain, spot, index="NIFTY", source="DEMO")
    intent = build_paper_intent(chain, spot, "BULLISH", snapshot=snap,
                                expected_move_pct=1.2, qty=65)
    alerts = board.submit(row_from_unified(
        decide(trend_inp), "NIFTY", f"{day} 09:45", source="DEMO",
        intent=intent, expiry="DEMO weekly"))
    down_inp = UnifiedInputs(
        index="BANKNIFTY", first15_range_pct=0.55, expected_day_range_pct=0.9,
        vwap_slope_pct=-0.12, breadth_pct_long=28, sector_agreement=-0.6,
        india_vix=13, iv_percentile=40, dte=3, spread_pct=0.4, oi_bias=-0.5,
        breakeven_move_pct=0.25, capital=500000, max_loss_per_lot=2500,
        momentum=Signal(-1, 0.85))
    alerts += board.submit(row_from_unified(
        decide(down_inp), "BANKNIFTY", f"{day} 09:47", source="DEMO",
        strike=59500, expiry="DEMO weekly", entry=210.0, stop_loss=147.0,
        target1=304.5, target2=336.0))
    ranking = rank_sectors([
        {"name": "NIFTY IT", "pct_change": 1.10, "advances": 9, "declines": 1},
        {"name": "NIFTY BANK", "pct_change": 0.65, "advances": 8, "declines": 4},
        {"name": "NIFTY REALTY", "pct_change": -0.90, "advances": 1, "declines": 9}])
    picks = select_movers(ranking, [
        StockRow("DEMOIT1", sector="IT", last=4231.5, pct_change=3.21,
                 volume=2210000, rvol=2.1),
        StockRow("DEMOREAL1", sector="REALTY", last=826.2, pct_change=-2.80,
                 volume=1400000, rvol=1.9)], snapshot_time="09:15")
    for pick in picks:
        confirmed = pick.symbol == "DEMOIT1"   # OR+VWAP held after 09:30
        alerts += board.submit(row_from_scanner_pick(
            pick, f"{day} 09:50", source="DEMO", confirmed=confirmed,
            stop_loss=round(pick.last * 0.985, 2) if confirmed else None,
            target1=round(pick.last * 1.0225, 2) if confirmed else None))
    scenarios.append(("Trend day (DEMO): momentum CE + PE, confirmed stock, watchlist stock",
                      board, alerts))

    # Range day: Fib 0.50 mean-reversion via calendar/debit spread.
    board = SignalBoard()
    range_inp = UnifiedInputs(
        index="NIFTY", first15_range_pct=0.15, expected_day_range_pct=0.8,
        vwap_slope_pct=0.01, breadth_pct_long=50, india_vix=12,
        iv_percentile=35, dte=4, spread_pct=0.4, breakeven_move_pct=0.15,
        capital=500000, max_loss_per_lot=2000, fib=Signal(1, 0.8))
    alerts = board.submit(row_from_unified(
        decide(range_inp), "NIFTY", f"{day} 10:15", source="DEMO",
        strike=26100, expiry="DEMO weekly", entry=95.0, stop_loss=66.5,
        target1=137.75, target2=152.0))
    scenarios.append(("Range day (DEMO): VWAP/Fib 0.50 mean-reversion, defined-risk expression",
                      board, alerts))

    # Volatile day: debit spread only (or stand aside) + conflict NO-TRADE.
    board = SignalBoard()
    vol_inp = UnifiedInputs(
        index="NIFTY", gap_pct=0.9, event_day=True, india_vix=26,
        iv_percentile=90, first15_range_pct=0.8, expected_day_range_pct=1.4,
        breadth_pct_long=70, sector_agreement=0.5, spread_pct=0.4, dte=2,
        breakeven_move_pct=0.4, capital=500000, max_loss_per_lot=3000,
        oi_bias=0.4, momentum=Signal(1, 0.9))
    alerts = board.submit(row_from_unified(
        decide(vol_inp), "NIFTY", f"{day} 09:40", source="DEMO",
        strike=26200, expiry="DEMO weekly", entry=60.0, stop_loss=42.0,
        target1=87.0, target2=96.0))
    conflict_inp = UnifiedInputs(
        index="SENSEX", first15_range_pct=0.55, expected_day_range_pct=0.9,
        vwap_slope_pct=0.12, breadth_pct_long=35, sector_agreement=-0.5,
        momentum=Signal(1, 0.9))
    alerts += board.submit(row_from_unified(
        decide(conflict_inp), "SENSEX", f"{day} 09:42", source="DEMO"))
    scenarios.append(("Volatile / conflict day (DEMO): debit-spread-only or NO-TRADE",
                      board, alerts))
    return scenarios


def build_demo_board():
    """All demo scenarios merged into one board (panel DEMO display)."""
    board, alerts = SignalBoard(), []
    for _title, scenario_board, _alerts in demo_scenarios():
        alerts += board.submit_many(scenario_board.sorted_rows())
    return board, alerts


def format_table(rows):
    """Aligned plain-text table for the CLI (subset of columns)."""
    def num(v, fmt="{:,.2f}"):
        return "-" if v is None else fmt.format(v)
    header = (f"{'Time IST':<16} {'Instrument':<11} {'Signal':<8} {'Status':<8} "
              f"{'Strike':>8} {'Entry':>9} {'SL':>9} {'T1':>9} {'T2':>9} "
              f"{'RR':>5} {'Score':>6} {'Evidence':<26} {'Src':<4} Strategy")
    lines = [header, "-" * len(header)]
    for r in rows or []:
        lines.append(
            f"{r.time_ist:<16} {r.instrument:<11} {r.signal:<8} {r.status:<8} "
            f"{num(r.strike, '{:,.0f}'):>8} {num(r.entry):>9} "
            f"{num(r.stop_loss):>9} {num(r.target1):>9} {num(r.target2):>9} "
            f"{num(r.rr_ratio):>5} {num(r.score, '{:.1f}'):>6} "
            f"{r.evidence_level:<26} {r.source:<4} {r.strategy} [{r.regime}]")
    return "\n".join(lines)
