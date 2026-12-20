"""Execution quality: what the fill actually cost vs the decision price.

Pure logic, no Streamlit/Kite/network. Complements execution.py (which models
paper fills: BUY at ask, SELL at bid, charges via ChargesConfig) by measuring
realised/paper fills after the fact -- implementation shortfall, the gap
between the price at decision time and the all-in price actually paid/received.

Sign convention (adverse-positive everywhere): a BUY filled above the decision
price and a SELL filled below it both have positive slippage/shortfall.
Negative shortfall means price improvement beat charges. ``qty`` is option
units (lot size x lots), matching execution.py. Prices/charges are rupees.
``side`` is "BUY"/"SELL"; "ENTRY"/"EXIT" are accepted as the long-option
convention of execution.py (entry = buy, exit = sell to close).

Nothing here invents a quote: with no valid two-sided bid/ask, spread and
vs-mid figures are None, while vs-decision shortfall (which needs only the
decision price, fill, and charges) is still measured.
"""
import math
import statistics
from dataclasses import dataclass


def _num(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


_SIDES = {"BUY": "BUY", "B": "BUY", "LONG": "BUY", "ENTRY": "BUY",
          "SELL": "SELL", "S": "SELL", "SHORT": "SELL", "EXIT": "SELL"}


def normalise_side(side):
    text = str(side).strip().upper() if side is not None else ""
    if text not in _SIDES:
        raise ValueError(f"side must be BUY/SELL (or ENTRY/EXIT), got {side!r}")
    return _SIDES[text]


@dataclass(frozen=True)
class ExecutionRecord:
    """One fill measured against the price when the decision was made.

    decision_price: reference price at decision time (per unit, > 0).
    fill_price:     actual/paper fill price per unit (> 0). Alias: ``fill``.
    bid/ask:        quote at decision/fill time, if known (else None).
    qty:            option units (> 0). charges: total Rs for this leg (>= 0).
    estimated:      True when the fill came from an estimated spread
                    (execution.py flags these); kept so aggregates can
                    separate measured fills from modelled ones.
    """
    decision_price: float
    fill_price: float
    bid: float = None
    ask: float = None
    qty: float = 1.0
    side: str = "BUY"
    charges: float = 0.0
    symbol: str = None
    timestamp: object = None
    estimated: bool = False

    def __post_init__(self):
        for name in ("decision_price", "fill_price", "qty"):
            value = _num(getattr(self, name))
            if value is None or value <= 0:
                raise ValueError(f"{name} must be a positive number")
            object.__setattr__(self, name, value)
        charges = _num(self.charges)
        if charges is None or charges < 0:
            raise ValueError("charges must be a non-negative number")
        object.__setattr__(self, "charges", charges)
        for name in ("bid", "ask"):
            object.__setattr__(self, name, _num(getattr(self, name)))
        object.__setattr__(self, "side", normalise_side(self.side))
        object.__setattr__(self, "estimated", bool(self.estimated))

    # ------------------------------------------------------------- aliases
    @property
    def fill(self):
        return self.fill_price

    @property
    def sign(self):
        """+1 for BUY, -1 for SELL: adverse slippage = sign * (fill - ref)."""
        return 1.0 if self.side == "BUY" else -1.0

    # ------------------------------------------------------------ quote math
    @property
    def has_valid_quote(self):
        return (self.bid is not None and self.ask is not None
                and self.bid > 0 and self.ask >= self.bid)

    @property
    def mid(self):
        return (self.bid + self.ask) / 2.0 if self.has_valid_quote else None

    @property
    def spread(self):
        """Full bid-ask spread per unit, or None without a valid quote."""
        return self.ask - self.bid if self.has_valid_quote else None

    @property
    def spread_pct(self):
        return self.spread / self.mid * 100.0 if self.has_valid_quote else None

    @property
    def spread_bps(self):
        return self.spread / self.mid * 10000.0 if self.has_valid_quote else None

    @property
    def spread_cost_per_unit(self):
        """Half-spread: the cost of crossing from mid to the touch, per unit."""
        return self.spread / 2.0 if self.has_valid_quote else None

    @property
    def spread_cost_rs(self):
        cost = self.spread_cost_per_unit
        return cost * self.qty if cost is not None else None

    # --------------------------------------------------------- slippage math
    def _slippage(self, reference):
        if reference is None or reference <= 0:
            return None, None, None
        per_unit = self.sign * (self.fill_price - reference)
        return per_unit, per_unit * self.qty, per_unit / reference * 10000.0

    @property
    def slippage_vs_decision_per_unit(self):
        return self._slippage(self.decision_price)[0]

    @property
    def slippage_vs_decision_rs(self):
        return self._slippage(self.decision_price)[1]

    @property
    def slippage_vs_decision_bps(self):
        return self._slippage(self.decision_price)[2]

    @property
    def slippage_vs_mid_per_unit(self):
        return self._slippage(self.mid)[0]

    @property
    def slippage_vs_mid_rs(self):
        return self._slippage(self.mid)[1]

    @property
    def slippage_vs_mid_bps(self):
        return self._slippage(self.mid)[2]

    @property
    def implementation_shortfall_rs(self):
        """Adverse slippage vs decision price (Rs) + charges. The headline
        number: what deciding-then-filling cost versus the decision price."""
        return self.slippage_vs_decision_rs + self.charges

    @property
    def implementation_shortfall_bps(self):
        """Shortfall as bps of decision notional (decision_price x qty)."""
        return (self.implementation_shortfall_rs
                / (self.decision_price * self.qty) * 10000.0)

    @property
    def notional_rs(self):
        return self.decision_price * self.qty

    # -------------------------------------------------------------- exports
    def metrics(self):
        """All measured quantities as a plain dict (None where unmeasurable)."""
        reasons = []
        if not self.has_valid_quote:
            reasons.append("no valid two-sided quote: spread/vs-mid unknown")
        if self.estimated:
            reasons.append("fill was estimated (modelled spread), not a quoted touch")
        return {
            "symbol": self.symbol, "timestamp": self.timestamp,
            "side": self.side, "qty": self.qty,
            "decision_price": self.decision_price, "fill_price": self.fill_price,
            "bid": self.bid, "ask": self.ask, "mid": self.mid,
            "spread": self.spread, "spread_pct": self.spread_pct,
            "spread_bps": self.spread_bps,
            "spread_cost_per_unit": self.spread_cost_per_unit,
            "spread_cost_rs": self.spread_cost_rs,
            "slippage_vs_decision_per_unit": self.slippage_vs_decision_per_unit,
            "slippage_vs_decision_rs": self.slippage_vs_decision_rs,
            "slippage_vs_decision_bps": self.slippage_vs_decision_bps,
            "slippage_vs_mid_per_unit": self.slippage_vs_mid_per_unit,
            "slippage_vs_mid_rs": self.slippage_vs_mid_rs,
            "slippage_vs_mid_bps": self.slippage_vs_mid_bps,
            "charges_rs": self.charges,
            "implementation_shortfall_rs": self.implementation_shortfall_rs,
            "implementation_shortfall_bps": self.implementation_shortfall_bps,
            "notional_rs": self.notional_rs,
            "estimated": self.estimated, "reasons": reasons,
        }

    def to_journal_dict(self, existing=None):
        """Additive journal export: returns a NEW dict; ``existing`` is never
        mutated and none of its keys are overwritten. Execution fields are
        added under ``exec_*`` keys only where absent, plus the full metrics
        under ``execution_quality`` if that key is free."""
        out = dict(existing) if existing else {}
        m = self.metrics()
        flat = {
            "exec_side": m["side"], "exec_qty": m["qty"],
            "exec_decision_price": m["decision_price"],
            "exec_fill_price": m["fill_price"],
            "exec_spread_pct": m["spread_pct"],
            "exec_slippage_vs_decision_bps": m["slippage_vs_decision_bps"],
            "exec_slippage_vs_mid_bps": m["slippage_vs_mid_bps"],
            "exec_charges_rs": m["charges_rs"],
            "exec_shortfall_rs": m["implementation_shortfall_rs"],
            "exec_shortfall_bps": m["implementation_shortfall_bps"],
            "exec_estimated": m["estimated"],
        }
        for key, value in flat.items():
            out.setdefault(key, value)
        out.setdefault("execution_quality", m)
        return out

    # ----------------------------------------------------------- constructors
    @classmethod
    def from_dict(cls, row):
        """Build from a dict/object with tolerant key aliases
        (fill/fill_price, charges/charges_rs, decision_price/reference_price)."""
        getter = getattr(row, "get", None)

        def pick(*keys):
            for key in keys:
                value = getter(key) if getter is not None else getattr(row, key, None)
                if value is not None:
                    return value
            return None

        return cls(
            decision_price=pick("decision_price", "reference_price", "decision"),
            fill_price=pick("fill_price", "fill", "executed_price"),
            bid=pick("bid", "bid_price"), ask=pick("ask", "ask_price", "offer"),
            qty=pick("qty", "quantity") or 1.0,
            side=pick("side", "action") or "BUY",
            charges=pick("charges", "charges_rs", "total_charges") or 0.0,
            symbol=pick("symbol", "tradingsymbol"),
            timestamp=pick("timestamp", "time", "ts"),
            estimated=bool(pick("estimated") or False))

    @classmethod
    def from_execution_fill(cls, decision_price, fill, qty=1.0, side="BUY",
                            charges=0.0, symbol=None, timestamp=None):
        """Adapt an execution.entry_fill()/exit_fill() result dict (duck-typed;
        execution.py is not imported). Raises ValueError if it has no fill."""
        getter = getattr(fill, "get", None)
        fill_price = getter("fill_price") if getter else getattr(fill, "fill_price", None)
        if _num(fill_price) is None:
            raise ValueError("execution fill has no usable fill_price")
        pick = (lambda k: getter(k)) if getter else (lambda k: getattr(fill, k, None))
        return cls(decision_price=decision_price, fill_price=fill_price,
                   bid=pick("bid"), ask=pick("ask"),
                   qty=pick("qty") or qty, side=side, charges=charges,
                   symbol=symbol, timestamp=timestamp,
                   estimated=bool(pick("estimated")))


def _as_record(item):
    return item if isinstance(item, ExecutionRecord) else ExecutionRecord.from_dict(item)


def aggregate_report(records):
    """Aggregate fill quality over ExecutionRecords (or dicts coercible to one).

    Empty input is reported honestly: fill_count 0, means/medians None,
    totals 0.0, status "unknown" -- never a flattering zero shortfall mean.
    Medians sit beside means because one bad fill should not hide in, or
    dominate, the average."""
    recs = [_as_record(r) for r in (records or [])]
    if not recs:
        return {"status": "unknown", "fill_count": 0, "buy_count": 0,
                "sell_count": 0, "estimated_count": 0,
                "mean_shortfall_bps": None, "median_shortfall_bps": None,
                "mean_shortfall_rs": None, "median_shortfall_rs": None,
                "total_shortfall_rs": 0.0, "total_charges_rs": 0.0,
                "mean_slippage_vs_decision_bps": None,
                "median_slippage_vs_decision_bps": None,
                "mean_slippage_vs_mid_bps": None, "mean_spread_bps": None,
                "total_spread_cost_rs": None, "total_notional_rs": 0.0,
                "worst_shortfall_bps": None, "best_shortfall_bps": None,
                "reasons": ["no fills supplied; execution quality unknown"]}
    shortfall_bps = [r.implementation_shortfall_bps for r in recs]
    shortfall_rs = [r.implementation_shortfall_rs for r in recs]
    slip_bps = [r.slippage_vs_decision_bps for r in recs]
    slip_mid = [r.slippage_vs_mid_bps for r in recs
                if r.slippage_vs_mid_bps is not None]
    spread_bps = [r.spread_bps for r in recs if r.spread_bps is not None]
    spread_cost = [r.spread_cost_rs for r in recs if r.spread_cost_rs is not None]
    estimated = sum(1 for r in recs if r.estimated)
    reasons = []
    if estimated:
        reasons.append(f"{estimated}/{len(recs)} fills were estimated, not quoted")
    if len(spread_bps) < len(recs):
        reasons.append(f"spread known for {len(spread_bps)}/{len(recs)} fills")
    return {
        "status": "known", "fill_count": len(recs),
        "buy_count": sum(1 for r in recs if r.side == "BUY"),
        "sell_count": sum(1 for r in recs if r.side == "SELL"),
        "estimated_count": estimated,
        "mean_shortfall_bps": statistics.fmean(shortfall_bps),
        "median_shortfall_bps": statistics.median(shortfall_bps),
        "mean_shortfall_rs": statistics.fmean(shortfall_rs),
        "median_shortfall_rs": statistics.median(shortfall_rs),
        "total_shortfall_rs": sum(shortfall_rs),
        "total_charges_rs": sum(r.charges for r in recs),
        "mean_slippage_vs_decision_bps": statistics.fmean(slip_bps),
        "median_slippage_vs_decision_bps": statistics.median(slip_bps),
        "mean_slippage_vs_mid_bps": statistics.fmean(slip_mid) if slip_mid else None,
        "mean_spread_bps": statistics.fmean(spread_bps) if spread_bps else None,
        "total_spread_cost_rs": sum(spread_cost) if spread_cost else None,
        "total_notional_rs": sum(r.notional_rs for r in recs),
        "worst_shortfall_bps": max(shortfall_bps),
        "best_shortfall_bps": min(shortfall_bps),
        "reasons": reasons,
    }
