"""Honest paper-fill model: pay the spread, then pay charges. Pure functions, no network.

Phase-0 measurement fix (see the R&D plan): entries used to be booked at LTP and exits at LTP,
so the bid-ask spread was gated but never paid. Here a paper BUY fills at the ask and a paper
SELL (closing a long option) fills at the bid. When no usable two-sided quote exists the fill
is estimated from the mid or the LTP plus/minus half an estimated spread, and is clearly
flagged (`estimated=True` plus an ``*_est`` source) so estimated fills can be excluded or
stressed later instead of silently masquerading as real quotes.

Rows may be dicts or pandas Series (anything with ``.get``); pandas is not required.
All money values are rupees per option unit unless a name says otherwise. ``qty`` is the
number of option units (lot size x lots), matching how charges are levied.

Charges are CONFIGURABLE APPROXIMATIONS, not a contract note: defaults are round-number
estimates for Indian index options (brokerage Rs 20/order, STT 0.15% of sell premium,
exchange charge 0.053% of premium turnover, GST 18% on brokerage+exchange). Verify against
your broker's contract note and pass a ChargesConfig with your actual rates. Note that
option_chain.trade_charges() carries a more detailed statutory model (SEBI fee, stamp duty,
per-exchange transaction rates) and remains the single charges deduction in the paper book;
estimate_charges() here is the portable approximation for backtests / friction sensitivity.
Do not deduct both.
"""
import math
from dataclasses import dataclass

# Full bid-ask spread assumed (% of the reference price) when a row carries no spread
# information at all. Half of it is charged on each side. 1.0% sits inside the paper
# book's 1.5% spread gate; it is an assumption to recalibrate from real fills, and any
# fill that uses it is flagged estimated.
DEFAULT_ESTIMATED_SPREAD_PCT = 1.0


@dataclass(frozen=True)
class ChargesConfig:
    """Configurable approximation of round-trip option charges (see module docstring).

    brokerage_per_order: flat rupees per order (a round trip is two orders).
    stt_sell_rate: fraction of sell-side premium (0.0015 = 0.15%).
    exchange_rate: fraction of premium turnover, both sides combined base.
    gst_rate: fraction applied to (brokerage + exchange charge).
    other_rate: fraction of premium turnover for anything else (SEBI/stamp/etc.),
        folded into one knob; 0 by default.
    """
    brokerage_per_order: float = 20.0
    stt_sell_rate: float = 0.0015
    exchange_rate: float = 0.00053
    gst_rate: float = 0.18
    other_rate: float = 0.0


_ALIASES = {
    "bid": ("bid", "bid_price", "best_bid", "buy_price"),
    "ask": ("ask", "ask_price", "offer", "offer_price", "best_ask", "sell_price"),
    "ltp": ("ltp", "last_price", "last_traded_price", "last"),
    "mid": ("mid", "mid_price", "midpoint"),
    "spread": ("spread",),
    "spread_pct": ("spread_pct", "spread_percent"),
    "iv": ("iv", "implied_volatility", "iv_pct"),
    "delta": ("delta",),
    "gamma": ("gamma",),
    "theta": ("theta", "theta_per_day"),
    "vega": ("vega", "vega_per_iv_point"),
    "dte": ("dte", "days_to_expiry", "dte_days"),
}


def _num(value):
    """float(value) if it is a finite real number (numeric strings allowed), else None.
    Booleans and NaN/inf (e.g. empty pandas cells) become None."""
    if value is None or isinstance(value, bool):
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def _get(row, keys):
    if row is None:
        return None
    getter = getattr(row, "get", None)
    for key in keys:
        try:
            value = getter(key) if getter is not None else row[key]
        except Exception:
            value = None
        value = _num(value)
        if value is not None:
            return value
    return None


