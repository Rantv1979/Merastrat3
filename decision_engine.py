"""Seven-layer decision engine -- pure logic, fail-closed. No Streamlit/Kite/network.

Layers, in order: regime, location_auction, participation, options_intel,
setup_validation, execution_quality, risk_audit. Each yields a LayerResult
with state PASS / FAIL / UNKNOWN, evidence, and reasons.

Final action is TRADE only when ALL of these hold:
  * no layer FAILs,
  * no *critical* layer is UNKNOWN (critical = regime, location_auction,
    setup_validation, execution_quality, risk_audit; participation and
    options_intel are context/veto layers -- research so far says OI/vol
    context must not manufacture a trade, so their absence cannot block one
    either, but an explicit FAIL from them still blocks),
  * the evidence score reaches the threshold, and
  * a supplied unified_strategy Decision (duck-typed, never imported) is
    itself TRADE -- its vetoes are never overridden here.

Otherwise NO-TRADE, with the blockers named. UNKNOWN always scores 0:
missing evidence is never favourable evidence. The score is an evidence
score out of 100 and is NOT a probability of success; use calibration() on
historical decisions to learn what a score bucket actually did.
"""
import math
from dataclasses import dataclass, field

PASS, FAIL, UNKNOWN = "PASS", "FAIL", "UNKNOWN"
LAYERS = ("regime", "location_auction", "participation", "options_intel",
          "setup_validation", "execution_quality", "risk_audit")
CRITICAL_LAYERS = frozenset({"regime", "location_auction", "setup_validation",
                             "execution_quality", "risk_audit"})
LAYER_WEIGHTS = {"regime": 20.0, "location_auction": 15.0, "participation": 10.0,
                 "options_intel": 10.0, "setup_validation": 20.0,
                 "execution_quality": 10.0, "risk_audit": 15.0}   # sums to 100
DEFAULT_SCORE_THRESHOLD = 60.0     # matches unified_strategy.SCORE_THRESHOLD
SCORE_LABEL = "evidence score /100 (NOT a probability)"

# Thresholds mirrored from unified_strategy.py so the layers cannot quietly
# disagree with the router they audit.
MAX_SPREAD_PCT = 1.5
MIN_DISTANCE_TO_WALL_PCT = 0.15
IVP_EXTREME = 85.0
DAILY_STOP_R = -2.0
MAX_OPEN_TOTAL = 2
MAX_SHORTFALL_BPS = 100.0          # mean implementation shortfall ceiling


@dataclass
class LayerResult:
    """One layer's verdict. ``score`` is points earned of ``max_score``;
    UNKNOWN and FAIL always earn 0 (enforced in __post_init__)."""
    layer: str
    state: str = UNKNOWN
    evidence: dict = field(default_factory=dict)
    reasons: list = field(default_factory=list)
    score: float = 0.0
    max_score: float = None
    critical: bool = None

    def __post_init__(self):
        if self.layer not in LAYERS:
            raise ValueError(f"unknown layer {self.layer!r}; expected one of {LAYERS}")
        self.state = str(self.state).strip().upper()
        if self.state not in (PASS, FAIL, UNKNOWN):
            raise ValueError(f"state must be PASS/FAIL/UNKNOWN, got {self.state!r}")
        if self.max_score is None:
            self.max_score = LAYER_WEIGHTS[self.layer]
        if self.critical is None:
            self.critical = self.layer in CRITICAL_LAYERS
        self.score = float(self.score or 0.0)
        if self.state != PASS:
            self.score = 0.0                      # fail-closed scoring
        self.score = max(0.0, min(self.score, float(self.max_score)))

    @property
    def is_blocker(self):
        return self.state == FAIL or (self.state == UNKNOWN and self.critical)

    def to_dict(self):
        return {"layer": self.layer, "state": self.state,
                "critical": self.critical, "score": round(self.score, 2),
                "max_score": self.max_score, "evidence": dict(self.evidence),
                "reasons": list(self.reasons)}


