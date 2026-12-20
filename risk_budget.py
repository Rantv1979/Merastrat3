"""Portfolio risk budget for the paper book: correlated indices are one bet, not four.

Pure functions, no network. The per-index rules in option_chain.SignalBook (one open call
per index, daily cap, loss pause) cannot see the portfolio: NIFTY and SENSEX move together,
as do BANKNIFTY and BANKEX, so four simultaneous same-direction calls are one market move
counted four times. check_new_call() is the portfolio-level gate consulted before opening
any new call, whatever the setup.
"""
import math
from dataclasses import dataclass

# Indices that are effectively the same underlying bet for intraday direction.
CORRELATED_GROUPS = ({"NIFTY", "SENSEX"}, {"BANKNIFTY", "BANKEX"})


@dataclass(frozen=True)
class RiskConfig:
    """Portfolio caps. daily_loss_stop_r is in R (multiples of per-trade risk):
    once today's realised R is at or below it, no new calls today."""
    max_open_total: int = 2        # open calls across all indices/setups
    max_per_group: int = 1         # open calls inside one correlated group
    max_same_direction: int = 2    # open calls leaning the same way
    daily_loss_stop_r: float = -3.0


def group_of(index):
    """The correlated group containing `index` as a frozenset, or None if ungrouped."""
    if index is None:
        return None
    name = str(index).strip().upper()
    for group in CORRELATED_GROUPS:
        if name in group:
            return frozenset(group)
    return None


def _direction(value):
    """Normalise direction spellings to BULLISH / BEARISH (or None if unreadable).
    Buying a CE is a bullish bet and buying a PE a bearish one, so CE/PE map across."""
    if value is None:
        return None
    text = str(value).strip().upper()
    if text in ("BULLISH", "BULL", "LONG", "UP", "CE", "CALL", "BUY CE", "BUY CALL"):
        return "BULLISH"
    if text in ("BEARISH", "BEAR", "SHORT", "DOWN", "PE", "PUT", "BUY PE", "BUY PUT"):
        return "BEARISH"
    if "BULL" in text or text.endswith(" CE"):
        return "BULLISH"
    if "BEAR" in text or text.endswith(" PE"):
        return "BEARISH"
    return None


def _num(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def _realised_r(closed_today):
    """Sum of today's realised R. Per closed call: pnl_r if present, else
    pnl / risk_amt when both are present (risk_amt > 0), else the call is ignored
    (an unmeasurable trade must not silently count as 0R against the loss stop --
    but it also cannot be invented, so it is skipped and the stop is a floor)."""
    total = 0.0
    for call in closed_today or []:
        if not isinstance(call, dict):
            continue
        pnl_r = _num(call.get("pnl_r"))
        if pnl_r is not None:
            total += pnl_r
            continue
        pnl, risk = _num(call.get("pnl")), _num(call.get("risk_amt"))
        if pnl is not None and risk is not None and risk > 0:
            total += pnl / risk
    return total


def check_new_call(open_calls, closed_today, candidate_index, candidate_direction, config=None):
    """May a new call on `candidate_index` in `candidate_direction` be opened?

    open_calls: list of dicts with index/direction keys (extra keys ignored).
    closed_today: list of dicts closed today (see _realised_r for the R convention).
    Returns (allowed: bool, reason: str); reason is "ok" when allowed and otherwise
    names the cap that blocked, in check order: daily loss stop, correlated-group cap,
    total open cap, same-direction cap.
    """
    cfg = config if config is not None else RiskConfig()
    if not isinstance(cfg, RiskConfig):
        raise TypeError("config must be a RiskConfig or None")
    open_calls = [c for c in (open_calls or []) if isinstance(c, dict)]

    realised = _realised_r(closed_today)
    if cfg.daily_loss_stop_r is not None and realised <= cfg.daily_loss_stop_r:
        return False, (f"daily loss stop hit: realised {realised:.2f}R today "
                       f"(stop {cfg.daily_loss_stop_r:g}R), no new calls")

    group = group_of(candidate_index)
    if group is not None:
        in_group = [c for c in open_calls
                    if str(c.get("index") or "").strip().upper() in group]
        if len(in_group) >= cfg.max_per_group:
            names = ", ".join(sorted({str(c.get("index")) for c in in_group}))
            return False, (f"correlated-group cap: {len(in_group)} open call(s) in "
                           f"{'/'.join(sorted(group))} ({names}), max {cfg.max_per_group} "
                           f"-- {candidate_index} is the same bet")

    if len(open_calls) >= cfg.max_open_total:
        return False, (f"total open cap: {len(open_calls)} call(s) already open, "
                       f"max {cfg.max_open_total}")

    direction = _direction(candidate_direction)
    if direction is not None:
        same = [c for c in open_calls if _direction(c.get("direction")) == direction]
        if len(same) >= cfg.max_same_direction:
            return False, (f"same-direction cap: {len(same)} open {direction} call(s), "
                           f"max {cfg.max_same_direction}")

    return True, "ok"
