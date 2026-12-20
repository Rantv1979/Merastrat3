"""Spot-vs-futures context: basis, OI quadrant and divergence (pure).

No Streamlit, broker or network imports.  Descriptive only: basis and the
price/OI quadrant say how futures positioning changed, not where price
goes next.  Missing inputs return status 'unknown' with the reason, never
a guessed quadrant.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Optional, Tuple

from market_data import to_epoch

# Spot and futures moves smaller than this (percent) count as "no move",
# so tiny opposite ticks are not dressed up as a divergence.
DIVERGENCE_MIN_MOVE_PCT = 0.05


def _num(value: Any) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def basis(spot: Any, futures_price: Any) -> Optional[float]:
    """Futures minus spot, in points (positive = futures at a premium)."""
    s, f = _num(spot), _num(futures_price)
    return None if s is None or f is None else f - s


def annualised_basis_pct(spot: Any, futures_price: Any,
                         days_to_expiry: Any) -> Optional[float]:
    """Basis as an annualised % of spot: (basis/spot) * 365/days * 100."""
    s, b, days = _num(spot), basis(spot, futures_price), _num(days_to_expiry)
    if s is None or s == 0 or b is None or days is None or days <= 0:
        return None
    return b / s * 365.0 / days * 100.0


def classify_quadrant(futures_price_change: Any, oi_change: Any) -> str:
    """Price+OI quadrant, or 'unknown' if either change is missing/flat."""
    price, oi = _num(futures_price_change), _num(oi_change)
    if price is None or oi is None or price == 0 or oi == 0:
        return "unknown"
    if price > 0:
        return "long_buildup" if oi > 0 else "short_covering"
    return "short_buildup" if oi > 0 else "long_unwinding"


_QUADRANT_TEXT = {
    "long_buildup": "futures price up with OI up: new longs are being added (long buildup)",
    "short_buildup": "futures price down with OI up: new shorts are being added (short buildup)",
    "long_unwinding": "futures price down with OI down: longs are exiting (long unwinding)",
    "short_covering": "futures price up with OI down: shorts are exiting (short covering)",
}


@dataclass(frozen=True)
class FuturesIntelligence:
    status: str                  # ok / partial / unknown
    basis: Optional[float] = None
    basis_pct: Optional[float] = None
    annualised_basis_pct: Optional[float] = None
    basis_change: Optional[float] = None           # vs prior basis, points
    futures_price_change: Optional[float] = None
    futures_change_pct: Optional[float] = None
    spot_change_pct: Optional[float] = None
    oi_change: Optional[float] = None
    oi_change_pct: Optional[float] = None
    quadrant: str = "unknown"    # long_buildup/short_buildup/long_unwinding/short_covering/unknown
    divergence: Optional[bool] = None   # None = cannot be assessed
    divergence_direction: int = 0       # +1 futures leading up vs spot, -1 down, 0 none
    days_to_expiry: Optional[float] = None
    reasons: Tuple[str, ...] = ()


def _days_to_expiry(days_to_expiry: Any, expiry: Any, now: Any) -> Optional[float]:
    days = _num(days_to_expiry)
    if days is not None:
        return days
    expiry_epoch = to_epoch(expiry)
    if expiry_epoch is None:
        return None
    now_epoch = to_epoch(now)
    if now_epoch is None:
        now_epoch = datetime.now().astimezone().timestamp()
    return (expiry_epoch - now_epoch) / 86400.0


def analyse_futures(spot: Any = None, futures_price: Any = None, *,
                    oi: Any = None, prior_oi: Any = None,
                    prior_basis: Any = None,
                    prior_spot: Any = None, prior_futures_price: Any = None,
                    days_to_expiry: Any = None, expiry: Any = None,
                    now: Any = None) -> FuturesIntelligence:
    """Basis / annualised basis / quadrant / divergence, with reasons.

    ``prior_*`` values are the same fields at an earlier snapshot (e.g. the
    previous poll or the day open).  Without them the corresponding output
    is unknown, not zero.
    """
    s, f = _num(spot), _num(futures_price)
    if s is None or f is None or s <= 0 or f <= 0:
        return FuturesIntelligence("unknown", reasons=(
            "spot or futures price is missing/invalid, so basis and quadrant are unknown",))
    days = _days_to_expiry(days_to_expiry, expiry, now)
    b = f - s
    basis_pct = b / s * 100.0
    ann = annualised_basis_pct(s, f, days)
    p_basis = _num(prior_basis)
    if p_basis is None and prior_spot is not None and prior_futures_price is not None:
        p_basis = basis(prior_spot, prior_futures_price)
    basis_change = b - p_basis if p_basis is not None else None

    p_fut, p_spot = _num(prior_futures_price), _num(prior_spot)
    fut_change = f - p_fut if p_fut is not None else None
    fut_pct = fut_change / p_fut * 100.0 if fut_change is not None and p_fut else None
    spot_pct = (s - p_spot) / p_spot * 100.0 if p_spot else None
    oi_v, p_oi = _num(oi), _num(prior_oi)
    oi_change = oi_v - p_oi if oi_v is not None and p_oi is not None else None
    oi_pct = oi_change / p_oi * 100.0 if oi_change is not None and p_oi else None
    quadrant = classify_quadrant(fut_change, oi_change)

    divergence, div_dir = None, 0
    if spot_pct is not None and fut_pct is not None:
        opposite = (spot_pct > DIVERGENCE_MIN_MOVE_PCT and fut_pct < -DIVERGENCE_MIN_MOVE_PCT) or \
                   (spot_pct < -DIVERGENCE_MIN_MOVE_PCT and fut_pct > DIVERGENCE_MIN_MOVE_PCT)
        divergence = bool(opposite)
        div_dir = (1 if fut_pct > 0 else -1) if opposite else 0

    reasons = [f"basis {b:+.2f} pts ({basis_pct:+.3f}% of spot): futures at a "
               f"{'premium' if b > 0 else 'discount' if b < 0 else 'flat to spot'}"]
    if ann is not None:
        reasons.append(f"annualised basis {ann:+.2f}% over {days:.1f} days to expiry")
    elif days is None:
        reasons.append("days to expiry not supplied, so annualised basis is unknown")
    if basis_change is not None:
        reasons.append(f"basis {'widened' if basis_change > 0 else 'narrowed' if basis_change < 0 else 'unchanged'} "
                       f"by {abs(basis_change):.2f} pts versus the prior snapshot")
    if quadrant != "unknown":
        reasons.append(_QUADRANT_TEXT[quadrant]
                       + (f" (OI {oi_change:+.0f}" + (f", {oi_pct:+.2f}%" if oi_pct is not None else "") + ")"))
    else:
        missing = [name for name, val in (("prior futures price", fut_change),
                                          ("OI change", oi_change)) if val is None]
        reasons.append("price/OI quadrant is unknown"
                       + (f" (missing {', '.join(missing)})" if missing else
                          " (price or OI is flat)"))
    if divergence is None:
        reasons.append("spot-futures divergence cannot be assessed without prior spot and futures prices")
    elif divergence:
        reasons.append(f"spot ({spot_pct:+.2f}%) and futures ({fut_pct:+.2f}%) moved in "
                       f"opposite directions: divergence, futures leading "
                       f"{'up' if div_dir > 0 else 'down'}")
    else:
        reasons.append(f"spot ({spot_pct:+.2f}%) and futures ({fut_pct:+.2f}%) agree: no divergence")
    status = "ok" if quadrant != "unknown" and divergence is not None else "partial"
    return FuturesIntelligence(status, b, basis_pct, ann, basis_change, fut_change,
                               fut_pct, spot_pct, oi_change, oi_pct, quadrant,
                               divergence, div_dir, days, tuple(reasons))
