"""Option-chain OI levels, 1st-OTM selection and paper intents (v5).

Pure logic + a small snapshot store. No network, no broker, paper only.

Chain rows use this codebase's verified column names (option_chain.build_chain
+ add_option_metrics): ``strike, type ('CE'/'PE'), symbol, token, lot, ltp,
oi, volume, bid, ask, spread_pct, price_chg_pct, oi_chg, oi_chg_pct, iv_pct,
delta, gamma, theta_per_day, vega_per_iv_point, moneyness``. Rows may be a
list of dicts, a pandas DataFrame, or dict-like/Series rows; pandas is not
required. Quote normalisation and friction reuse execution.py
(``quote_snapshot`` / ``round_trip_friction``) so spread is measured the same
way everywhere and fills are at the ask, never at LTP.

Definitions (descriptive, not guarantees -- OI walls are where positions sit,
not floors/ceilings the market must respect):
  support    = strike < spot with the largest PE open interest
  resistance = strike > spot with the largest CE open interest
  PCR        = total PE OI / total CE OI over the rows supplied
               (pass the full expiry chain for a full-expiry PCR)
  max pain   = strike minimising total intrinsic payout at expiry

Safety defaults mirror unified_strategy.py: spread gate 1.5%, square-off
15:10 IST, and a snapshot older than 7 minutes blocks a new paper intent.
"""
import json
import math
import os
from dataclasses import dataclass, field, asdict
from datetime import datetime, timedelta, timezone

import execution

try:
    from zoneinfo import ZoneInfo
    IST = ZoneInfo("Asia/Kolkata")
except Exception:  # pragma: no cover
    IST = timezone(timedelta(hours=5, minutes=30))

MAX_SPREAD_PCT = 1.5
MAX_SNAPSHOT_AGE_MIN = 7.0
SQUARE_OFF_IST = "15:10"
DEFAULT_PREMIUM_STOP_PCT = 30.0
DEFAULT_TIME_STOP_MIN = 60


