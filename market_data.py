"""Market-data schema, freshness gates and quality scoring (pure, deterministic).

No Streamlit, broker or network imports.  This module only describes a
measurement and judges whether it is fresh/valid enough to use; it never
fetches data and never places an order.

Fail-closed rule: a gate is PASS only when every required measurement is
present, valid and inside its freshness limit.  Anything stale or invalid
is FAIL; anything that cannot be judged (missing timestamp, unknown data
type, missing required measurement, no data at all) is UNKNOWN -- which
callers must treat as "do not trade on this", never as a pass.

Timestamps may be ``datetime`` objects, epoch seconds (int/float) or ISO
strings.  Naive datetimes are treated as UTC; pass timezone-aware values
(or epoch seconds) when the source timezone matters.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Any, Iterable, Mapping, Optional, Sequence, Tuple

# Freshness limits in seconds, by data type (the v6 constants).
QUOTE_MAX_AGE_S = 15.0
OI_MAX_AGE_S = 420.0
HEATMAP_MAX_AGE_S = 360.0

FRESHNESS_LIMITS_S = {
    "quote": QUOTE_MAX_AGE_S,
    "ltp": QUOTE_MAX_AGE_S,
    "spot": QUOTE_MAX_AGE_S,
    "futures": QUOTE_MAX_AGE_S,
    "depth": QUOTE_MAX_AGE_S,
    "oi": OI_MAX_AGE_S,
    "open_interest": OI_MAX_AGE_S,
    "option_chain": OI_MAX_AGE_S,
    "heatmap": HEATMAP_MAX_AGE_S,
    "movers": HEATMAP_MAX_AGE_S,
    "sector_heatmap": HEATMAP_MAX_AGE_S,
}

PASS, FAIL, UNKNOWN = "PASS", "FAIL", "UNKNOWN"
# Small clock skew is tolerated before a timestamp counts as "from the future".
FUTURE_TOLERANCE_S = 2.0


def to_epoch(value: Any) -> Optional[float]:
    """Epoch seconds for a datetime / epoch number / ISO string, else None."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value) if math.isfinite(float(value)) else None
    if isinstance(value, datetime):
        aware = value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)
        return aware.timestamp()
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day, tzinfo=timezone.utc).timestamp()
    if isinstance(value, str) and value.strip():
        text = value.strip().replace("Z", "+00:00")
        try:
            return to_epoch(datetime.fromisoformat(text))
        except ValueError:
            try:
                return float(text)
            except ValueError:
                return None
    return None


def _now_epoch(now: Any = None) -> float:
    epoch = to_epoch(now)
    return epoch if epoch is not None else datetime.now(timezone.utc).timestamp()


def freshness_limit_s(data_type: Optional[str]) -> Optional[float]:
    """Freshness limit (seconds) for a data type, or None if not known."""
    if not data_type:
        return None
    return FRESHNESS_LIMITS_S.get(str(data_type).strip().lower())


def age_seconds(timestamp: Any, now: Any = None) -> Optional[float]:
    """Age of ``timestamp`` at ``now`` in seconds (negative if in the future)."""
    epoch = to_epoch(timestamp)
    if epoch is None:
        return None
    return _now_epoch(now) - epoch


@dataclass(frozen=True)
class QualityReport:
    score: float                 # 0..100
    validity: str                # valid / stale / invalid / unknown
    age_s: Optional[float]
    max_age_s: Optional[float]
    reasons: Tuple[str, ...] = ()


@dataclass(frozen=True)
class GateResult:
    status: str                  # PASS / FAIL / UNKNOWN
    reasons: Tuple[str, ...] = ()
    age_s: Optional[float] = None
    max_age_s: Optional[float] = None
    score: Optional[float] = None

    @property
    def passed(self) -> bool:
        return self.status == PASS

    @property
    def blocked(self) -> bool:
        """True unless PASS -- UNKNOWN blocks exactly like FAIL (fail closed)."""
        return self.status != PASS