def quote_snapshot(row):
    """Normalise a quote row (dict or pandas Series) to one shape.

    Returns {bid, ask, mid, ltp, spread, spread_pct, iv, delta, gamma, theta, vega, dte},
    each a float or None. Common key aliases are accepted (bid_price, offer,
    implied_volatility, theta_per_day, ...). IV/Greeks/DTE are passed through in whatever
    units the row carries (this codebase's iv_pct is percent, theta_per_day is per day).
    A crossed market (ask < bid) or non-positive bid/ask is treated as no two-sided quote:
    bid/ask are still reported as supplied, but mid/spread are not derived from them.
    """
    snap = {name: _get(row, keys) for name, keys in _ALIASES.items()}
    bid, ask = snap["bid"], snap["ask"]
    two_sided = bid is not None and ask is not None and bid > 0 and ask >= bid
    if two_sided:    # a real two-sided quote beats any supplied spread/spread_pct columns
        snap["mid"] = (bid + ask) / 2.0
        snap["spread"] = ask - bid
        snap["spread_pct"] = snap["spread"] / snap["mid"] * 100.0 if snap["mid"] > 0 else None
    elif snap["mid"] is not None and snap["mid"] <= 0:
        snap["mid"] = None
    if snap["spread"] is not None and snap["spread"] < 0:
        snap["spread"] = None
    if snap["spread"] is None and snap["spread_pct"] is not None:
        ref = snap["mid"] if snap["mid"] is not None else snap["ltp"]
        if ref is not None and ref > 0 and snap["spread_pct"] >= 0:
            snap["spread"] = ref * snap["spread_pct"] / 100.0
    if snap["spread_pct"] is None and snap["spread"] is not None:
        ref = snap["mid"] if snap["mid"] is not None else snap["ltp"]
        if ref is not None and ref > 0:
            snap["spread_pct"] = snap["spread"] / ref * 100.0
    if snap["spread_pct"] is not None and snap["spread_pct"] < 0:
        snap["spread_pct"] = None
    return snap


def _half_spread(snap, ref, estimated_spread_pct):
    """Half the (known or estimated) full spread, in rupees per unit, around `ref`."""
    if snap["spread"] is not None:
        return snap["spread"] / 2.0
    pct = snap["spread_pct"] if snap["spread_pct"] is not None else estimated_spread_pct
    return ref * pct / 200.0


def _fill(row, qty, charges, estimated_spread_pct, side):
    # `charges` is accepted for API symmetry with estimate_charges()/round_trip_friction();
    # charges are never folded into the fill price (that would double-count them when the
    # caller also deducts estimate_charges). It is validated only if supplied.
    if charges is not None and not isinstance(charges, ChargesConfig):
        raise TypeError("charges must be a ChargesConfig or None")
    if estimated_spread_pct is None:
        estimated_spread_pct = DEFAULT_ESTIMATED_SPREAD_PCT
    snap = quote_snapshot(row)
    bid, ask, mid, ltp = snap["bid"], snap["ask"], snap["mid"], snap["ltp"]
    fill_price, source, estimated = None, None, True
    if side == "entry":
        if ask is not None and ask > 0 and (bid is None or bid <= 0 or ask >= bid):
            fill_price, source, estimated = ask, "ask", False
        elif mid is not None and mid > 0:
            fill_price = mid + _half_spread(snap, mid, estimated_spread_pct)
            source = "mid+half_spread_est"
        elif ltp is not None and ltp > 0:
            fill_price = ltp + _half_spread(snap, ltp, estimated_spread_pct)
            source = "ltp+spread_est"
        else:
            source = "ltp+spread_est"   # no usable price at all: fill_price stays None
    else:
        if bid is not None and bid > 0 and (ask is None or ask <= 0 or ask >= bid):
            fill_price, source, estimated = bid, "bid", False
        elif mid is not None and mid > 0:
            fill_price = max(0.0, mid - _half_spread(snap, mid, estimated_spread_pct))
            source = "mid-half_spread_est"
        elif ltp is not None and ltp > 0:
            fill_price = max(0.0, ltp - _half_spread(snap, ltp, estimated_spread_pct))
            source = "ltp-spread_est"
        else:
            source = "ltp-spread_est"
    out = {"fill_price": fill_price, "source": source, "estimated": estimated, "qty": qty}
    out.update(snap)
    return out


def entry_fill(row, qty=1, charges=None, estimated_spread_pct=None):
    """Paper BUY fill for one option row: at the ask when a valid ask exists, else
    mid + half estimated spread, else LTP + half estimated spread (flagged estimated).
    Returns fill_price/source/estimated/qty plus the quote_snapshot() fields.
    fill_price is None only when the row has no usable price at all."""
    return _fill(row, qty, charges, estimated_spread_pct, "entry")


def exit_fill(row, qty=1, charges=None, estimated_spread_pct=None):
    """Paper SELL fill (closing a long option): at the bid when a valid bid exists, else
    mid - half estimated spread, else LTP - half estimated spread (flagged estimated,
    floored at 0). Same return shape as entry_fill()."""
    return _fill(row, qty, charges, estimated_spread_pct, "exit")


