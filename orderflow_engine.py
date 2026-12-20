"""OFI-lite: snapshot book imbalance from timestamped depth snapshots.

IMPORTANT -- what this is NOT: this is snapshot imbalance sampled at
whatever interval the caller polled the book.  It is NOT true tick-level
order-flow imbalance (OFI), which needs every book update, and it is NOT
institutional detection: a large displayed quantity can be one retail
order, a market-maker quote, or an iceberg's visible tip, and displayed
quantity can be cancelled before it trades.  Treat the output as weak,
descriptive context only.

Pure and deterministic: no Streamlit, broker or network imports.  Input is
a sequence of dicts (or a DataFrame) with ``ts``, ``bid``, ``bid_qty``,
``ask``, ``ask_qty`` and optionally ``ltp`` and ``volume``.  A single
snapshot, or timestamps that do not strictly increase, returns
status 'insufficient_data' rather than a made-up number.
"""
from __future__ import annotations

import math
import statistics
from dataclasses import dataclass
from typing import Any, Mapping, Optional, Tuple

from market_data import to_epoch

SPREAD_EXPANSION_RATIO = 1.5
REPLENISHMENT_RECOVERY = 0.8     # qty must recover to >=80% of its pre-drop level


def _num(value: Any) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def book_imbalance(bid_qty: Any, ask_qty: Any) -> Optional[float]:
    """(bid_qty - ask_qty) / (bid_qty + ask_qty), in [-1, 1]; None if empty."""
    b, a = _num(bid_qty), _num(ask_qty)
    if b is None or a is None or b < 0 or a < 0 or b + a <= 0:
        return None
    return (b - a) / (b + a)


@dataclass(frozen=True)
class DepthSnapshot:
    ts: float                    # epoch seconds
    bid: float
    bid_qty: float
    ask: float
    ask_qty: float
    ltp: Optional[float] = None
    volume: Optional[float] = None

    @property
    def spread(self) -> float:
        return self.ask - self.bid

    @property
    def imbalance(self) -> Optional[float]:
        return book_imbalance(self.bid_qty, self.ask_qty)


def normalise_snapshots(snapshots: Any) -> Tuple[DepthSnapshot, ...]:
    """Dicts/DataFrame/DepthSnapshot sequence -> clean tuple (order preserved)."""
    if snapshots is None:
        return ()
    if hasattr(snapshots, "to_dict"):
        try:
            snapshots = snapshots.to_dict("records")
        except Exception:
            return ()
    out = []
    for row in snapshots or []:
        if isinstance(row, DepthSnapshot):
            out.append(row)
            continue
        if not isinstance(row, Mapping):
            continue
        ts = None
        for key in ("ts", "timestamp", "datetime", "time"):
            if row.get(key) is not None:
                ts = to_epoch(row.get(key))
                break
        bid, ask = _num(row.get("bid")), _num(row.get("ask"))
        bid_q = _num(row.get("bid_qty", row.get("bid_quantity")))
        ask_q = _num(row.get("ask_qty", row.get("ask_quantity")))
        if None in (ts, bid, ask, bid_q, ask_q) or bid_q < 0 or ask_q < 0:
            continue
        out.append(DepthSnapshot(ts, bid, bid_q, ask, ask_q,
                                 _num(row.get("ltp")), _num(row.get("volume"))))
    return tuple(out)


@dataclass(frozen=True)
class OrderflowResult:
    status: str                  # ok / insufficient_data
    snapshots_used: int = 0
    imbalance: Optional[float] = None              # latest snapshot, [-1, 1]
    cumulative_imbalance: Optional[float] = None   # time-weighted mean imbalance
    cumulative_qty_imbalance: Optional[float] = None  # net qty change, normalised
    bid_qty_change: Optional[float] = None         # last - first
    ask_qty_change: Optional[float] = None
    bid_qty_last_change: Optional[float] = None    # last step only
    ask_qty_last_change: Optional[float] = None
    spread: Optional[float] = None                 # latest ask - bid
    spread_change: Optional[float] = None          # latest - first
    spread_ratio: Optional[float] = None           # latest / median earlier spread
    spread_expansion: bool = False
    replenishment: bool = False
    replenishment_side: Optional[str] = None       # 'bid' / 'ask' / 'both'
    ltp_change: Optional[float] = None
    volume_delta: Optional[float] = None
    direction: int = 0           # sign of cumulative imbalance (descriptive only)
    reasons: Tuple[str, ...] = ()


