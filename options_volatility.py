"""Options volatility readings -- pure logic, fail-closed. No Streamlit/Kite/network.

Every reading carries ``status`` ("known" / "unknown") and ``reasons``. Missing,
short, or malformed input is *unknown* with ``value=None`` -- never a default
mid-IV, never scored favourably (see ``favourable_points``: unknown earns 0).
This matches unified_strategy.score_groups() since v6, which also fails
closed on missing IV (zero volatility evidence, no naked premium); treat unknown as a
reason to stand aside, not as neutral evidence.

Units: IV / realised vol are in percent points (14.0 means 14%) throughout.
Chain rows may be dicts, objects, pandas Series, an iterable of those, or a
DataFrame (duck-typed via ``to_dict("records")``; pandas is not imported).
Recognised row keys follow option_chain.py / execution.py conventions:
``type``/``option_type`` in {CE, PE}, ``strike``/``strike_price``,
``iv_pct`` (percent) or ``iv`` (percent, or decimal <= 2.0 which is scaled x100),
``theta_per_day``/``theta``, ``gamma``, ``dte``/``days_to_expiry``, ``expiry``,
and optional signed ``qty``/``quantity``/``position_qty`` for Greek exposure.
Nothing here is financial advice; a known reading is context, not edge.
"""
import math
from dataclasses import dataclass, field

KNOWN = "known"
UNKNOWN = "unknown"
MIN_IV_HISTORY = 20        # below this, percentile/rank are unknown, not noisy
MAX_PLAUSIBLE_IV_PCT = 500.0


@dataclass
class VolatilityReading:
    """One volatility measurement. ``value`` is None iff status is unknown."""
    name: str
    value: float = None
    status: str = UNKNOWN
    reasons: list = field(default_factory=list)
    details: dict = field(default_factory=dict)

    def __post_init__(self):
        if self.status not in (KNOWN, UNKNOWN):
            raise ValueError("status must be 'known' or 'unknown'")
        if self.status == UNKNOWN:
            self.value = None          # fail-closed: unknown carries no number

    @property
    def is_known(self):
        return self.status == KNOWN and self.value is not None

    def __getitem__(self, key):        # dict-style access for panel/journal code
        return self.to_dict()[key]

    def get(self, key, default=None):
        return self.to_dict().get(key, default)

    def to_dict(self):
        return {"name": self.name, "value": self.value, "status": self.status,
                "reasons": list(self.reasons), "details": dict(self.details)}


def favourable_points(reading, max_points):
    """Points a reading may contribute to a score: full only if known.

    Unknown never scores favourably -- it earns exactly 0, so a caller summing
    favourable points cannot be flattered by missing IV history or Greeks.
    """
    known = reading.is_known if isinstance(reading, VolatilityReading) \
        else (isinstance(reading, dict) and reading.get("status") == KNOWN
              and reading.get("value") is not None)
    return float(max_points) if known else 0.0


