"""Auction / market-profile style context from 1-minute bars (pure, deterministic).

No Streamlit, broker or network imports; pandas is not required (a DataFrame
is accepted by duck-typing).  Bars are dicts (or DataFrame rows) with
``ts``/``timestamp``, ``open``, ``high``, ``low``, ``close``, ``volume``.

Everything here is descriptive context: where volume traded (POC, value
area), the initial balance, VWAP deviation, nearby liquidity levels, and
whether a level was accepted or rejected.  The four ``*_signal`` research
functions are labelled RESEARCH with ``auto_trade=False`` -- they are
hypotheses to backtest / paper-trade, never orders.  Empty or short input
returns status 'unknown'/'insufficient_data', never an exception.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Iterable, Mapping, Optional, Sequence, Tuple

from market_data import to_epoch

RESEARCH_LABEL = "RESEARCH"
VALUE_AREA_PCT = 0.70
INITIAL_BALANCE_MINUTES = 60


def _num(value: Any) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def _clip01(x: float) -> float:
    return round(max(0.0, min(1.0, x)), 4)


@dataclass(frozen=True)
class Bar:
    ts: Optional[float]          # epoch seconds, if known
    open: float
    high: float
    low: float
    close: float
    volume: float = 0.0


def normalise_bars(bars: Any) -> Tuple[Bar, ...]:
    """List-of-dicts / DataFrame / Bar sequence -> clean tuple of Bar, time order."""
    if bars is None:
        return ()
    if hasattr(bars, "to_dict"):                      # pandas DataFrame, duck-typed
        try:
            bars = bars.to_dict("records")
        except Exception:
            return ()
    out = []
    for row in bars or []:
        if isinstance(row, Bar):
            out.append(row)
            continue
        if not isinstance(row, Mapping):
            row = getattr(row, "_asdict", lambda: {})() or {}
        o, h, l, c = (_num(row.get(k)) for k in ("open", "high", "low", "close"))
        if None in (o, h, l, c) or h < l:
            continue
        ts = None
        for key in ("ts", "timestamp", "datetime", "date", "time"):
            if row.get(key) is not None:
                ts = to_epoch(row.get(key))
                break
        vol = _num(row.get("volume", row.get("vol", row.get("qty")))) or 0.0
        out.append(Bar(ts, o, h, l, c, max(0.0, vol)))
    if all(b.ts is not None for b in out):
        out.sort(key=lambda b: b.ts)
    return tuple(out)


# ---------------------------------------------------------------- volume profile
@dataclass(frozen=True)
class VolumeProfile:
    status: str                  # ok / unknown
    poc: Optional[float] = None
    vah: Optional[float] = None
    val: Optional[float] = None
    total_volume: float = 0.0
    bucket_size: Optional[float] = None
    value_area_pct: float = VALUE_AREA_PCT
    buckets: Tuple[Tuple[float, float], ...] = ()   # (bucket centre, volume), low->high
    reasons: Tuple[str, ...] = ()


def volume_profile(bars: Any, bucket_size: Optional[float] = None,
                   value_area_pct: float = VALUE_AREA_PCT) -> VolumeProfile:
    """POC and 70% value area. Each bar's volume is spread evenly over the
    price buckets its high-low range covers (a 1-minute approximation)."""
    rows = normalise_bars(bars)
    total = sum(b.volume for b in rows)
    if not rows or total <= 0:
        return VolumeProfile("unknown", total_volume=total,
                             reasons=("no bars with volume, so no volume profile can be built",))
    lo, hi = min(b.low for b in rows), max(b.high for b in rows)
    size = _num(bucket_size)
    if size is None or size <= 0:
        size = (hi - lo) / 50.0 if hi > lo else max(abs(hi) * 0.0005, 0.05)
    vol_by_idx: dict = {}
    for b in rows:
        first, last = int(math.floor(b.low / size)), int(math.floor(b.high / size))
        share = b.volume / (last - first + 1)
        for idx in range(first, last + 1):
            vol_by_idx[idx] = vol_by_idx.get(idx, 0.0) + share
    idxs = sorted(vol_by_idx)
    poc_idx = max(idxs, key=lambda i: (vol_by_idx[i], -abs(i)))  # ties: lower bucket
    # Expand from the POC, always taking the heavier neighbouring bucket.
    lo_i = hi_i = poc_idx
    covered = vol_by_idx[poc_idx]
    target = total * min(1.0, max(0.0, value_area_pct))
    while covered < target and (lo_i > idxs[0] or hi_i < idxs[-1]):
        below = vol_by_idx.get(lo_i - 1, -1.0) if lo_i > idxs[0] else -1.0
        above = vol_by_idx.get(hi_i + 1, -1.0) if hi_i < idxs[-1] else -1.0
        if above >= below:
            hi_i += 1
            covered += vol_by_idx.get(hi_i, 0.0)
        else:
            lo_i -= 1
            covered += vol_by_idx.get(lo_i, 0.0)
    centre = lambda i: (i + 0.5) * size
    poc, vah, val = centre(poc_idx), (hi_i + 1) * size, lo_i * size
    return VolumeProfile(
        "ok", poc, vah, val, total, size, value_area_pct,
        tuple((centre(i), vol_by_idx[i]) for i in idxs),
        (f"POC {poc:.2f} is the most-traded price; {value_area_pct:.0%} of volume "
         f"traded between VAL {val:.2f} and VAH {vah:.2f}",))


# ---------------------------------------------------------------- initial balance
@dataclass(frozen=True)
class InitialBalance:
    status: str                  # ok / partial / unknown
    high: Optional[float] = None
    low: Optional[float] = None
    range: Optional[float] = None
    mid: Optional[float] = None
    minutes: int = INITIAL_BALANCE_MINUTES
    bars_used: int = 0
    reasons: Tuple[str, ...] = ()


def initial_balance(bars: Any, minutes: int = INITIAL_BALANCE_MINUTES) -> InitialBalance:
    """High/low of the first ``minutes`` minutes (default first hour)."""
    rows = normalise_bars(bars)
    if not rows:
        return InitialBalance("unknown", minutes=minutes,
                              reasons=("no bars, so the initial balance is unknown",))
    if rows[0].ts is not None:
        start = rows[0].ts
        window = [b for b in rows if b.ts is not None and b.ts < start + minutes * 60]
    else:
        window = list(rows[:minutes])
    high, low = max(b.high for b in window), min(b.low for b in window)
    complete = len(window) >= minutes
    return InitialBalance(
        "ok" if complete else "partial", high, low, high - low, (high + low) / 2.0,
        minutes, len(window),
        (f"initial balance ({minutes}m, {len(window)} bars): {low:.2f} to {high:.2f}"
         + ("" if complete else " -- still forming, treat as provisional"),))


# ---------------------------------------------------------------- VWAP
@dataclass(frozen=True)
class VwapResult:
    status: str                  # ok / unknown
    vwap: Optional[float] = None
    last_price: Optional[float] = None
    deviation: Optional[float] = None            # last - vwap, points
    deviation_pct: Optional[float] = None        # % of vwap
    deviation_sigma: Optional[float] = None      # volume-weighted sigma units
    deviation_atr: Optional[float] = None        # ATR units, if atr supplied
    sigma: Optional[float] = None
    total_volume: float = 0.0
    reasons: Tuple[str, ...] = ()


def vwap(bars: Any, atr: Optional[float] = None) -> VwapResult:
    rows = normalise_bars(bars)
    total = sum(b.volume for b in rows)
    if not rows or total <= 0:
        return VwapResult("unknown", total_volume=total,
                          reasons=("no bars with volume, so VWAP is unknown",))
    typical = [(b.high + b.low + b.close) / 3.0 for b in rows]
    mean = sum(t * b.volume for t, b in zip(typical, rows)) / total
    var = sum(b.volume * (t - mean) ** 2 for t, b in zip(typical, rows)) / total
    sigma = math.sqrt(var)
    last, dev = rows[-1].close, rows[-1].close - mean
    atr_v = _num(atr)
    side = "above" if dev > 0 else "below" if dev < 0 else "at"
    return VwapResult(
        "ok", mean, last, dev,
        dev / mean * 100.0 if mean else None,
        dev / sigma if sigma > 0 else None,
        dev / atr_v if atr_v and atr_v > 0 else None,
        sigma, total,
        (f"price {last:.2f} is {abs(dev):.2f} pts {side} VWAP {mean:.2f}"
         + (f" ({dev / sigma:+.2f} sigma)" if sigma > 0 else ""),))


compute_vwap = vwap


# ---------------------------------------------------------------- value migration
@dataclass(frozen=True)
class ValueMigration:
    status: str                  # ok / unknown
    direction: str = "unknown"   # up / down / unchanged / unknown
    poc_shift: Optional[float] = None
    poc_shift_pct: Optional[float] = None
    vah_shift: Optional[float] = None
    val_shift: Optional[float] = None
    overlap_pct: Optional[float] = None   # overlap of the two value areas, % of prior VA
    reasons: Tuple[str, ...] = ()


def _profile_numbers(profile: Any, poc, vah, val):
    if isinstance(profile, VolumeProfile):
        return profile.poc, profile.vah, profile.val
    if isinstance(profile, Mapping):
        return (_num(profile.get("poc", poc)), _num(profile.get("vah", vah)),
                _num(profile.get("val", val)))
    return _num(poc), _num(vah), _num(val)


def value_migration(current: Any = None, prior: Any = None, *,
                    poc=None, vah=None, val=None,
                    prior_poc=None, prior_vah=None, prior_val=None,
                    flat_tolerance_pct: float = 0.05) -> ValueMigration:
    """Where today's value sits versus the prior session's POC / value area."""
    c_poc, c_vah, c_val = _profile_numbers(current, poc, vah, val)
    p_poc, p_vah, p_val = _profile_numbers(prior, prior_poc, prior_vah, prior_val)
    if c_poc is None or p_poc is None:
        return ValueMigration("unknown", reasons=(
            "current or prior POC is missing, so value migration is unknown",))
    shift = c_poc - p_poc
    shift_pct = shift / p_poc * 100.0 if p_poc else None
    direction = ("unchanged" if shift_pct is not None and abs(shift_pct) <= flat_tolerance_pct
                 else "up" if shift > 0 else "down")
    overlap = None
    if None not in (c_vah, c_val, p_vah, p_val) and p_vah > p_val:
        overlap = max(0.0, min(c_vah, p_vah) - max(c_val, p_val)) / (p_vah - p_val) * 100.0
    reasons = [f"POC moved {shift:+.2f} pts ({shift_pct:+.2f}%) versus prior session: "
               f"value migrating {direction}"]
    if overlap is not None:
        reasons.append(f"value areas overlap {overlap:.0f}%"
                       + (" (accepted in the same area)" if overlap >= 70 else
                          " (value has largely relocated)" if overlap <= 30 else ""))
    return ValueMigration("ok", direction, shift, shift_pct,
                          None if c_vah is None or p_vah is None else c_vah - p_vah,
                          None if c_val is None or p_val is None else c_val - p_val,
                          overlap, tuple(reasons))


# ---------------------------------------------------------------- liquidity map
@dataclass(frozen=True)
class LiquidityLevel:
    name: str
    price: float
    kind: str                    # prior / opening_range / vwap / profile / swing


def swing_levels(bars: Any, width: int = 2) -> Tuple[Tuple[float, ...], Tuple[float, ...]]:
    """Fractal swing highs/lows: a bar higher/lower than ``width`` bars each side."""
    rows = normalise_bars(bars)
    highs, lows = [], []
    for i in range(width, len(rows) - width):
        window = rows[i - width:i + width + 1]
        if rows[i].high == max(b.high for b in window) and \
                sum(b.high == rows[i].high for b in window) == 1:
            highs.append(rows[i].high)
        if rows[i].low == min(b.low for b in window) and \
                sum(b.low == rows[i].low for b in window) == 1:
            lows.append(rows[i].low)
    return tuple(highs), tuple(lows)


def liquidity_map(bars: Any = None, *, prev_high=None, prev_low=None, prev_close=None,
                  opening_range_minutes: int = 15, profile: Any = None,
                  vwap_value: Any = None, atr: Optional[float] = None) -> Tuple[LiquidityLevel, ...]:
    """Nearby reference levels where stops/liquidity plausibly sit, low->high.

    Descriptive only: a level on this map is not a prediction that price
    will reach, respect or reverse from it.
    """
    rows = normalise_bars(bars)
    levels = []

    def add(name, price, kind):
        p = _num(price)
        if p is not None and p > 0:
            levels.append(LiquidityLevel(name, p, kind))

    add("prev_low", prev_low, "prior")
    add("prev_close", prev_close, "prior")
    add("prev_high", prev_high, "prior")
    if rows:
        opening = initial_balance(rows, minutes=opening_range_minutes)
        add("opening_range_low", opening.low, "opening_range")
        add("opening_range_high", opening.high, "opening_range")
        prof = profile if isinstance(profile, VolumeProfile) else volume_profile(rows)
        add("val", prof.val, "profile")
        add("poc", prof.poc, "profile")
        add("vah", prof.vah, "profile")
        vw = vwap_value.vwap if isinstance(vwap_value, VwapResult) else \
            _num(vwap_value) if vwap_value is not None else vwap(rows, atr=atr).vwap
        add("vwap", vw, "vwap")
        highs, lows = swing_levels(rows)
        for i, p in enumerate(highs[-3:], 1):
            add(f"swing_high_{i}", p, "swing")
        for i, p in enumerate(lows[-3:], 1):
            add(f"swing_low_{i}", p, "swing")
    else:
        prof_poc, prof_vah, prof_val = _profile_numbers(profile, None, None, None)
        add("val", prof_val, "profile")
        add("poc", prof_poc, "profile")
        add("vah", prof_vah, "profile")
        add("vwap", vwap_value.vwap if isinstance(vwap_value, VwapResult) else vwap_value, "vwap")
    return tuple(sorted(levels, key=lambda lv: (lv.price, lv.name)))


# ---------------------------------------------------------------- acceptance
@dataclass(frozen=True)
class AcceptanceResult:
    status: str                  # ok / unknown
    classification: str = "none"  # breakout_attempt/rejection/sustained_acceptance/failed_breakout/none
    level: Optional[float] = None
    direction: int = 0           # +1 break up, -1 break down, 0 none
    bars_beyond: int = 0
    minutes_beyond: Optional[float] = None
    reentries: int = 0
    volume_ratio: Optional[float] = None   # avg volume beyond vs before the cross
    reasons: Tuple[str, ...] = ()


def classify_acceptance(bars: Any, level: Any, direction: Optional[int] = None,
                        min_bars_beyond: int = 3) -> AcceptanceResult:
    """What happened at ``level``: attempt, rejection, acceptance or failure.

    A 'cross' needs a close beyond the level; a wick through it that closes
    back is a rejection.  Staying beyond for >= ``min_bars_beyond`` closes is
    sustained acceptance; accepting then closing back through is a failed
    breakout; closing back sooner is a rejection.
    """
    rows, lvl = normalise_bars(bars), _num(level)
    if not rows or lvl is None:
        return AcceptanceResult("unknown", level=lvl,
                                reasons=("no bars or no level, so acceptance is unknown",))
    # First close beyond the level, in the requested (or either) direction.
    cross_i, cross_dir = None, 0
    for i, b in enumerate(rows):
        d = 1 if b.close > lvl else -1 if b.close < lvl else 0
        prev_d = 0
        if i > 0:
            p = rows[i - 1].close
            prev_d = 1 if p > lvl else -1 if p < lvl else 0
        if d and d != prev_d and (direction in (None, 0) or d == direction):
            # A cross needs an observed prior close on the other side / at the
            # level; merely starting beyond it is not a breakout.
            if i > 0 and prev_d in (0, -d):
                cross_i, cross_dir = i, d
                break
    if cross_i is None:
        # Wick through the level without ever closing beyond it = rejection.
        poked = direction != -1 and any(b.high > lvl >= b.close for b in rows)
        poked_down = direction != 1 and any(b.low < lvl <= b.close for b in rows)
        if not (poked or poked_down) and direction and \
                (rows[0].close - lvl) * direction > 0:
            return AcceptanceResult("ok", "none", lvl, 0, 0, 0.0, 0, None,
                                    (f"price was already beyond {lvl:.2f} when the bars "
                                     f"start; no cross was observed",))
        if poked or poked_down:
            d = 1 if poked else -1
            return AcceptanceResult(
                "ok", "rejection", lvl, d, 0, 0.0, 0, None,
                (f"price poked {'above' if d > 0 else 'below'} {lvl:.2f} but never "
                 f"closed beyond it: rejection",))
        return AcceptanceResult("ok", "none", lvl, 0, 0, 0.0, 0, None,
                                (f"price never reached {lvl:.2f}",))
    after = rows[cross_i:]
    beyond = [b for b in after if (b.close - lvl) * cross_dir > 0]
    # Consecutive closes beyond, from the cross, before any re-entry.
    run = 0
    for b in after:
        if (b.close - lvl) * cross_dir > 0:
            run += 1
        else:
            break
    reentries = sum(1 for prev, cur in zip(after, after[1:])
                    if (prev.close - lvl) * cross_dir > 0 >= (cur.close - lvl) * cross_dir)
    still_beyond = (rows[-1].close - lvl) * cross_dir > 0
    minutes = None
    if rows[cross_i].ts is not None and beyond and beyond[-1].ts is not None:
        minutes = (beyond[-1].ts - rows[cross_i].ts) / 60.0 + 1.0
    before_vol = [b.volume for b in rows[:cross_i] if b.volume > 0]
    beyond_vol = [b.volume for b in beyond if b.volume > 0]
    vol_ratio = (sum(beyond_vol) / len(beyond_vol)) / (sum(before_vol) / len(before_vol)) \
        if before_vol and beyond_vol else None
    side = "above" if cross_dir > 0 else "below"
    vol_txt = f", volume {vol_ratio:.2f}x the pre-cross average" if vol_ratio else ""
    if still_beyond and run >= min_bars_beyond:
        cls, why = "sustained_acceptance", \
            f"{run} closes {side} {lvl:.2f} and still there{vol_txt}: accepted"
    elif still_beyond:
        cls, why = "breakout_attempt", \
            f"only {run} close(s) {side} {lvl:.2f} so far{vol_txt}: attempt, not yet accepted"
    elif run >= min_bars_beyond:
        cls, why = "failed_breakout", \
            f"accepted {side} {lvl:.2f} for {run} closes then closed back through{vol_txt}: failed breakout"
    else:
        cls, why = "rejection", \
            f"closed {side} {lvl:.2f} for only {run} bar(s) then back{vol_txt}: rejection"
    return AcceptanceResult("ok", cls, lvl, cross_dir, len(beyond), minutes,
                            reentries, vol_ratio, (why,))


# ---------------------------------------------------------------- research signals
@dataclass(frozen=True)
class ResearchSignal:
    name: str
    status: str                  # ok / insufficient_data
    direction: int = 0           # -1 / 0 / +1
    strength: float = 0.0        # 0..1
    reasons: Tuple[str, ...] = ()
    label: str = RESEARCH_LABEL
    auto_trade: bool = False     # RESEARCH only: never auto-traded


def _insufficient(name: str, why: str) -> ResearchSignal:
    return ResearchSignal(name, "insufficient_data", 0, 0.0,
                          (why + " (RESEARCH signal, not auto-traded)",))


def trend_continuation(bars: Any, atr: Optional[float] = None) -> ResearchSignal:
    """RESEARCH: price accepted beyond the initial balance, same side of VWAP."""
    rows = normalise_bars(bars)
    if len(rows) < 20:
        return _insufficient("trend_continuation", "fewer than 20 bars")
    ib, vw = initial_balance(rows), vwap(rows, atr=atr)
    if ib.high is None or vw.vwap is None:
        return _insufficient("trend_continuation", "initial balance or VWAP unknown")
    last = rows[-1].close
    for level, d, word in ((ib.high, 1, "above the initial-balance high"),
                           (ib.low, -1, "below the initial-balance low")):
        acc = classify_acceptance(rows, level, direction=d)
        if acc.classification == "sustained_acceptance" and (last - vw.vwap) * d > 0:
            strength = _clip01(0.4 + 0.1 * min(acc.bars_beyond, 4)
                               + (0.2 if (acc.volume_ratio or 0) >= 1.2 else 0.0))
            return ResearchSignal("trend_continuation", "ok", d, strength, (
                f"price accepted {word} {level:.2f} and holds the same side of VWAP "
                f"{vw.vwap:.2f} (RESEARCH signal, not auto-traded)",))
    return ResearchSignal("trend_continuation", "ok", 0, 0.0, (
        "no sustained acceptance beyond the initial balance with VWAP agreement "
        "(RESEARCH signal, not auto-traded)",))


def failed_auction_reversal(bars: Any, level: Any = None) -> ResearchSignal:
    """RESEARCH: a failed break of a level (default IB high/low) reverses."""
    rows = normalise_bars(bars)
    if len(rows) < 10:
        return _insufficient("failed_auction_reversal", "fewer than 10 bars")
    candidates = []
    if _num(level) is not None:
        candidates = [(_num(level), None)]
    else:
        ib = initial_balance(rows)
        if ib.high is not None:
            candidates = [(ib.high, 1), (ib.low, -1)]
    for lvl, d in candidates:
        acc = classify_acceptance(rows, lvl, direction=d)
        if acc.classification in ("failed_breakout", "rejection") and acc.direction:
            strength = _clip01(0.55 if acc.classification == "failed_breakout" else 0.4)
            return ResearchSignal("failed_auction_reversal", "ok", -acc.direction, strength, (
                acc.reasons[0] + "; reversal direction is opposite the failed break "
                "(RESEARCH signal, not auto-traded)",))
    return ResearchSignal("failed_auction_reversal", "ok", 0, 0.0, (
        "no failed auction at the tested level(s) (RESEARCH signal, not auto-traded)",))


def vwap_reversion(bars: Any, atr: Optional[float] = None,
                   threshold_sigma: float = 1.5) -> ResearchSignal:
    """RESEARCH: price stretched far from VWAP tends to revert towards it."""
    rows = normalise_bars(bars)
    if len(rows) < 10:
        return _insufficient("vwap_reversion", "fewer than 10 bars")
    vw = vwap(rows, atr=atr)
    if vw.vwap is None or vw.deviation_sigma is None:
        return _insufficient("vwap_reversion", "VWAP deviation in sigma units is unknown")
    dev = vw.deviation_sigma
    if abs(dev) < threshold_sigma:
        return ResearchSignal("vwap_reversion", "ok", 0, 0.0, (
            f"price is only {dev:+.2f} sigma from VWAP, inside the {threshold_sigma} "
            f"sigma stretch threshold (RESEARCH signal, not auto-traded)",))
    return ResearchSignal("vwap_reversion", "ok", -1 if dev > 0 else 1,
                          _clip01(0.3 + 0.2 * (abs(dev) - threshold_sigma)), (
        f"price is {dev:+.2f} sigma from VWAP {vw.vwap:.2f}: stretched, reversion "
        f"direction is back towards VWAP (RESEARCH signal, not auto-traded)",))


def volatility_expansion(bars: Any, recent_bars: int = 15) -> ResearchSignal:
    """RESEARCH: recent bar ranges expanding versus the earlier session."""
    rows = normalise_bars(bars)
    if len(rows) < recent_bars + 10:
        return _insufficient("volatility_expansion",
                             f"need at least {recent_bars + 10} bars")
    recent, earlier = rows[-recent_bars:], rows[:-recent_bars]
    avg = lambda bs: sum(b.high - b.low for b in bs) / len(bs)
    base = avg(earlier)
    if base <= 0:
        return _insufficient("volatility_expansion", "earlier bar ranges are zero")
    ratio = avg(recent) / base
    move = rows[-1].close - recent[0].open
    direction = 1 if move > 0 else -1 if move < 0 else 0
    if ratio < 1.3:
        return ResearchSignal("volatility_expansion", "ok", 0, 0.0, (
            f"recent ranges are {ratio:.2f}x the earlier average: no expansion "
            f"(RESEARCH signal, not auto-traded)",))
    return ResearchSignal("volatility_expansion", "ok", direction,
                          _clip01(0.3 + 0.3 * (ratio - 1.3)), (
        f"recent ranges expanded to {ratio:.2f}x the earlier average; direction "
        f"follows the recent move (RESEARCH signal, not auto-traded)",))


def research_signals(bars: Any, atr: Optional[float] = None) -> Tuple[ResearchSignal, ...]:
    """All four RESEARCH signals (never auto-traded)."""
    return (trend_continuation(bars, atr=atr), failed_auction_reversal(bars),
            vwap_reversion(bars, atr=atr), volatility_expansion(bars))


# ---------------------------------------------------------------- combined context
@dataclass(frozen=True)
class AuctionContext:
    status: str                  # ok / insufficient_data
    profile: VolumeProfile
    initial_balance: InitialBalance
    vwap: VwapResult
    migration: ValueMigration
    liquidity: Tuple[LiquidityLevel, ...]
    signals: Tuple[ResearchSignal, ...]
    bars_used: int
    reasons: Tuple[str, ...] = ()


def analyse_auction(bars: Any, *, atr: Optional[float] = None,
                    prior_poc=None, prior_vah=None, prior_val=None,
                    prev_high=None, prev_low=None, prev_close=None,
                    bucket_size: Optional[float] = None) -> AuctionContext:
    """One-call auction context: profile, IB, VWAP, migration, map, signals."""
    rows = normalise_bars(bars)
    prof = volume_profile(rows, bucket_size=bucket_size)
    ib = initial_balance(rows)
    vw = vwap(rows, atr=atr)
    mig = value_migration(prof, prior_poc=prior_poc, prior_vah=prior_vah, prior_val=prior_val)
    levels = liquidity_map(rows, prev_high=prev_high, prev_low=prev_low,
                           prev_close=prev_close, profile=prof, vwap_value=vw)
    signals = research_signals(rows, atr=atr)
    status = "ok" if rows else "insufficient_data"
    reasons = tuple(r for part in (prof, ib, vw, mig) for r in part.reasons)
    if not rows:
        reasons = ("no usable bars supplied",) + reasons
    return AuctionContext(status, prof, ib, vw, mig, levels, signals, len(rows), reasons)