def _replenishment_side(rows, side: str) -> bool:
    """Qty dropped, then recovered at the same-or-better price (refilled book)."""
    qty = [getattr(r, f"{side}_qty") for r in rows]
    price = [getattr(r, side) for r in rows]
    for i in range(1, len(rows)):
        if qty[i] < qty[i - 1]:                      # a drop happened at i
            for j in range(i + 1, len(rows)):
                better = price[j] >= price[i - 1] if side == "bid" else price[j] <= price[i - 1]
                if better and qty[j] >= REPLENISHMENT_RECOVERY * qty[i - 1] > 0:
                    return True
    return False


def analyse_orderflow(snapshots: Any) -> OrderflowResult:
    """OFI-lite over timestamped depth snapshots (see module docstring)."""
    rows = normalise_snapshots(snapshots)
    if len(rows) < 2:
        return OrderflowResult("insufficient_data", len(rows), reasons=(
            "fewer than two usable depth snapshots, so snapshot imbalance "
            "over time cannot be measured",))
    if any(b.ts <= a.ts for a, b in zip(rows, rows[1:])):
        return OrderflowResult("insufficient_data", len(rows), reasons=(
            "snapshot timestamps do not strictly increase, so the sequence "
            "cannot be trusted in this order",))
    first, last = rows[0], rows[-1]
    # Time-weighted mean of each snapshot's imbalance over its holding period.
    weighted, total_dt = 0.0, 0.0
    for a, b in zip(rows, rows[1:]):
        imb = a.imbalance
        if imb is not None:
            weighted += imb * (b.ts - a.ts)
            total_dt += b.ts - a.ts
    cumulative = weighted / total_dt if total_dt > 0 else last.imbalance
    bid_change = last.bid_qty - first.bid_qty
    ask_change = last.ask_qty - first.ask_qty
    denom = abs(bid_change) + abs(ask_change)
    qty_imbalance = (bid_change - ask_change) / denom if denom > 0 else 0.0
    earlier_spreads = [r.spread for r in rows[:-1]]
    median_spread = statistics.median(earlier_spreads) if earlier_spreads else None
    spread_ratio = last.spread / median_spread if median_spread and median_spread > 0 else None
    expansion = bool(spread_ratio is not None and spread_ratio >= SPREAD_EXPANSION_RATIO
                     and last.spread > median_spread)
    bid_repl, ask_repl = _replenishment_side(rows, "bid"), _replenishment_side(rows, "ask")
    repl_side = "both" if bid_repl and ask_repl else "bid" if bid_repl else \
        "ask" if ask_repl else None
    ltp_change = last.ltp - first.ltp if first.ltp is not None and last.ltp is not None else None
    volume_delta = last.volume - first.volume \
        if first.volume is not None and last.volume is not None else None
    direction = 1 if (cumulative or 0) > 0.05 else -1 if (cumulative or 0) < -0.05 else 0

    reasons = []
    if last.imbalance is not None:
        lean = "bid-heavy" if last.imbalance > 0.05 else \
            "ask-heavy" if last.imbalance < -0.05 else "balanced"
        reasons.append(f"latest book is {lean}: snapshot imbalance {last.imbalance:+.2f} "
                       f"(bid qty {last.bid_qty:.0f} vs ask qty {last.ask_qty:.0f})")
    if cumulative is not None:
        reasons.append(f"time-weighted snapshot imbalance {cumulative:+.2f} over "
                       f"{len(rows)} snapshots (not tick OFI, not institutional flow)")
    reasons.append(f"bid qty {bid_change:+.0f} and ask qty {ask_change:+.0f} since the first snapshot")
    if expansion:
        reasons.append(f"spread widened to {last.spread:.2f}, {spread_ratio:.1f}x its "
                       f"earlier median: liquidity is thinner or quotes are defensive")
    if repl_side:
        reasons.append(f"{repl_side} quantity dropped then refilled to at least "
                       f"{REPLENISHMENT_RECOVERY:.0%} at the same-or-better price (replenishment)")
    if ltp_change is not None:
        reasons.append(f"LTP moved {ltp_change:+.2f} over the window")
    return OrderflowResult(
        "ok", len(rows), last.imbalance, cumulative, qty_imbalance,
        bid_change, ask_change,
        last.bid_qty - rows[-2].bid_qty, last.ask_qty - rows[-2].ask_qty,
        last.spread, last.spread - first.spread, spread_ratio, expansion,
        bool(repl_side), repl_side, ltp_change, volume_delta, direction, tuple(reasons))


# Aliases matching the v6 spec wording.
ofi_lite = analyse_orderflow
orderflow_lite = analyse_orderflow