@dataclass
class EngineDecision:
    """Final verdict. ``action`` is "TRADE" or "NO-TRADE"."""
    action: str
    layers: tuple
    score: float
    score_threshold: float = DEFAULT_SCORE_THRESHOLD
    blockers: list = field(default_factory=list)
    reasons: list = field(default_factory=list)
    unified_action: str = None
    unified_regime: str = None
    unified_setup: str = None
    unified_score: float = None
    score_label: str = SCORE_LABEL

    @property
    def is_trade(self):
        return self.action == "TRADE"

    def layer(self, name):
        for result in self.layers:
            if result.layer == name:
                return result
        raise KeyError(name)

    def to_dict(self):
        return {"action": self.action, "score": round(self.score, 2),
                "score_label": self.score_label,
                "score_threshold": self.score_threshold,
                "blockers": list(self.blockers), "reasons": list(self.reasons),
                "unified_action": self.unified_action,
                "unified_regime": self.unified_regime,
                "unified_setup": self.unified_setup,
                "unified_score": self.unified_score,
                "layers": [r.to_dict() for r in self.layers]}


# ------------------------------------------------------------------ helpers
def _num(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def _get(obj, *keys):
    if obj is None:
        return None
    getter = getattr(obj, "get", None)
    for key in keys:
        try:
            value = getter(key) if getter is not None else getattr(obj, key, None)
        except Exception:
            value = None
        if value is not None:
            return value
    return None


def _evidence(obj):
    if isinstance(obj, dict):
        return {k: v for k, v in obj.items()
                if isinstance(v, (int, float, str, bool)) or v is None}
    return {}


def _explicit_state(obj):
    """PASS/FAIL/UNKNOWN if the input states one outright, else None."""
    if isinstance(obj, bool):
        return PASS if obj else FAIL
    if isinstance(obj, str):
        text = obj.strip().upper().replace("-", "_").replace(" ", "_")
        if text in (PASS, "OK", "TRUE", "YES", "TRADE"):
            return PASS
        if text in (FAIL, "VETO", "FALSE", "NO", "NO_TRADE", "BLOCKED"):
            return FAIL
        if text in (UNKNOWN, "NO_DATA", "MISSING", ""):
            return UNKNOWN
        return None
    state = _get(obj, "state", "status", "verdict")
    if isinstance(state, str):
        return _explicit_state(state)
    for key in ("passed", "pass_", "ok", "valid", "acceptable"):
        value = _get(obj, key)
        if isinstance(value, bool):
            return PASS if value else FAIL
    vetoes = _get(obj, "vetoes", "veto")
    if isinstance(vetoes, (list, tuple)) and len(vetoes):
        return FAIL
    if isinstance(vetoes, str) and vetoes.strip():
        return FAIL
    return None


def _input_score(obj, layer):
    """Points for a PASS: explicit 0..100 score/strength scaled to the layer
    weight when supplied, else full weight. Never called for FAIL/UNKNOWN."""
    weight = LAYER_WEIGHTS[layer]
    score = _num(_get(obj, "score", "evidence_score"))
    if score is not None:
        return weight * max(0.0, min(score, 100.0)) / 100.0
    strength = _num(_get(obj, "strength", "signal_strength"))
    if strength is not None:
        return weight * max(0.0, min(strength, 1.0))
    return weight


def _result(layer, state, obj, reasons):
    score = _input_score(obj, layer) if state == PASS else 0.0
    extra = _get(obj, "reasons", "reason")
    merged = list(reasons)
    if isinstance(extra, (list, tuple)):
        merged += [str(r) for r in extra]
    elif isinstance(extra, str) and extra:
        merged.append(extra)
    vetoes = _get(obj, "vetoes")
    if isinstance(vetoes, (list, tuple)):
        merged += [f"veto: {v}" for v in vetoes]
    return LayerResult(layer, state, _evidence(obj), merged, score)


def _direction(obj, unified):
    d = _num(_get(obj, "direction"))
    if d is None:
        d = _num(_get(unified, "direction"))
    return 1 if d and d > 0 else -1 if d and d < 0 else 0


# ------------------------------------------------------------ layer checks
def _check_regime(obj, unified):
    if obj is None and unified is not None:
        regime = _get(unified, "regime")
        if regime:
            obj = {"regime": regime}
    if obj is None:
        return _result("regime", UNKNOWN, obj, ["no regime input supplied"])
    explicit = _explicit_state(obj) if not isinstance(obj, str) else None
    if explicit in (FAIL, UNKNOWN):      # a veto/unknown never yields to a name
        return _result("regime", explicit, obj, [f"regime input states {explicit}"])
    regime = _get(obj, "regime", "name") if not isinstance(obj, str) else obj
    if isinstance(regime, str) and regime.strip():
        name = regime.strip().upper().replace("-", "_").replace(" ", "_")
        if name in ("NO_TRADE", "NONE", "CONFLICT"):
            return _result("regime", FAIL, obj,
                           [f"regime is {name}: no clean regime, stand aside"])
        if name == UNKNOWN:
            return _result("regime", UNKNOWN, obj, ["regime reported unknown"])
        return _result("regime", PASS, obj, [f"regime classified {name}"])
    state = _explicit_state(obj)
    if state is not None:
        return _result("regime", state, obj, [f"regime input states {state}"])
    return _result("regime", UNKNOWN, obj, ["regime input carries no regime/state"])


def _check_location(obj, unified):
    if obj is None:
        return _result("location_auction", UNKNOWN, obj,
                       ["no location/auction input supplied"])
    state = _explicit_state(obj)
    if state is not None:
        return _result("location_auction", state, obj,
                       [f"location/auction input states {state}"])
    dist = _num(_get(obj, "distance_to_wall_pct", "distance_to_level_pct"))
    if dist is not None and dist < MIN_DISTANCE_TO_WALL_PCT:
        return _result("location_auction", FAIL, obj,
                       [f"wall/level only {dist:.2f}% away "
                        f"(< {MIN_DISTANCE_TO_WALL_PCT}%): little room to target"])
    accepted = _get(obj, "auction_accepted", "acceptance", "value_accepted")
    if isinstance(accepted, bool):
        return _result("location_auction", PASS if accepted else FAIL, obj,
                       ["auction acceptance confirmed" if accepted
                        else "price not accepted at this location"])
    if dist is not None:
        return _result("location_auction", PASS, obj,
                       [f"room to wall/level {dist:.2f}%"])
    loc = _num(_get(obj, "location_score", "score"))
    if loc is not None:
        return _result("location_auction", PASS if loc >= 50 else FAIL, obj,
                       [f"location score {loc:g}/100"])
    return _result("location_auction", UNKNOWN, obj,
                   ["location input has no distance/acceptance/score"])


def _check_participation(obj, unified):
    if obj is None:
        return _result("participation", UNKNOWN, obj,
                       ["no participation input supplied"])
    state = _explicit_state(obj)
    if state is not None:
        return _result("participation", state, obj,
                       [f"participation input states {state}"])
    rvol = _num(_get(obj, "relative_volume", "volume_ratio", "rvol"))
    if rvol is not None:
        if rvol >= 1.0:
            return _result("participation", PASS, obj,
                           [f"relative volume {rvol:.2f}x supports participation"])
        if rvol < 0.7:
            return _result("participation", FAIL, obj,
                           [f"relative volume {rvol:.2f}x: participation too thin"])
        return _result("participation", UNKNOWN, obj,
                       [f"relative volume {rvol:.2f}x is inconclusive"])
    breadth = _num(_get(obj, "breadth_pct_long", "breadth_pct"))
    direction = _direction(obj, unified)
    if breadth is not None and direction:
        aligned = (breadth - 50.0) * direction
        if aligned >= 8:
            return _result("participation", PASS, obj,
                           [f"breadth {breadth:.0f}% long aligns with direction"])
        if aligned <= -8:
            return _result("participation", FAIL, obj,
                           [f"breadth {breadth:.0f}% long opposes direction"])
        return _result("participation", UNKNOWN, obj,
                       [f"breadth {breadth:.0f}% long is balanced/inconclusive"])
    return _result("participation", UNKNOWN, obj,
                   ["participation input has no relative volume or aligned breadth"])


def _check_options_intel(obj, unified):
    if obj is None:
        return _result("options_intel", UNKNOWN, obj,
                       ["no options-intel input supplied (context layer)"])
    state = _explicit_state(obj)
    if state is not None:
        return _result("options_intel", state, obj,
                       [f"options-intel input states {state}"])
    ivp = _num(_get(obj, "iv_percentile", "ivp"))
    if ivp is not None and ivp >= IVP_EXTREME:
        return _result("options_intel", FAIL, obj,
                       [f"IV percentile {ivp:.0f} extreme (>= {IVP_EXTREME:g})"])
    oi_bias = _num(_get(obj, "oi_bias"))
    direction = _direction(obj, unified)
    if oi_bias is not None and direction:
        if oi_bias * direction <= -0.5:
            return _result("options_intel", FAIL, obj,
                           ["OI bias strongly opposes direction (veto context)"])
        return _result("options_intel", PASS, obj,
                       ["OI/IV context does not oppose the trade"])
    if ivp is not None:
        return _result("options_intel", PASS, obj,
                       [f"IV percentile {ivp:.0f} not extreme"])
    return _result("options_intel", UNKNOWN, obj,
                   ["options-intel input has no IV percentile or OI bias"])


def _check_setup(obj, unified):
    if obj is None and unified is not None:
        setup = _get(unified, "setup")
        if setup:
            obj = {"setup": setup, "score": _get(unified, "score")}
    if obj is None:
        return _result("setup_validation", UNKNOWN, obj,
                       ["no setup-validation input supplied"])
    state = _explicit_state(obj)
    if state is not None:
        return _result("setup_validation", state, obj,
                       [f"setup input states {state}"])
    breakeven = _num(_get(obj, "breakeven_move_pct"))
    expected = _num(_get(obj, "expected_move_pct"))
    friction = _num(_get(obj, "friction_pct")) or 0.0
    if breakeven is not None and expected is not None:
        need = breakeven + 2 * friction
        if expected < need:
            return _result("setup_validation", FAIL, obj,
                           [f"expected move {expected:.2f}% < breakeven + 2x "
                            f"friction ({need:.2f}%)"])
        return _result("setup_validation", PASS, obj,
                       [f"expected move {expected:.2f}% covers breakeven + "
                        f"2x friction ({need:.2f}%)"])
    setup = _get(obj, "setup", "setup_name")
    strength = _num(_get(obj, "strength", "signal_strength"))
    score = _num(_get(obj, "score"))
    if setup and (strength is None or strength > 0) and \
            (score is None or score >= DEFAULT_SCORE_THRESHOLD):
        return _result("setup_validation", PASS, obj,
                       [f"setup {setup} present and not contradicted"])
    if setup and score is not None and score < DEFAULT_SCORE_THRESHOLD:
        return _result("setup_validation", FAIL, obj,
                       [f"setup score {score:.0f} below {DEFAULT_SCORE_THRESHOLD:.0f}"])
    return _result("setup_validation", UNKNOWN, obj,
                   ["setup input has no setup/economics to validate"])


def _check_execution(obj, unified):
    if obj is None:
        return _result("execution_quality", UNKNOWN, obj,
                       ["no execution-quality input supplied"])
    state = _explicit_state(obj)
    if state is not None:
        return _result("execution_quality", state, obj,
                       [f"execution input states {state}"])
    spread = _num(_get(obj, "spread_pct", "mean_spread_pct"))
    if spread is not None and spread > MAX_SPREAD_PCT:
        return _result("execution_quality", FAIL, obj,
                       [f"spread {spread:.2f}% exceeds {MAX_SPREAD_PCT}% limit"])
    shortfall = _num(_get(obj, "mean_shortfall_bps", "shortfall_bps",
                          "implementation_shortfall_bps", "exec_shortfall_bps"))
    if shortfall is not None and shortfall > MAX_SHORTFALL_BPS:
        return _result("execution_quality", FAIL, obj,
                       [f"mean shortfall {shortfall:.0f} bps exceeds "
                        f"{MAX_SHORTFALL_BPS:.0f} bps ceiling"])
    if spread is not None or shortfall is not None:
        bits = []
        if spread is not None:
            bits.append(f"spread {spread:.2f}% within limit")
        if shortfall is not None:
            bits.append(f"shortfall {shortfall:.0f} bps within ceiling")
        return _result("execution_quality", PASS, obj, bits)
    return _result("execution_quality", UNKNOWN, obj,
                   ["execution input has no spread or shortfall measurement"])


def _check_risk(obj, unified):
    if obj is None and unified is not None:
        plan = _get(unified, "risk_plan")
        if isinstance(plan, dict) and plan:
            obj = plan
    if obj is None:
        return _result("risk_audit", UNKNOWN, obj, ["no risk-audit input supplied"])
    state = _explicit_state(obj)
    if state is not None:
        return _result("risk_audit", state, obj, [f"risk input states {state}"])
    daily_r = _num(_get(obj, "daily_realised_r", "daily_realized_r", "daily_r"))
    if daily_r is not None and daily_r <= DAILY_STOP_R:
        return _result("risk_audit", FAIL, obj,
                       [f"daily loss stop hit ({daily_r:.1f}R <= {DAILY_STOP_R:g}R)"])
    lots = _num(_get(obj, "lots", "lot_count"))
    if lots is not None and lots <= 0:
        return _result("risk_audit", FAIL, obj,
                       ["risk budget buys 0 lots at this max loss per lot"])
    open_n = _num(_get(obj, "open_positions", "open_count"))
    if open_n is None:
        open_idx = _get(obj, "open_indices")
        open_n = len(open_idx) if isinstance(open_idx, (list, tuple)) else None
    if open_n is not None and open_n >= MAX_OPEN_TOTAL:
        return _result("risk_audit", FAIL, obj,
                       [f"already {int(open_n)} open positions (max {MAX_OPEN_TOTAL})"])
    if daily_r is not None or lots is not None or open_n is not None:
        return _result("risk_audit", PASS, obj,
                       ["daily stop, lot sizing, and open-position limits respected"])
    risk_pct = _num(_get(obj, "risk_per_trade_pct", "risk_pct"))
    if risk_pct is not None and 0 < risk_pct <= 1.0:
        return _result("risk_audit", PASS, obj,
                       [f"risk per trade {risk_pct:g}% of capital within audit bound"])
    return _result("risk_audit", UNKNOWN, obj,
                   ["risk input has no daily-R/lots/open-position evidence"])


_CHECKS = {"regime": _check_regime, "location_auction": _check_location,
           "participation": _check_participation,
           "options_intel": _check_options_intel,
           "setup_validation": _check_setup,
           "execution_quality": _check_execution, "risk_audit": _check_risk}


# ------------------------------------------------------------------ evaluate
def evaluate(regime=None, location_auction=None, participation=None,
             options_intel=None, setup_validation=None, execution_quality=None,
             risk_audit=None, unified_decision=None,
             score_threshold=DEFAULT_SCORE_THRESHOLD):
    """Evaluate the seven layers. Each layer input may be None (UNKNOWN),
    a bool, a state string, a plain dict/object with the fields the layer
    check understands (see module docstring / check functions), or a ready
    LayerResult. ``unified_decision`` is an optional duck-typed
    unified_strategy.Decision (action/regime/setup/score/vetoes/risk_plan):
    it can seed regime/setup/risk evidence, and a non-TRADE unified action
    blocks the final TRADE outright."""
    inputs = {"regime": regime, "location_auction": location_auction,
              "participation": participation, "options_intel": options_intel,
              "setup_validation": setup_validation,
              "execution_quality": execution_quality, "risk_audit": risk_audit}
    layers = []
    for name in LAYERS:
        obj = inputs[name]
        if isinstance(obj, LayerResult):
            if obj.layer != name:
                raise ValueError(f"LayerResult for {obj.layer!r} passed as {name!r}")
            layers.append(obj)
        else:
            layers.append(_CHECKS[name](obj, unified_decision))
    score = round(sum(r.score for r in layers), 2)
    blockers = []
    for r in layers:
        if r.state == FAIL:
            blockers.append(f"{r.layer} FAIL: " + ("; ".join(r.reasons) or "failed"))
        elif r.state == UNKNOWN and r.critical:
            blockers.append(f"{r.layer} UNKNOWN (critical): "
                            + ("; ".join(r.reasons) or "no evidence"))
    unified_action = _get(unified_decision, "action")
    if unified_decision is not None:
        action_text = str(unified_action).strip().upper() if unified_action else ""
        if action_text != "TRADE":
            vetoes = _get(unified_decision, "vetoes") or []
            detail = "; ".join(str(v) for v in vetoes) if vetoes else \
                "unified router did not authorise a trade"
            blockers.append(f"unified_decision is {action_text or 'missing'}: {detail}")
    if score < score_threshold:
        blockers.append(f"{SCORE_LABEL} is {score:g}, below threshold "
                        f"{score_threshold:g}")
    action = "TRADE" if not blockers else "NO-TRADE"
    reasons = [f"{SCORE_LABEL}: {score:g} (threshold {score_threshold:g})"]
    reasons += blockers if blockers else \
        ["no FAIL, no critical UNKNOWN, score and unified router agree"]
    return EngineDecision(
        action=action, layers=tuple(layers), score=score,
        score_threshold=score_threshold, blockers=blockers, reasons=reasons,
        unified_action=str(unified_action) if unified_action else None,
        unified_regime=_get(unified_decision, "regime"),
        unified_setup=_get(unified_decision, "setup"),
        unified_score=_num(_get(unified_decision, "score")))


def format_layer_table(decision):
    """Plain-text layer table for terminal/journal display."""
    lines = [f"Action: {decision.action}   {SCORE_LABEL}: {decision.score:g}"
             f" (threshold {decision.score_threshold:g})",
             f"{'Layer':<20} {'State':<8} {'Crit':<5} {'Score':>9}  Reasons"]
    for r in decision.layers:
        lines.append(f"{r.layer:<20} {r.state:<8} "
                     f"{'yes' if r.critical else 'no':<5} "
                     f"{r.score:>4.1f}/{r.max_score:<4.0f}  "
                     + ("; ".join(r.reasons) or "-"))
    if decision.blockers:
        lines.append("Blockers:")
        lines += [f"  - {b}" for b in decision.blockers]
    return "\n".join(lines)


# --------------------------------------------------------------- calibration
def calibration(records, buckets=((0, 50), (50, 60), (60, 70), (70, 80), (80, 101))):
    """Bucket historical decisions by evidence score and report what happened.

    ``records``: iterable of dicts/objects (or a DataFrame) with ``score`` and
    ``outcome_r`` (aliases r_multiple/pnl_r/r) and/or ``win`` (aliases
    won/is_win; derived from outcome_r > 0 when absent). Buckets are
    [lo, hi) except the last, which includes hi. Returns one dict per bucket:
    bucket label, lo, hi, n, win_rate (fraction, None when n=0),
    expectancy_r (mean outcome R, None when no R recorded), total_r.
    Small buckets prove nothing -- read n before win_rate."""
    if records is None:
        rows = []
    elif callable(getattr(records, "to_dict", None)):
        rows = list(records.to_dict("records"))
    else:
        rows = list(records)
    parsed = []
    for row in rows:
        score = _num(_get(row, "score", "evidence_score"))
        if score is None:
            continue
        outcome_r = _num(_get(row, "outcome_r", "r_multiple", "pnl_r", "r"))
        win = _get(row, "win", "won", "is_win")
        if not isinstance(win, bool):
            win = (outcome_r > 0) if outcome_r is not None else None
        parsed.append((score, outcome_r, win))
    out = []
    edges = [(float(lo), float(hi)) for lo, hi in buckets]
    for i, (lo, hi) in enumerate(edges):
        last = i == len(edges) - 1
        members = [(r, w) for s, r, w in parsed
                   if lo <= s < hi or (last and s == hi)]
        rs = [r for r, _ in members if r is not None]
        wins = [w for _, w in members if w is not None]
        out.append({
            "bucket": f"{lo:g}-{hi:g}", "lo": lo, "hi": hi, "n": len(members),
            "win_rate": (sum(1 for w in wins if w) / len(wins)) if wins else None,
            "expectancy_r": (sum(rs) / len(rs)) if rs else None,
            "total_r": sum(rs) if rs else None,
            "avg_win_r": (sum(r for r in rs if r > 0)
                          / max(1, sum(1 for r in rs if r > 0)))
                         if any(r > 0 for r in rs) else None,
            "avg_loss_r": (sum(r for r in rs if r < 0)
                           / max(1, sum(1 for r in rs if r < 0)))
                          if any(r < 0 for r in rs) else None,
        })
    return out