def estimate_charges(entry_price, exit_price, qty=1, charges=None):
    """Approximate round-trip charges (buy then sell) in rupees. See ChargesConfig.

    Returns {brokerage, stt, exchange, gst, other, total, per_unit}; brokerage covers
    both orders, STT is on the sell premium only, GST on brokerage+exchange.
    Raises ValueError for missing/negative prices or non-positive qty: a charges number
    for a trade that cannot be priced would be fiction.
    """
    cfg = charges if charges is not None else ChargesConfig()
    if not isinstance(cfg, ChargesConfig):
        raise TypeError("charges must be a ChargesConfig or None")
    entry, exit_ = _num(entry_price), _num(exit_price)
    qty = _num(qty)
    if entry is None or exit_ is None or entry < 0 or exit_ < 0:
        raise ValueError("entry_price and exit_price must be non-negative numbers")
    if qty is None or qty <= 0:
        raise ValueError("qty must be positive")
    buy_turnover, sell_turnover = entry * qty, exit_ * qty
    brokerage = 2.0 * cfg.brokerage_per_order
    stt = sell_turnover * cfg.stt_sell_rate
    exchange = (buy_turnover + sell_turnover) * cfg.exchange_rate
    gst = (brokerage + exchange) * cfg.gst_rate
    other = (buy_turnover + sell_turnover) * cfg.other_rate
    total = brokerage + stt + exchange + gst + other
    return {"brokerage": brokerage, "stt": stt, "exchange": exchange, "gst": gst,
            "other": other, "total": total, "per_unit": total / qty}


def _leg_spread_cost(fill, side):
    """Spread paid on one leg vs its reference (mid preferred, else LTP), per unit,
    floored at 0 so a stale LTP on the wrong side of the quote cannot invent a rebate."""
    ref = fill["mid"] if fill["mid"] is not None else fill["ltp"]
    if ref is None or fill["fill_price"] is None:
        return 0.0
    cost = (fill["fill_price"] - ref) if side == "entry" else (ref - fill["fill_price"])
    return max(0.0, cost)


def round_trip_friction(entry_row, exit_row, qty=1, charges=None, multiplier=1.0):
    """Total round-trip friction per option unit: spread paid on both legs + charges.

    `multiplier` scales only the spread/slippage component (charges are what they are),
    which is the 1x/2x/3x stress the R&D plan asks for: if the edge dies at 2x friction,
    it was never edge. Returns spread_cost_per_unit, charges_per_unit, total_per_unit,
    the entry/exit fill prices and sources, `estimated` (either leg estimated), the
    multiplier/qty used, and the full charges breakdown. Raises ValueError if either
    row has no usable price.
    """
    mult = _num(multiplier)
    if mult is None or mult < 0:
        raise ValueError("multiplier must be a non-negative number")
    entry = entry_fill(entry_row, qty=qty, charges=charges)
    exit_ = exit_fill(exit_row, qty=qty, charges=charges)
    if entry["fill_price"] is None or exit_["fill_price"] is None:
        raise ValueError("round-trip friction needs a usable price on both rows")
    spread_cost = _leg_spread_cost(entry, "entry") + _leg_spread_cost(exit_, "exit")
    charge = estimate_charges(entry["fill_price"], exit_["fill_price"], qty=qty, charges=charges)
    return {
        "spread_cost_per_unit": spread_cost,
        "charges_per_unit": charge["per_unit"],
        "total_per_unit": mult * spread_cost + charge["per_unit"],
        "entry_fill_price": entry["fill_price"], "exit_fill_price": exit_["fill_price"],
        "entry_price": entry["fill_price"], "exit_price": exit_["fill_price"],
        "entry_fill_source": entry["source"], "exit_fill_source": exit_["source"],
        "entry_source": entry["source"], "exit_source": exit_["source"],
        "estimated": bool(entry["estimated"] or exit_["estimated"]),
        "multiplier": mult, "qty": qty, "charges": charge,
    }


def friction_sensitivity(entry_row, exit_row, qty=1, charges=None):
    """{1.0: total_per_unit, 2.0: ..., 3.0: ...} under 1x/2x/3x spread stress."""
    return {m: round_trip_friction(entry_row, exit_row, qty=qty, charges=charges,
                                   multiplier=m)["total_per_unit"]
            for m in (1.0, 2.0, 3.0)}