@dataclass(frozen=True)
class Measurement:
    """One measured value with its provenance.

    ``value`` is usually a number but may be any payload (dict/list); a
    numeric value must be finite.  ``data_type`` selects the freshness
    gate (quote / oi / heatmap / ...); see FRESHNESS_LIMITS_S.
    """
    instrument: str
    value: Any
    exchange_ts: Any = None      # when the exchange produced it
    received_ts: Any = None      # when we received it
    source: str = ""
    unit: str = ""
    session: str = ""
    expiry: Any = None           # date / datetime / ISO string, if applicable
    data_type: str = "quote"

    # -- timing ------------------------------------------------------------
    def reference_ts(self) -> Optional[float]:
        """Timestamp freshness is judged on: exchange time, else received."""
        epoch = to_epoch(self.exchange_ts)
        return epoch if epoch is not None else to_epoch(self.received_ts)

    def age_s(self, now: Any = None) -> Optional[float]:
        ref = self.reference_ts()
        return None if ref is None else _now_epoch(now) - ref

    def max_age_s(self) -> Optional[float]:
        return freshness_limit_s(self.data_type)

    # -- validity / quality --------------------------------------------------
    def _problems(self, now: Any = None) -> Tuple[list, list]:
        """(hard problems -> invalid, soft problems -> score deductions)."""
        hard, soft = [], []
        if not str(self.instrument or "").strip():
            hard.append("instrument is missing")
        if self.value is None:
            hard.append("value is missing")
        elif isinstance(self.value, bool):
            hard.append("value is a boolean, not a measurement")
        elif isinstance(self.value, (int, float)) and not math.isfinite(float(self.value)):
            hard.append("value is not finite (NaN/infinity)")
        elif isinstance(self.value, (Mapping, list, tuple)) and len(self.value) == 0:
            hard.append("value payload is empty")
        age = self.age_s(now)
        if age is not None and age < -FUTURE_TOLERANCE_S:
            hard.append(f"timestamp is {-age:.0f}s in the future")
        exch, recv = to_epoch(self.exchange_ts), to_epoch(self.received_ts)
        if exch is not None and recv is not None and recv < exch - FUTURE_TOLERANCE_S:
            soft.append("received before the exchange timestamp (clock skew?)")
        if not str(self.source or "").strip():
            soft.append("source is not recorded")
        if not str(self.unit or "").strip():
            soft.append("unit is not recorded")
        expiry_epoch = to_epoch(self.expiry)
        if expiry_epoch is not None:
            # A bare expiry date is valid through that whole day.
            grace = 86400.0 if isinstance(self.expiry, date) and not isinstance(self.expiry, datetime) else 0.0
            if _now_epoch(now) > expiry_epoch + grace:
                hard.append("instrument expiry has passed")
        return hard, soft

    def validity(self, now: Any = None) -> str:
        """'valid', 'stale', 'invalid' or 'unknown' (cannot be judged)."""
        hard, _ = self._problems(now)
        if hard:
            return "invalid"
        age, limit = self.age_s(now), self.max_age_s()
        if age is None or limit is None:
            return "unknown"
        return "stale" if age > limit else "valid"

    def is_fresh(self, now: Any = None) -> bool:
        return self.validity(now) == "valid"

    def quality(self, now: Any = None) -> QualityReport:
        """Deterministic 0-100 quality score with plain-English reasons."""
        hard, soft = self._problems(now)
        age, limit = self.age_s(now), self.max_age_s()
        reasons = list(hard) + list(soft)
        score = 100.0
        if hard:
            score = 0.0
        else:
            score -= 10.0 * sum("source" in r for r in soft)
            score -= 5.0 * sum("unit" in r for r in soft)
            score -= 15.0 * sum("received before" in r for r in soft)
            if age is None:
                score -= 50.0
                reasons.append("no usable timestamp, so freshness cannot be checked")
            elif limit is None:
                score -= 30.0
                reasons.append(f"no freshness limit is defined for data type '{self.data_type}'")
            elif age > limit:
                # Stale: decay from 40 at the limit towards 0 as it ages.
                score = min(score, max(0.0, 40.0 * limit / age)) if age > 0 else score
                reasons.append(f"stale: {age:.0f}s old, limit is {limit:.0f}s for {self.data_type}")
            else:
                # Fresh: lose up to 20 points as it approaches the limit.
                score -= 20.0 * max(0.0, age) / limit
                reasons.append(f"fresh: {age:.0f}s old, limit is {limit:.0f}s for {self.data_type}")
        return QualityReport(round(max(0.0, min(100.0, score)), 1),
                             self.validity(now), age, limit, tuple(reasons))

    def gate(self, now: Any = None, max_age_s: Optional[float] = None,
             expected_session: Optional[str] = None) -> GateResult:
        """Fail-closed PASS/FAIL/UNKNOWN for this single measurement."""
        report = self.quality(now)
        limit = float(max_age_s) if max_age_s is not None else report.max_age_s
        if expected_session and self.session and str(self.session) != str(expected_session):
            return GateResult(FAIL, (f"session '{self.session}' is not the expected "
                                     f"'{expected_session}'",), report.age_s, limit, report.score)
        if report.validity == "invalid":
            return GateResult(FAIL, report.reasons, report.age_s, limit, report.score)
        if report.age_s is None:
            return GateResult(UNKNOWN, report.reasons, None, limit, report.score)
        if limit is None:
            return GateResult(UNKNOWN, report.reasons, report.age_s, None, report.score)
        if report.age_s > limit:
            return GateResult(FAIL, report.reasons, report.age_s, limit, report.score)
        return GateResult(PASS, report.reasons, report.age_s, limit, report.score)