# ------------------------------------------------------------------ helpers
def _num(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def _clean_series(history):
    """Finite positive IVs from a list/tuple/Series/array-like, order preserved."""
    if history is None:
        return []
    values = getattr(history, "tolist", None)
    raw = values() if callable(values) else list(history) \
        if not isinstance(history, (str, bytes)) else []
    return [v for v in (_num(x) for x in raw)
            if v is not None and 0 < v <= MAX_PLAUSIBLE_IV_PCT]


def _rows(chain):
    if chain is None:
        return []
    to_dict = getattr(chain, "to_dict", None)
    if callable(to_dict):                      # DataFrame
        try:
            return list(to_dict("records"))
        except Exception:
            return []
    if isinstance(chain, dict):
        return [chain]
    try:
        return list(chain)
    except TypeError:
        return [chain]


def _get(row, keys):
    getter = getattr(row, "get", None)
    for key in keys:
        try:
            value = getter(key) if getter is not None else getattr(row, key, None)
        except Exception:
            value = None
        if value is not None:
            return value
    return None


def _row_iv_pct(row):
    iv_pct = _num(_get(row, ("iv_pct", "iv_percent")))
    if iv_pct is not None:
        iv = iv_pct
    else:
        iv = _num(_get(row, ("iv", "implied_volatility")))
        if iv is not None and iv <= 2.0:       # decimal convention, e.g. 0.14
            iv *= 100.0
    return iv if iv is not None and 0 < iv <= MAX_PLAUSIBLE_IV_PCT else None


def _row_type(row):
    raw = _get(row, ("type", "option_type", "instrument_type"))
    text = str(raw).strip().upper() if raw is not None else ""
    return {"CE": "CE", "CALL": "CE", "C": "CE",
            "PE": "PE", "PUT": "PE", "P": "PE"}.get(text)


def _spot_from(rows, spot):
    spot = _num(spot)
    if spot is not None and spot > 0:
        return spot
    for row in rows:
        spot = _num(_get(row, ("spot", "underlying_price", "underlying", "index_price")))
        if spot is not None and spot > 0:
            return spot
    return None


def _unknown(name, reason, **details):
    return VolatilityReading(name, None, UNKNOWN, [reason], details)


# ------------------------------------------------------- percentile / rank
def iv_percentile(current_iv, history, min_history=MIN_IV_HISTORY):
    """% of historical IVs below ``current_iv`` (ties count half), 0..100.

    Unknown when current IV is missing/implausible or fewer than
    ``min_history`` usable history points exist -- a percentile from 5 points
    is noise dressed as a statistic.
    """
    cur = _num(current_iv)
    hist = _clean_series(history)
    if cur is None or not (0 < cur <= MAX_PLAUSIBLE_IV_PCT):
        return _unknown("iv_percentile", "current IV missing or implausible",
                        n_history=len(hist))
    if len(hist) < min_history:
        return _unknown("iv_percentile",
                        f"only {len(hist)} usable IV history points "
                        f"(< {min_history} required); percentile unknown",
                        n_history=len(hist), min_history=min_history)
    below = sum(1 for h in hist if h < cur)
    ties = sum(1 for h in hist if h == cur)
    value = round((below + 0.5 * ties) / len(hist) * 100.0, 2)
    return VolatilityReading(
        "iv_percentile", value, KNOWN,
        [f"current IV {cur:g} sits above {below}/{len(hist)} historical readings"],
        {"current_iv": cur, "n_history": len(hist),
         "history_min": min(hist), "history_max": max(hist)})


def iv_rank(current_iv, history, min_history=MIN_IV_HISTORY):
    """(current - min) / (max - min) * 100 over history, 0..100 (can exceed
    100 / go below 0 when current IV is outside the historical range).
    Unknown on short history or a flat (zero-range) history."""
    cur = _num(current_iv)
    hist = _clean_series(history)
    if cur is None or not (0 < cur <= MAX_PLAUSIBLE_IV_PCT):
        return _unknown("iv_rank", "current IV missing or implausible",
                        n_history=len(hist))
    if len(hist) < min_history:
        return _unknown("iv_rank",
                        f"only {len(hist)} usable IV history points "
                        f"(< {min_history} required); rank unknown",
                        n_history=len(hist), min_history=min_history)
    lo, hi = min(hist), max(hist)
    if hi <= lo:
        return _unknown("iv_rank", "IV history has zero range; rank undefined",
                        n_history=len(hist), history_min=lo, history_max=hi)
    value = round((cur - lo) / (hi - lo) * 100.0, 2)
    return VolatilityReading(
        "iv_rank", value, KNOWN,
        [f"current IV {cur:g} within historical range {lo:g}-{hi:g}"],
        {"current_iv": cur, "n_history": len(hist),
         "history_min": lo, "history_max": hi})


def iv_percentile_and_rank(current_iv, history, min_history=MIN_IV_HISTORY):
    """{"iv_percentile": reading, "iv_rank": reading} from the same history."""
    return {"iv_percentile": iv_percentile(current_iv, history, min_history),
            "iv_rank": iv_rank(current_iv, history, min_history)}


# --------------------------------------------------------------------- skew
def skew_from_chain(chain, spot=None, target_otm_pct=2.0):
    """OTM put IV minus OTM call IV (vol points), strikes nearest to
    ``spot * (1 -/+ target_otm_pct/100)``. Positive = downside puts bid up
    (the usual equity-index shape); it is context/veto input, not a signal.
    Unknown without a spot, or without a usable OTM IV on either side."""
    rows = _rows(chain)
    spot = _spot_from(rows, spot)
    if spot is None:
        return _unknown("iv_skew", "no spot supplied or on chain rows; "
                                   "OTM strikes cannot be identified")
    target_put = spot * (1.0 - target_otm_pct / 100.0)
    target_call = spot * (1.0 + target_otm_pct / 100.0)
    best = {"PE": None, "CE": None}            # (distance, strike, iv)
    for row in rows:
        otype, strike, iv = _row_type(row), _num(_get(row, ("strike", "strike_price"))), \
            _row_iv_pct(row)
        if otype is None or strike is None or iv is None:
            continue
        if otype == "PE" and strike < spot:
            cand = (abs(strike - target_put), strike, iv)
        elif otype == "CE" and strike > spot:
            cand = (abs(strike - target_call), strike, iv)
        else:
            continue                            # ITM/ATM rows are not skew legs
        if best[otype] is None or cand[0] < best[otype][0]:
            best[otype] = cand
    if best["PE"] is None or best["CE"] is None:
        missing = "put" if best["PE"] is None else "call"
        return _unknown("iv_skew", f"no usable OTM {missing} IV in chain",
                        spot=spot, target_otm_pct=target_otm_pct)
    _, put_strike, put_iv = best["PE"]
    _, call_strike, call_iv = best["CE"]
    value = round(put_iv - call_iv, 4)
    return VolatilityReading(
        "iv_skew", value, KNOWN,
        [f"OTM put IV {put_iv:g} (strike {put_strike:g}) - OTM call IV "
         f"{call_iv:g} (strike {call_strike:g}) = {value:+g} vol points"],
        {"spot": spot, "target_otm_pct": target_otm_pct,
         "put_strike": put_strike, "put_iv": put_iv,
         "call_strike": call_strike, "call_iv": call_iv})


# ----------------------------------------------------------- term structure
def _atm_iv(rows, spot):
    """Mean IV of CE/PE rows at the strike nearest spot; None if unusable."""
    by_strike = {}
    for row in rows:
        strike, iv = _num(_get(row, ("strike", "strike_price"))), _row_iv_pct(row)
        if strike is not None and iv is not None:
            by_strike.setdefault(strike, []).append(iv)
    if not by_strike or spot is None:
        return None, None
    atm = min(by_strike, key=lambda s: abs(s - spot))
    ivs = by_strike[atm]
    return sum(ivs) / len(ivs), atm


def term_structure(near_iv=None, far_iv=None, near_dte=None, far_dte=None,
                   chain=None, spot=None):
    """Far IV minus near IV (vol points). Pass IVs directly, or a ``chain``
    spanning >= 2 expiries (grouped by ``dte`` else ``expiry``; ATM IV each).
    Positive = contango (normal), negative = backwardation (near-term stress).
    Unknown if either leg is missing or the far leg is not actually farther."""
    details = {}
    if chain is not None and (_num(near_iv) is None or _num(far_iv) is None):
        # Explicit near/far IVs win; the chain only fills in missing legs.
        rows = _rows(chain)
        spot = _spot_from(rows, spot)
        groups = {}
        for row in rows:
            key = _num(_get(row, ("dte", "days_to_expiry", "dte_days")))
            if key is None:
                expiry = _get(row, ("expiry", "expiry_date"))
                key = str(expiry) if expiry is not None else None
            if key is not None:
                groups.setdefault(key, []).append(row)
        if len(groups) < 2:
            return _unknown("iv_term_structure",
                            "chain spans fewer than 2 expiries; term structure unknown")
        keys = sorted(groups, key=lambda k: (isinstance(k, str), k))
        near_iv, near_atm = _atm_iv(groups[keys[0]], spot)
        far_iv, far_atm = _atm_iv(groups[keys[-1]], spot)
        near_dte = keys[0] if isinstance(keys[0], float) else near_dte
        far_dte = keys[-1] if isinstance(keys[-1], float) else far_dte
        details.update({"near_expiry": keys[0], "far_expiry": keys[-1],
                        "near_atm_strike": near_atm, "far_atm_strike": far_atm})
    near, far = _num(near_iv), _num(far_iv)
    if near is None or far is None or near <= 0 or far <= 0:
        return _unknown("iv_term_structure",
                        "near and/or far IV missing or non-positive", **details)
    nd, fd = _num(near_dte), _num(far_dte)
    if nd is not None and fd is not None and fd <= nd:
        return _unknown("iv_term_structure",
                        f"far DTE {fd:g} is not beyond near DTE {nd:g}", **details)
    value = round(far - near, 4)
    shape = "contango" if value > 0.25 else "backwardation" if value < -0.25 else "flat"
    details.update({"near_iv": near, "far_iv": far, "near_dte": nd, "far_dte": fd,
                    "shape": shape,
                    "slope_per_day": (round(value / (fd - nd), 4)
                                      if nd is not None and fd is not None and fd > nd
                                      else None)})
    return VolatilityReading(
        "iv_term_structure", value, KNOWN,
        [f"far IV {far:g} - near IV {near:g} = {value:+g} vol points ({shape})"],
        details)


# ------------------------------------------------------- IV vs realised vol
def iv_realised_spread(iv_pct, realised_vol_pct):
    """IV minus realised vol, both in percent points. Positive = options price
    more movement than has recently occurred (premium rich vs realised);
    negative = premium cheap vs realised. Neither alone is an edge: realised
    is backward-looking and IV embeds event risk. Unknown if either is absent."""
    iv, rv = _num(iv_pct), _num(realised_vol_pct)
    if iv is None or rv is None or iv <= 0 or rv < 0:
        return _unknown("iv_minus_realised",
                        "IV and/or realised vol missing or implausible",
                        iv_pct=iv, realised_vol_pct=rv)
    value = round(iv - rv, 4)
    return VolatilityReading(
        "iv_minus_realised", value, KNOWN,
        [f"IV {iv:g}% - realised {rv:g}% = {value:+g} vol points"],
        {"iv_pct": iv, "realised_vol_pct": rv,
         "ratio": round(iv / rv, 4) if rv > 0 else None})


# ------------------------------------------------------------- Greek summary
def greek_exposure(chain):
    """Theta/gamma summary from chain Greeks, if present.

    If rows carry a signed quantity (``qty``/``quantity``/``position_qty``;
    negative = short), exposure is position-weighted: ``value`` is total theta
    in Rs/day (theta_per_day x qty) and details carry total gamma. Without
    quantities there is no position to expose, so the summary is explicitly
    *unweighted chain context* (median theta/gamma across rows with Greeks)
    and must not be read as portfolio exposure. Unknown when no row carries
    theta or gamma at all."""
    rows = _rows(chain)
    thetas, gammas = [], []
    weighted_theta = weighted_gamma = 0.0
    n_weighted = 0
    for row in rows:
        theta = _num(_get(row, ("theta_per_day", "theta")))
        gamma = _num(_get(row, ("gamma",)))
        qty = _num(_get(row, ("position_qty", "signed_qty", "qty", "quantity")))
        if theta is not None:
            thetas.append(theta)
        if gamma is not None:
            gammas.append(gamma)
        if qty is not None and qty != 0 and (theta is not None or gamma is not None):
            n_weighted += 1
            weighted_theta += (theta or 0.0) * qty
            weighted_gamma += (gamma or 0.0) * qty
    if not thetas and not gammas:
        return _unknown("greek_exposure",
                        "no theta/gamma on any chain row; exposure unknown",
                        n_rows=len(rows))

    def _median(xs):
        xs = sorted(xs)
        mid = len(xs) // 2
        return xs[mid] if len(xs) % 2 else (xs[mid - 1] + xs[mid]) / 2.0

    if n_weighted:
        return VolatilityReading(
            "greek_exposure", round(weighted_theta, 4), KNOWN,
            [f"position-weighted theta {weighted_theta:+.2f} Rs/day, "
             f"gamma {weighted_gamma:+.6f} over {n_weighted} leg(s)"],
            {"mode": "position_weighted", "total_theta_per_day": round(weighted_theta, 4),
             "total_gamma": round(weighted_gamma, 8), "n_legs": n_weighted,
             "n_theta_rows": len(thetas), "n_gamma_rows": len(gammas)})
    med_theta = _median(thetas) if thetas else None
    med_gamma = _median(gammas) if gammas else None
    return VolatilityReading(
        "greek_exposure", med_theta, KNOWN,
        ["no position quantities on rows: unweighted chain medians only, "
         "NOT portfolio exposure"],
        {"mode": "chain_unweighted", "median_theta_per_day": med_theta,
         "median_gamma": med_gamma, "n_theta_rows": len(thetas),
         "n_gamma_rows": len(gammas)})


# ------------------------------------------------------------------ snapshot
def volatility_snapshot(current_iv=None, iv_history=None, chain=None, spot=None,
                        realised_vol_pct=None, near_iv=None, far_iv=None,
                        near_dte=None, far_dte=None,
                        min_history=MIN_IV_HISTORY, target_otm_pct=2.0):
    """All readings in one dict, plus fail-closed bookkeeping.

    Returns {reading_name: VolatilityReading, ..., "known": [...],
    "unknown": [...], "all_known": bool}. ``all_known`` is the only state in
    which volatility evidence may be scored favourably as a whole."""
    readings = {}
    readings.update(iv_percentile_and_rank(current_iv, iv_history, min_history))
    readings["iv_skew"] = skew_from_chain(chain, spot, target_otm_pct)
    readings["iv_term_structure"] = term_structure(
        near_iv, far_iv, near_dte, far_dte, chain=chain, spot=spot)
    readings["iv_minus_realised"] = iv_realised_spread(current_iv, realised_vol_pct)
    readings["greek_exposure"] = greek_exposure(chain)
    known = [k for k, r in readings.items() if r.is_known]
    unknown = [k for k, r in readings.items() if not r.is_known]
    return dict(readings, known=known, unknown=unknown,
                all_known=not unknown)