# --------------------------------------------------------------------------- row coercion
def _num(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def _rows(chain_rows):
    """Normalise DataFrame / list[dict] / list[Series] to a list of plain dicts."""
    if chain_rows is None:
        return []
    if hasattr(chain_rows, "to_dict") and hasattr(chain_rows, "columns"):
        try:
            return list(chain_rows.to_dict("records"))
        except Exception:
            pass
    out = []
    for row in chain_rows:
        if isinstance(row, dict):
            out.append(row)
            continue
        if hasattr(row, "to_dict"):
            try:
                out.append(dict(row.to_dict()))
                continue
            except Exception:
                pass
        if hasattr(row, "get"):
            out.append({k: row.get(k) for k in
                        ("strike", "type", "symbol", "lot", "ltp", "oi", "volume",
                         "bid", "ask", "spread_pct", "oi_chg", "oi_chg_pct",
                         "iv_pct", "iv", "delta")})
    return out


def _opt_type(row):
    text = str(row.get("type") or row.get("option_type") or "").strip().upper()
    return text if text in ("CE", "PE") else None


def _direction(value):
    """Normalise to 'BULLISH' / 'BEARISH' / None (CE/long/+1 bullish, PE/short/-1 bearish)."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return "BULLISH" if value > 0 else "BEARISH" if value < 0 else None
    text = str(value or "").strip().upper()
    if text in ("BULLISH", "BULL", "LONG", "UP", "CE", "BUY CE", "CALL"):
        return "BULLISH"
    if text in ("BEARISH", "BEAR", "SHORT", "DOWN", "PE", "BUY PE", "PUT"):
        return "BEARISH"
    return None


def _clamp(x, lo, hi):
    return max(lo, min(hi, x))


# --------------------------------------------------------------------------- levels
@dataclass
class OIWall:
    strike: float
    option_type: str            # CE (resistance side) / PE (support side)
    oi: float = None
    oi_change: float = None
    distance_pct: float = None  # (strike-spot)/spot*100, signed


@dataclass
class OILevels:
    spot: float
    support: float = None
    resistance: float = None
    support_wall: OIWall = None
    resistance_wall: OIWall = None
    secondary_supports: tuple = ()      # next PE walls below spot, largest OI first
    secondary_resistances: tuple = ()   # next CE walls above spot, largest OI first
    oi_change_support: OIWall = None    # largest fresh PE OI build below spot
    oi_change_resistance: OIWall = None  # largest fresh CE OI build above spot
    pcr: float = None
    total_ce_oi: float = None
    total_pe_oi: float = None
    ce_oi_change: float = None
    pe_oi_change: float = None
    oi_change_bias: float = None  # -1..1; + = PE build dominating (support-building)
    max_pain: float = None

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, data):
        data = dict(data or {})
        for key in ("support_wall", "resistance_wall",
                    "oi_change_support", "oi_change_resistance"):
            if isinstance(data.get(key), dict):
                data[key] = OIWall(**data[key])
        for key in ("secondary_supports", "secondary_resistances"):
            data[key] = tuple(OIWall(**w) if isinstance(w, dict) else w
                              for w in data.get(key) or ())
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})


def _wall(row, spot):
    strike = _num(row.get("strike"))
    return OIWall(strike=strike, option_type=_opt_type(row),
                  oi=_num(row.get("oi")), oi_change=_num(row.get("oi_chg")),
                  distance_pct=((strike - spot) / spot * 100.0
                                if strike is not None and spot else None))


def _max_pain(rows):
    strikes = sorted({_num(r.get("strike")) for r in rows} - {None})
    if not strikes:
        return None
    ce, pe = {}, {}
    for row in rows:
        strike, oi, typ = _num(row.get("strike")), _num(row.get("oi")), _opt_type(row)
        if strike is None or oi is None or typ is None:
            continue
        book = ce if typ == "CE" else pe
        book[strike] = book.get(strike, 0.0) + oi
    best, best_pain = None, None
    for k in strikes:
        pain = (sum(max(k - s, 0.0) * oi for s, oi in ce.items())
                + sum(max(s - k, 0.0) * oi for s, oi in pe.items()))
        if best_pain is None or pain < best_pain:
            best, best_pain = k, pain
    return best


def compute_oi_levels(chain_rows, spot, include_max_pain=True):
    """Chain rows + spot -> OILevels. Support/resistance are strict
    (PE strike < spot, CE strike > spot; an at-the-money strike equal to
    spot is neither). Secondary walls are the next-largest OI strikes on
    each side. OI-change walls need a positive oi_chg build, else None.
    ``oi_change_bias`` = (dPE - dCE) / (|dPE| + |dCE|) over all rows, so
    fresh put-writing reads positive and fresh call-writing negative --
    a positioning description, not a directional promise."""
    spot = _num(spot)
    if spot is None or spot <= 0:
        raise ValueError("spot must be a positive number")
    rows = [r for r in _rows(chain_rows)
            if _num(r.get("strike")) is not None and _opt_type(r) is not None]
    pe_below = sorted((r for r in rows if _opt_type(r) == "PE"
                       and _num(r.get("strike")) < spot and _num(r.get("oi")) is not None),
                      key=lambda r: -_num(r.get("oi")))
    ce_above = sorted((r for r in rows if _opt_type(r) == "CE"
                       and _num(r.get("strike")) > spot and _num(r.get("oi")) is not None),
                      key=lambda r: -_num(r.get("oi")))

    def fresh_build(candidates):
        builds = [r for r in candidates if (_num(r.get("oi_chg")) or 0) > 0]
        if not builds:
            return None
        return _wall(max(builds, key=lambda r: _num(r.get("oi_chg"))), spot)

    total_ce = sum(_num(r.get("oi")) or 0.0 for r in rows if _opt_type(r) == "CE")
    total_pe = sum(_num(r.get("oi")) or 0.0 for r in rows if _opt_type(r) == "PE")
    has_ce = any(_opt_type(r) == "CE" and _num(r.get("oi")) is not None for r in rows)
    has_pe = any(_opt_type(r) == "PE" and _num(r.get("oi")) is not None for r in rows)
    ce_chg_vals = [_num(r.get("oi_chg")) for r in rows if _opt_type(r) == "CE"]
    pe_chg_vals = [_num(r.get("oi_chg")) for r in rows if _opt_type(r) == "PE"]
    ce_chg = sum(v for v in ce_chg_vals if v is not None) \
        if any(v is not None for v in ce_chg_vals) else None
    pe_chg = sum(v for v in pe_chg_vals if v is not None) \
        if any(v is not None for v in pe_chg_vals) else None
    bias = None
    if ce_chg is not None and pe_chg is not None and (abs(ce_chg) + abs(pe_chg)) > 0:
        bias = _clamp((pe_chg - ce_chg) / (abs(pe_chg) + abs(ce_chg)), -1.0, 1.0)

    support_wall = _wall(pe_below[0], spot) if pe_below else None
    resistance_wall = _wall(ce_above[0], spot) if ce_above else None
    return OILevels(
        spot=spot,
        support=support_wall.strike if support_wall else None,
        resistance=resistance_wall.strike if resistance_wall else None,
        support_wall=support_wall, resistance_wall=resistance_wall,
        secondary_supports=tuple(_wall(r, spot) for r in pe_below[1:4]),
        secondary_resistances=tuple(_wall(r, spot) for r in ce_above[1:4]),
        oi_change_support=fresh_build(pe_below),
        oi_change_resistance=fresh_build(ce_above),
        pcr=(total_pe / total_ce) if has_ce and has_pe and total_ce > 0 else None,
        total_ce_oi=total_ce if has_ce else None,
        total_pe_oi=total_pe if has_pe else None,
        ce_oi_change=ce_chg, pe_oi_change=pe_chg, oi_change_bias=bias,
        max_pain=_max_pain(rows) if include_max_pain else None)


# --------------------------------------------------------------------------- snapshots
@dataclass
class OISnapshot:
    timestamp: datetime
    spot: float
    levels: OILevels
    index: str = "NIFTY"
    source: str = ""

    def age_minutes(self, now=None):
        now = now or datetime.now(IST)
        if now.tzinfo is None:
            now = now.replace(tzinfo=IST)
        ts = self.timestamp
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=IST)
        return (now - ts).total_seconds() / 60.0

    def is_stale(self, now=None, max_age_min=MAX_SNAPSHOT_AGE_MIN):
        return self.age_minutes(now) > max_age_min

    def to_dict(self):
        return {"timestamp": self.timestamp.isoformat(), "spot": self.spot,
                "index": self.index, "source": self.source,
                "levels": self.levels.to_dict()}

    @classmethod
    def from_dict(cls, data):
        ts = data.get("timestamp")
        if isinstance(ts, str):
            ts = datetime.fromisoformat(ts)
        return cls(timestamp=ts, spot=data.get("spot"),
                   levels=OILevels.from_dict(data.get("levels") or {}),
                   index=data.get("index", "NIFTY"), source=data.get("source", ""))


def make_snapshot(chain_rows, spot, timestamp=None, index="NIFTY", source=""):
    """compute_oi_levels + timestamp -> OISnapshot (timestamp defaults to now IST)."""
    levels = compute_oi_levels(chain_rows, spot)
    return OISnapshot(timestamp=timestamp or datetime.now(IST), spot=levels.spot,
                      levels=levels, index=index, source=source)


@dataclass
class WallShift:
    support_from: float = None
    support_to: float = None
    support_shift: float = None        # points, + = support moved up
    resistance_from: float = None
    resistance_to: float = None
    resistance_shift: float = None     # points, + = resistance moved up
    pcr_from: float = None
    pcr_to: float = None
    pcr_change: float = None
    bias_from: float = None
    bias_to: float = None
    notes: list = field(default_factory=list)

    def to_dict(self):
        return asdict(self)


def _levels_of(snapshot_or_levels):
    if isinstance(snapshot_or_levels, OISnapshot):
        return snapshot_or_levels.levels
    if isinstance(snapshot_or_levels, dict):
        return OILevels.from_dict(snapshot_or_levels.get("levels", snapshot_or_levels))
    return snapshot_or_levels


def wall_shift(prev, current):
    """Compare two OISnapshots (or OILevels) -> WallShift.

    Support moving up = put writers defending higher strikes (constructive);
    resistance moving down = call writers capping lower (caution for longs);
    the reverse reads the other way. Notes say so in plain English.
    """
    a, b = _levels_of(prev), _levels_of(current)
    if a is None or b is None:
        raise ValueError("wall_shift needs two snapshots/levels")
    def shift(x, y):
        return (y - x) if x is not None and y is not None else None
    out = WallShift(
        support_from=a.support, support_to=b.support,
        support_shift=shift(a.support, b.support),
        resistance_from=a.resistance, resistance_to=b.resistance,
        resistance_shift=shift(a.resistance, b.resistance),
        pcr_from=a.pcr, pcr_to=b.pcr, pcr_change=shift(a.pcr, b.pcr),
        bias_from=a.oi_change_bias, bias_to=b.oi_change_bias)
    if out.support_shift:
        out.notes.append(
            f"support wall moved {'up' if out.support_shift > 0 else 'down'} "
            f"{a.support:g} -> {b.support:g} "
            f"({'put writers defending higher' if out.support_shift > 0 else 'support stepping down'})")
    if out.resistance_shift:
        out.notes.append(
            f"resistance wall moved {'up' if out.resistance_shift > 0 else 'down'} "
            f"{a.resistance:g} -> {b.resistance:g} "
            f"({'call writers retreating higher' if out.resistance_shift > 0 else 'call writers capping lower'})")
    if out.pcr_change is not None and abs(out.pcr_change) >= 0.05:
        out.notes.append(f"PCR {a.pcr:.2f} -> {b.pcr:.2f}")
    if not out.notes:
        out.notes.append("OI walls unchanged since the previous snapshot")
    return out


class OIHistory:
    """Last-N OI snapshots in memory, with JSON save/load. Oldest dropped first."""

    def __init__(self, maxlen=50):
        self.maxlen = max(1, int(maxlen))
        self._snapshots = []

    def add(self, snapshot):
        self._snapshots.append(snapshot)
        self._snapshots = self._snapshots[-self.maxlen:]
        return snapshot

    def latest(self):
        return self._snapshots[-1] if self._snapshots else None

    def previous(self):
        return self._snapshots[-2] if len(self._snapshots) >= 2 else None

    def snapshots(self):
        return list(self._snapshots)

    def __len__(self):
        return len(self._snapshots)

    def save_json(self, path):
        folder = os.path.dirname(os.path.abspath(path))
        os.makedirs(folder, exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump([s.to_dict() for s in self._snapshots], fh, indent=1)
        return path

    @classmethod
    def load_json(cls, path, maxlen=50):
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        history = cls(maxlen=maxlen)
        for item in data or []:
            history.add(OISnapshot.from_dict(item))
        return history


# --------------------------------------------------------------------------- momentum
@dataclass
class MomentumRead:
    direction: str              # BULLISH / BEARISH / NEUTRAL
    score: int = 0              # net votes, -3..3
    reasons: list = field(default_factory=list)


def momentum_direction(spot, vwap=None, open_price=None, oi_change_bias=None):
    """Price-vs-VWAP + price-vs-open + OI-change bias -> MomentumRead.

    Each input casts one vote. A direction needs at least 2 agreeing votes
    and NO opposing vote: price above VWAP/open but fresh call-writing
    dominating is a conflict, and conflicts read NEUTRAL (stand aside),
    matching the Unified router's default. Missing inputs abstain.
    """
    spot = _num(spot)
    votes, reasons = [], []
    if spot is not None and _num(vwap):
        up = spot > _num(vwap)
        votes.append(1 if up else -1 if spot < _num(vwap) else 0)
        reasons.append(f"spot {spot:g} {'above' if up else 'below'} VWAP {_num(vwap):g}")
    if spot is not None and _num(open_price):
        up = spot > _num(open_price)
        votes.append(1 if up else -1 if spot < _num(open_price) else 0)
        reasons.append(f"spot {spot:g} {'above' if up else 'below'} day open {_num(open_price):g}")
    bias = _num(oi_change_bias)
    if bias is not None and abs(bias) >= 0.15:
        votes.append(1 if bias > 0 else -1)
        reasons.append(f"OI-change bias {bias:+.2f} "
                       f"({'put build dominating' if bias > 0 else 'call build dominating'})")
    votes = [v for v in votes if v]
    score = sum(votes)
    if score >= 2 and all(v > 0 for v in votes):
        direction = "BULLISH"
    elif score <= -2 and all(v < 0 for v in votes):
        direction = "BEARISH"
    else:
        direction = "NEUTRAL"
        if votes:
            reasons.append("evidence is thin or conflicting -- no momentum direction")
    return MomentumRead(direction=direction, score=score, reasons=reasons)


# --------------------------------------------------------------------------- 1st OTM + intent
@dataclass
class OTMSelection:
    ok: bool
    direction: str = None       # BULLISH / BEARISH
    option_type: str = None     # CE / PE
    strike: float = None
    symbol: str = None
    bid: float = None
    ask: float = None
    ltp: float = None
    spread_pct: float = None
    iv: float = None            # percent, as in the chain's iv_pct column
    delta: float = None
    entry_price: float = None   # the ask (paper BUY fill), never LTP
    breakeven_move_pct: float = None
    friction_pct: float = None  # round-trip friction, % of spot
    expected_move_pct: float = None
    vetoes: list = field(default_factory=list)
    reasons: list = field(default_factory=list)
    row: dict = None


def select_first_otm(chain_rows, spot, direction, max_spread_pct=MAX_SPREAD_PCT,
                     expected_move_pct=None, breakeven_move_pct=None,
                     friction_pct=None, qty=1):
    """1st OTM contract in the momentum direction -> OTMSelection.

    Bullish: smallest CE strike above spot. Bearish: largest PE strike below
    spot. Vetoes (ok=False, reasons in ``vetoes``): no such strike, no ask
    to buy at, spread unknown or > max_spread_pct (default 1.5%), or --
    when ``expected_move_pct`` is supplied -- expected move smaller than
    breakeven + 2x friction (the Unified router's economics veto).

    Breakeven defaults to the expiry breakeven move from spot
    (CE: (strike+ask-spot)/spot; PE: (spot-(strike-ask))/spot, in %) --
    conservative for intraday, where delta does part of the work earlier.
    Friction defaults to execution.round_trip_friction(row, row) as % of spot.
    """
    spot = _num(spot)
    side = _direction(direction)
    if spot is None or spot <= 0:
        return OTMSelection(ok=False, vetoes=["spot missing/invalid -- cannot pick a strike"])
    if side is None:
        return OTMSelection(ok=False, vetoes=[f"direction {direction!r} is not bullish/bearish"])
    opt = "CE" if side == "BULLISH" else "PE"
    candidates = [r for r in _rows(chain_rows) if _opt_type(r) == opt
                  and _num(r.get("strike")) is not None
                  and ((_num(r.get("strike")) > spot) if opt == "CE"
                       else (_num(r.get("strike")) < spot))]
    if not candidates:
        return OTMSelection(ok=False, direction=side, option_type=opt,
                            vetoes=[f"no OTM {opt} strike {'above' if opt == 'CE' else 'below'} "
                                    f"spot {spot:g} in the chain supplied"])
    row = (min if opt == "CE" else max)(candidates, key=lambda r: _num(r.get("strike")))
    snap = execution.quote_snapshot(row)
    strike = _num(row.get("strike"))
    sel = OTMSelection(
        ok=True, direction=side, option_type=opt, strike=strike,
        symbol=row.get("symbol"), bid=snap["bid"], ask=snap["ask"], ltp=snap["ltp"],
        spread_pct=snap["spread_pct"], iv=snap["iv"], delta=snap["delta"],
        entry_price=snap["ask"] if snap["ask"] and snap["ask"] > 0 else None,
        expected_move_pct=_num(expected_move_pct), row=dict(row))
    sel.reasons.append(f"1st OTM {opt} for a {side.lower()} read: strike {strike:g} "
                       f"vs spot {spot:g}")
    if sel.entry_price is None:
        sel.vetoes.append("no valid ask -- a paper BUY cannot be priced honestly")
    if sel.spread_pct is None:
        sel.vetoes.append("spread unknown (no two-sided quote) -- liquidity unverified")
    elif sel.spread_pct > max_spread_pct:
        sel.vetoes.append(f"spread {sel.spread_pct:.2f}% exceeds {max_spread_pct:.1f}% "
                          f"liquidity gate")
    else:
        sel.reasons.append(f"spread {sel.spread_pct:.2f}% inside {max_spread_pct:.1f}% gate")

    if breakeven_move_pct is not None:
        sel.breakeven_move_pct = _num(breakeven_move_pct)
    elif sel.entry_price is not None:
        if opt == "CE":
            sel.breakeven_move_pct = (strike + sel.entry_price - spot) / spot * 100.0
        else:
            sel.breakeven_move_pct = (spot - (strike - sel.entry_price)) / spot * 100.0
    if friction_pct is not None:
        sel.friction_pct = _num(friction_pct)
    elif sel.entry_price is not None:
        try:
            friction = execution.round_trip_friction(row, row, qty=qty)
            sel.friction_pct = friction["total_per_unit"] / spot * 100.0
        except Exception:
            sel.friction_pct = None
    if sel.expected_move_pct is not None and sel.breakeven_move_pct is not None:
        need = sel.breakeven_move_pct + 2.0 * (sel.friction_pct or 0.0)
        if sel.expected_move_pct < need:
            sel.vetoes.append(
                f"expected move {sel.expected_move_pct:.2f}% < breakeven "
                f"{sel.breakeven_move_pct:.2f}% + 2x friction "
                f"{2.0 * (sel.friction_pct or 0.0):.2f}% (need {need:.2f}%)")
        else:
            sel.reasons.append(f"expected move {sel.expected_move_pct:.2f}% covers "
                               f"breakeven + 2x friction ({need:.2f}%)")
    sel.ok = not sel.vetoes
    return sel


@dataclass
class PaperIntent:
    """A paper-trading intent (NOT an order). status: PAPER_INTENT / VETOED."""
    status: str
    ok: bool
    index: str = "NIFTY"
    direction: str = None
    option_type: str = None
    strike: float = None
    symbol: str = None
    spot: float = None
    entry_price: float = None        # at the ask
    stop_premium: float = None
    target_premium: float = None
    invalidation_level: float = None  # OI support (long) / resistance (short)
    target_level: float = None        # next OI wall in the trade direction
    risk_per_unit: float = None
    reward_per_unit: float = None
    reward_risk: float = None
    time_stop_min: int = DEFAULT_TIME_STOP_MIN
    square_off: str = SQUARE_OFF_IST
    snapshot_age_min: float = None
    reasons: list = field(default_factory=list)
    vetoes: list = field(default_factory=list)
    selection: OTMSelection = None
    levels: OILevels = None

    def to_dict(self):
        out = asdict(self)
        return out


def build_paper_intent(chain_rows, spot, direction, snapshot=None, now=None,
                       index="NIFTY", expected_move_pct=None,
                       premium_stop_pct=DEFAULT_PREMIUM_STOP_PCT,
                       time_stop_min=DEFAULT_TIME_STOP_MIN,
                       square_off=SQUARE_OFF_IST, qty=1,
                       max_snapshot_age_min=MAX_SNAPSHOT_AGE_MIN,
                       require_fresh_snapshot=False, levels=None):
    """Assemble a paper intent from chain + direction -> PaperIntent.

    Entry at the 1st-OTM ask (select_first_otm, incl. its spread/economics
    vetoes). Stop: premium stop ``premium_stop_pct`` below entry, with the
    OI invalidation level recorded alongside (support for longs, resistance
    for shorts -- spot closing beyond it kills the thesis). Target: the next
    OI wall in the trade direction converted to a premium via delta
    (entry + |delta| x distance), or 1.5R when no usable wall/delta; a wall
    so close that reward < risk vetoes the intent. Time stop and the 15:10
    square-off are always set.

    Staleness: pass ``snapshot`` (an OISnapshot or a datetime); older than
    ``max_snapshot_age_min`` (7) vetoes entry. With no snapshot the age is
    recorded as unchecked unless ``require_fresh_snapshot=True``.
    """
    spot_num = _num(spot)
    side = _direction(direction)
    levels = levels or (snapshot.levels if isinstance(snapshot, OISnapshot) else None)
    if levels is None and spot_num:
        try:
            levels = compute_oi_levels(chain_rows, spot_num)
        except ValueError:
            levels = None
    sel = select_first_otm(chain_rows, spot, direction,
                           expected_move_pct=expected_move_pct, qty=qty)
    intent = PaperIntent(status="VETOED", ok=False, index=index, direction=side,
                         option_type=sel.option_type, strike=sel.strike,
                         symbol=sel.symbol, spot=spot_num,
                         entry_price=sel.entry_price, time_stop_min=time_stop_min,
                         square_off=square_off, reasons=list(sel.reasons),
                         vetoes=list(sel.vetoes), selection=sel, levels=levels)

    # ---- staleness gate
    snap_ts = snapshot.timestamp if isinstance(snapshot, OISnapshot) else snapshot
    if isinstance(snap_ts, datetime):
        probe = OISnapshot(timestamp=snap_ts, spot=spot_num or 0, levels=levels)
        intent.snapshot_age_min = round(probe.age_minutes(now), 2)
        if intent.snapshot_age_min > max_snapshot_age_min:
            intent.vetoes.append(
                f"OI snapshot is {intent.snapshot_age_min:.1f} min old "
                f"(> {max_snapshot_age_min:g} min) -- refresh before any entry")
        else:
            intent.reasons.append(f"OI snapshot {intent.snapshot_age_min:.1f} min old -- fresh")
    elif require_fresh_snapshot:
        intent.vetoes.append("no OI snapshot timestamp supplied -- staleness unverified")
    else:
        intent.reasons.append("no snapshot timestamp supplied -- staleness not checked")

    if sel.entry_price is None or side is None:
        intent.vetoes = intent.vetoes or ["no tradable 1st-OTM contract selected"]
        return intent

    entry = sel.entry_price
    intent.stop_premium = round(entry * (1.0 - premium_stop_pct / 100.0), 2)
    intent.risk_per_unit = round(entry - intent.stop_premium, 2)
    if levels is not None:
        intent.invalidation_level = levels.support if side == "BULLISH" else levels.resistance
        intent.target_level = levels.resistance if side == "BULLISH" else levels.support
    if intent.invalidation_level is not None:
        intent.reasons.append(
            f"thesis invalidation: spot beyond OI "
            f"{'support' if side == 'BULLISH' else 'resistance'} "
            f"{intent.invalidation_level:g}; premium stop {intent.stop_premium:g} "
            f"({premium_stop_pct:g}% below entry {entry:g})")

    # ---- target: next wall via delta, else 1.5R
    wall_premium = None
    if intent.target_level is not None and spot_num:
        distance = (intent.target_level - spot_num) if side == "BULLISH" \
            else (spot_num - intent.target_level)
        if distance > 0 and sel.delta is not None:
            wall_premium = entry + abs(sel.delta) * distance
    if wall_premium is not None and wall_premium > entry:
        intent.target_premium = round(wall_premium, 2)
        intent.reasons.append(
            f"target = next OI wall {intent.target_level:g} "
            f"(premium ~{intent.target_premium:g} via delta {sel.delta:g})")
    else:
        intent.target_premium = round(entry + 1.5 * intent.risk_per_unit, 2)
        intent.reasons.append("target = 1.5R (no usable next wall/delta)")
    intent.reward_per_unit = round(intent.target_premium - entry, 2)
    intent.reward_risk = (round(intent.reward_per_unit / intent.risk_per_unit, 2)
                          if intent.risk_per_unit else None)
    if intent.reward_risk is not None and intent.reward_risk < 1.0:
        intent.vetoes.append(
            f"next OI wall too close: reward {intent.reward_per_unit:g} < risk "
            f"{intent.risk_per_unit:g} ({intent.reward_risk:.2f}R) -- no room to pay costs")
    intent.reasons.append(f"time stop {time_stop_min} min; square-off {square_off} IST; "
                          f"paper only, no broker order")
    intent.ok = not intent.vetoes
    intent.status = "PAPER_INTENT" if intent.ok else "VETOED"
    return intent