@dataclass(frozen=True)
class MarketSnapshot:
    """A bundle of measurements for one instrument (or one scan)."""
    instrument: str
    measurements: Tuple[Measurement, ...] = ()
    session: str = ""
    expiry: Any = None
    created_ts: Any = None

    def get(self, data_type: str) -> Optional[Measurement]:
        wanted = str(data_type).strip().lower()
        for m in self.measurements:
            if str(m.data_type).strip().lower() == wanted:
                return m
        return None

    def quality(self, now: Any = None) -> QualityReport:
        if not self.measurements:
            return QualityReport(0.0, "unknown", None, None,
                                 ("snapshot contains no measurements",))
        reports = [m.quality(now) for m in self.measurements]
        worst = min(reports, key=lambda r: r.score)
        validity = ("invalid" if any(r.validity == "invalid" for r in reports) else
                    "stale" if any(r.validity == "stale" for r in reports) else
                    "unknown" if any(r.validity == "unknown" for r in reports) else "valid")
        reasons = tuple(f"{m.data_type}: {r}" for m, rep in zip(self.measurements, reports)
                        for r in rep.reasons)
        return QualityReport(worst.score, validity, worst.age_s, worst.max_age_s, reasons)

    def gate(self, now: Any = None, required_types: Optional[Sequence[str]] = None) -> GateResult:
        return fail_closed(self.measurements, now=now, required_types=required_types)


def quality_score(measurement: Measurement, now: Any = None) -> QualityReport:
    return measurement.quality(now)


def fail_closed(measurements: Optional[Iterable[Measurement]], now: Any = None,
                required_types: Optional[Sequence[str]] = None,
                expected_session: Optional[str] = None) -> GateResult:
    """PASS only if every (required) measurement is present, valid and fresh.

    Any FAIL -> FAIL.  Otherwise any UNKNOWN / missing required type /
    empty input -> UNKNOWN.  UNKNOWN must block trading, exactly like FAIL.
    """
    items = list(measurements or [])
    if required_types:
        present = {str(m.data_type).strip().lower() for m in items}
        missing = [t for t in required_types if str(t).strip().lower() not in present]
        if missing:
            return GateResult(UNKNOWN, tuple(f"required {t} data is missing" for t in missing))
        wanted = {str(t).strip().lower() for t in required_types}
        items = [m for m in items if str(m.data_type).strip().lower() in wanted]
    if not items:
        return GateResult(UNKNOWN, ("no measurements supplied, so nothing can be verified",))
    results = [(m, m.gate(now, expected_session=expected_session)) for m in items]
    reasons = tuple(f"{m.instrument}/{m.data_type}: {r}"
                    for m, g in results for r in g.reasons)
    score = min(g.score for _, g in results if g.score is not None)
    if any(g.status == FAIL for _, g in results):
        return GateResult(FAIL, reasons, score=score)
    if any(g.status == UNKNOWN for _, g in results):
        return GateResult(UNKNOWN, reasons, score=score)
    return GateResult(PASS, reasons, score=score)


# Alias matching the wording of the v6 spec.
fail_closed_check = fail_closed
