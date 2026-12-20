"""Unified Regime-Adaptive (URA) strategy router -- pure logic, paper/research only.

"One Terminal, One Trade": all existing setups (Momentum, Fib 0.50 reversal,
5-minute Scalp, Opening Candle Reverse, Renko ORB) are combined ONLY as a
regime router. The honest principle, stated everywhere this module is used:

    Combining losing strategies does not create edge. The combination only
    helps if each setup trades ONLY in its regime, conflicts resolve to
    NO-TRADE, and expression/risk are chosen by volatility and cost.
    The default state is NO-TRADE.

Evidence behind the routing (see BACKTEST-ANALYSIS.md / RENKO-STOCKS-ANALYSIS.md):
Renko ORB standalone was net negative on indices (PF 0.895, 758 trades) and
stocks (PF 0.82, 35,620 trades, gross expectancy ~zero; top-5 range selection
still below costs). Renko is therefore CONFIRMATION-ONLY here, never a
standalone trigger.

No Streamlit, no Kite, no network, no broker orders. Deterministic.
Nothing here is financial advice; profitability is unproven until >=200
forward paper trades under frozen rules.
"""
from dataclasses import dataclass, field
import math

# ---------------------------------------------------------------- constants
TREND_EXPANSION_RATIO = 0.45     # first-15m range / expected day range
TREND_MIN_RANGE_PCT = 0.35       # ...or absolute first-15m range %
RANGE_MAX_EXPANSION_RATIO = 0.30
VWAP_TREND_PCT = 0.05            # |VWAP slope| % for trend evidence
VWAP_FLAT_PCT = 0.03
BREADTH_TREND_LONG = 58.0        # % of stocks advancing
BREADTH_TREND_SHORT = 42.0
VIX_VOLATILE = 22.0
IVP_VOLATILE = 85.0
IVP_DEBIT_SPREAD = 70.0          # above this, don't buy naked premium
IV_UNKNOWN_VOL_SCORE = 0.0       # missing IV percentile: volatility group scores ZERO
                                 # (fail-closed; unknown IV is not "fair" IV -- v6 fix.
                                 # Previously missing IV silently defaulted to 50,
                                 # which scored well AND allowed naked premium.)
MAX_SPREAD_PCT = 1.5
MAX_SPREAD_SCALP_PCT = 1.0
SCORE_THRESHOLD = 60.0           # of 100, across 5 capped groups
RISK_PER_TRADE_PCT = 0.75        # % of capital risked per trade
DAILY_STOP_R = -2.0
MAX_OPEN_TOTAL = 2
NO_NEW_ENTRY_AFTER_MIN = 315     # 14:30 IST (open 09:15 + 315m)
SQUARE_OFF_IST = "15:10"
TIME_STOPS_MIN = {"Momentum": 60, "Fib 0.50": 90, "5m Scalp": 25,
                  "Opening Reverse": 45, "Opening Breakout": 45}
CORRELATED_GROUPS = (frozenset({"NIFTY", "SENSEX"}),
                     frozenset({"BANKNIFTY", "BANKEX"}))
SETUP_NAMES = ("momentum", "fib", "scalp", "opening_reverse",
               "opening_breakout", "renko")


@dataclass
class Signal:
    direction: int = 0           # -1 short/PE, 0 none, +1 long/CE
    strength: float = 0.0        # 0..1


@dataclass
class UnifiedInputs:
    index: str = "NIFTY"
    spot: float = 0.0
    gap_pct: float = 0.0
    first15_range_pct: float = 0.0
    expected_day_range_pct: float = 0.8   # from VIX/ATR
    vwap_slope_pct: float = 0.0
    breadth_pct_long: float = 50.0
    sector_agreement: float = 0.0         # -1..1, signed with breadth
    india_vix: float = 14.0
    iv_percentile: float = None           # 0..100
    realized_vol_pct: float = None
    dte: int = 3
    minutes_from_open: int = 60
    spread_pct: float = 0.5
    oi_bias: float = 0.0                  # -1..1
    distance_to_wall_pct: float = 1.0
    event_day: bool = False
    expiry_day: bool = False
    # economics / account state
    breakeven_move_pct: float = None      # move needed to break even
    friction_pct: float = 0.02            # round-trip friction, % of spot
    expected_move_pct: float = None       # override; else derived
    capital: float = 100000.0
    max_loss_per_lot: float = None        # for lot sizing
    open_indices: tuple = ()              # indices with open positions
    daily_realised_r: float = 0.0
    # v6 data-quality gate (market_data.fail_closed): None = not assessed
    # (legacy/manual inputs, no veto); "PASS" ok; "FAIL"/"UNKNOWN" veto.
    data_quality_status: str = None
    data_quality_reasons: tuple = ()
    # per-setup signals
    momentum: Signal = field(default_factory=Signal)
    fib: Signal = field(default_factory=Signal)
    scalp: Signal = field(default_factory=Signal)
    opening_reverse: Signal = field(default_factory=Signal)
    opening_breakout: Signal = field(default_factory=Signal)
    renko: Signal = field(default_factory=Signal)


@dataclass
class Decision:
    regime: str
    action: str                  # TRADE / NO_TRADE
    setup: str = None
    direction: int = 0
    expression: str = None
    score: float = 0.0
    score_breakdown: dict = field(default_factory=dict)
    vetoes: list = field(default_factory=list)
    reasons: list = field(default_factory=list)
    risk_plan: dict = field(default_factory=dict)
    # Additive (back-compat): data-quality flags, e.g. IV percentile unknown.
    # {"iv_percentile_known": bool, "iv_percentile": float|None, "flags": [str]}
    data_quality: dict = field(default_factory=dict)


def _clamp(x, lo, hi):
    return max(lo, min(hi, x))


def iv_percentile_known(inp):
    """Validated IV percentile (0..100) or None when unknown/invalid.

    Missing, NaN/inf, non-numeric, boolean or out-of-range values are all
    UNKNOWN -- never replaced with a friendly default. Unknown IV fails
    closed: zero volatility evidence and no naked premium (see
    score_groups / select_expression / decide)."""
    value = getattr(inp, "iv_percentile", None)
    if value is None or isinstance(value, bool):
        return None
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(value) or not 0.0 <= value <= 100.0:
        return None
    return value


def data_quality(inp):
    """Data-quality flags for a decision; explicit so callers/UI can show
    WHY evidence was withheld instead of guessing."""
    ivp = iv_percentile_known(inp)
    flags = [] if ivp is not None else [
        "iv_percentile_unknown: IV percentile missing/invalid -- volatility "
        "evidence scored 0 and naked premium is not allowed"]
    status = getattr(inp, "data_quality_status", None)
    if status in ("FAIL", "UNKNOWN"):
        flags = flags + [f"market_data_{status.lower()}: critical input data "
                         f"is {status} -- fail-closed veto"]
    return {"iv_percentile_known": ivp is not None, "iv_percentile": ivp,
            "market_data_status": status,
            "market_data_reasons": list(getattr(inp, "data_quality_reasons", ()) or ()),
            "flags": flags}


def expansion_ratio(inp):
    if inp.expected_day_range_pct and inp.expected_day_range_pct > 0:
        return inp.first15_range_pct / inp.expected_day_range_pct
    return 0.0


def classify_regime(inp):
    """Return (regime, reasons). Conflicting evidence -> NO_TRADE."""
    reasons = []
    ratio = expansion_ratio(inp)
    ivp = iv_percentile_known(inp)   # unknown IV neither fabricates nor clears VOLATILE;
    #                                  decide()/score/expression fail closed on it instead
    # --- volatile first: capital preservation beats opportunity
    if inp.india_vix >= VIX_VOLATILE:
        reasons.append(f"India VIX {inp.india_vix:.1f} is high (>= {VIX_VOLATILE:g})")
    if ivp is not None and ivp >= IVP_VOLATILE:
        reasons.append(f"IV percentile {ivp:.0f} is extreme (>= {IVP_VOLATILE:g})")
    if inp.event_day and abs(inp.gap_pct) >= 0.5:
        reasons.append("event day with a large gap")
    if inp.expiry_day and abs(inp.gap_pct) >= 0.75:
        reasons.append("expiry day with a large gap")
    if ratio >= 1.2:
        reasons.append("first 15 minutes already used >=120% of the expected day range")
    if reasons:
        return "VOLATILE", reasons

    expanded = ratio >= TREND_EXPANSION_RATIO or inp.first15_range_pct >= TREND_MIN_RANGE_PCT
    up_votes = sum([inp.vwap_slope_pct >= VWAP_TREND_PCT,
                    inp.breadth_pct_long >= BREADTH_TREND_LONG,
                    inp.sector_agreement >= 0.2])
    dn_votes = sum([inp.vwap_slope_pct <= -VWAP_TREND_PCT,
                    inp.breadth_pct_long <= BREADTH_TREND_SHORT,
                    inp.sector_agreement <= -0.2])
    if expanded and up_votes >= 2 and dn_votes == 0:
        return "TREND_UP", [f"range expansion {ratio:.2f}x expected, VWAP/breadth/sectors agree up"]
    if expanded and dn_votes >= 2 and up_votes == 0:
        return "TREND_DOWN", [f"range expansion {ratio:.2f}x expected, VWAP/breadth/sectors agree down"]
    if expanded and up_votes and dn_votes:
        return "NO_TRADE", ["range expanded but VWAP/breadth/sectors conflict -- stand aside"]

    if (ratio <= RANGE_MAX_EXPANSION_RATIO and abs(inp.vwap_slope_pct) <= VWAP_FLAT_PCT
            and BREADTH_TREND_SHORT < inp.breadth_pct_long < BREADTH_TREND_LONG
            and not inp.event_day):
        return "RANGE", [f"small range ({ratio:.2f}x expected), flat VWAP, balanced breadth"]
    return "NO_TRADE", ["no clean regime: evidence is mixed or incomplete -- default is no trade"]


def _candidates(inp, regime):
    """Eligible (setup_label, signal, priority) for the regime. Renko never appears."""
    trend_dir = 1 if regime == "TREND_UP" else -1 if regime == "TREND_DOWN" else 0
    out = []
    if regime in ("TREND_UP", "TREND_DOWN"):
        out = [("Momentum", inp.momentum, 3), ("Opening Breakout", inp.opening_breakout, 2),
               ("5m Scalp", inp.scalp, 1)]  # scalp = pullback in trend direction only
        out = [c for c in out if c[1].direction == trend_dir and c[1].strength > 0]
    elif regime == "RANGE":
        out = [("Fib 0.50", inp.fib, 2), ("Opening Reverse", inp.opening_reverse, 1)]
        out = [c for c in out if c[1].direction != 0 and c[1].strength > 0]
    elif regime == "VOLATILE":
        # debit spreads only, and only a strong momentum signal aligned with breadth
        d = 1 if inp.breadth_pct_long >= 55 else -1 if inp.breadth_pct_long <= 45 else 0
        if d and inp.momentum.direction == d and inp.momentum.strength >= 0.7:
            out = [("Momentum", inp.momentum, 1)]
    out.sort(key=lambda c: (c[2], c[1].strength), reverse=True)
    return out


def score_groups(inp, regime, direction, signal):
    """5 independent groups, each capped at 20, so correlated indicators count once."""
    ratio = expansion_ratio(inp)
    price = 20 * _clamp(0.5 * _clamp(ratio / 0.8, 0, 1) + 0.5 * (signal.strength if signal else 0), 0, 1)
    if regime == "RANGE":
        price = 20 * _clamp(0.5 * (1 - _clamp(ratio / RANGE_MAX_EXPANSION_RATIO, 0, 1))
                            + 0.5 * (signal.strength if signal else 0), 0, 1)
    ivp = iv_percentile_known(inp)
    if ivp is None:
        vol = IV_UNKNOWN_VOL_SCORE   # unknown IV = NO volatility evidence, not mid-IV
    else:
        vol = 20 * _clamp(1 - abs(ivp - 45) / 70, 0, 1)      # mid IV is friendliest
        if inp.india_vix >= VIX_VOLATILE:
            vol = min(vol, 6.0)
    breadth_align = (inp.breadth_pct_long - 50) / 50 * direction
    breadth = 20 * _clamp(0.5 + 0.5 * breadth_align + 0.25 * inp.sector_agreement * direction, 0, 1)
    oi = 20 * _clamp(0.5 + 0.5 * inp.oi_bias * direction, 0, 1)
    if inp.distance_to_wall_pct < 0.15:
        oi = min(oi, 6.0)                                     # wall too close: little room
    liq = 20 * _clamp(1 - inp.spread_pct / MAX_SPREAD_PCT, 0, 1)
    # Renko confirmation: small bonus inside price group only, never a trigger
    if inp.renko.direction == direction and direction != 0:
        price = min(20.0, price + 2.0)
    return {"price_structure": round(price, 1), "volatility": round(vol, 1),
            "breadth_sector": round(breadth, 1), "options_oi_iv": round(oi, 1),
            "liquidity": round(liq, 1)}


def expected_move_pct(inp):
    if inp.expected_move_pct is not None:
        return inp.expected_move_pct
    remaining = _clamp((375 - inp.minutes_from_open) / 375, 0, 1)
    return inp.expected_day_range_pct * 0.5 * math.sqrt(remaining)


def select_expression(inp, regime, setup):
    """Expression by regime + IV. Unknown IV NEVER yields naked premium
    (or a calendar, which is also an IV bet): debit spread or, via the
    zero volatility score in score_groups, NO-TRADE."""
    ivp = iv_percentile_known(inp)
    if regime == "VOLATILE":
        extra = " IV percentile is unknown, which independently bars naked premium." if ivp is None else ""
        return "debit_spread", "volatile regime: defined-risk debit spread only, no naked buying, no scalp" + extra
    if regime == "RANGE":
        if ivp is None:
            return "debit_spread", ("range regime with IV percentile UNKNOWN (missing data): "
                                    "no calendar on unknown IV; debit spread only")
        if 2 <= inp.dte <= 7 and ivp <= 60:
            return "calendar", "range regime: calendar earns from time decay while index stays near strike"
        return "debit_spread", "range regime: debit spread caps theta/IV-crush bleed"
    # trend
    if inp.expiry_day or inp.dte <= 1:
        return "debit_spread", "expiry/near-expiry: no naked buying, debit spread only"
    if ivp is None:
        return "debit_spread", ("IV percentile UNKNOWN (missing data): naked premium is not "
                                "allowed on unknown IV -- defined-risk debit spread only")
    if ivp >= IVP_DEBIT_SPREAD:
        return "debit_spread", f"IV percentile {ivp:.0f} is rich: spread instead of naked premium"
    return "naked_atm_itm", "trend with fair IV and time to expiry: ATM/ITM naked option is acceptable"


def risk_plan(inp):
    risk_amount = inp.capital * RISK_PER_TRADE_PCT / 100
    lots = None
    if inp.max_loss_per_lot and inp.max_loss_per_lot > 0:
        lots = int(risk_amount // inp.max_loss_per_lot)
    return {"capital": inp.capital, "risk_per_trade_pct": RISK_PER_TRADE_PCT,
            "risk_amount": round(risk_amount, 2), "max_loss_per_lot": inp.max_loss_per_lot,
            "lots": lots, "daily_stop_r": DAILY_STOP_R, "max_open_total": MAX_OPEN_TOTAL,
            "max_per_correlated_group": 1, "square_off_ist": SQUARE_OFF_IST}


def decide(inp):
    regime, reasons = classify_regime(inp)
    plan = risk_plan(inp)
    vetoes = []
    quality = data_quality(inp)
    if not quality["iv_percentile_known"]:
        reasons = reasons + ["data quality: IV percentile is UNKNOWN (missing/invalid) -- "
                             "volatility evidence scores 0/20 and naked premium is not "
                             "allowed; debit spread or NO-TRADE only"]
    cands = _candidates(inp, regime)
    if regime == "NO_TRADE":
        return Decision(regime, "NO_TRADE", reasons=reasons, risk_plan=plan,
                        data_quality=quality)
    if not cands:
        extra = (" Renko alone never triggers a trade (standalone evidence is negative)."
                 if inp.renko.direction != 0 else "")
        return Decision(regime, "NO_TRADE",
                        reasons=reasons + [f"no eligible setup signal for {regime} regime." + extra],
                        risk_plan=plan, data_quality=quality)
    setup, signal, _prio = cands[0]
    direction = signal.direction
    breakdown = score_groups(inp, regime, direction, signal)
    score = round(sum(breakdown.values()), 1)
    expression, expr_why = select_expression(inp, regime, setup)

    # ---- vetoes (any one blocks the trade)
    if getattr(inp, "data_quality_status", None) in ("FAIL", "UNKNOWN"):
        vetoes.append("data quality fail-closed: critical market data is "
                      f"{inp.data_quality_status} (stale/missing) -- no trade on "
                      "unreliable inputs")
    max_spread = MAX_SPREAD_SCALP_PCT if setup == "5m Scalp" else MAX_SPREAD_PCT
    if inp.spread_pct > max_spread:
        vetoes.append(f"spread {inp.spread_pct:.2f}% exceeds {max_spread:.1f}% limit")
    if inp.daily_realised_r <= DAILY_STOP_R:
        vetoes.append(f"daily loss stop hit ({inp.daily_realised_r:.1f}R <= {DAILY_STOP_R:g}R)")
    if len(inp.open_indices) >= MAX_OPEN_TOTAL:
        vetoes.append(f"already {len(inp.open_indices)} open positions (max {MAX_OPEN_TOTAL})")
    for group in CORRELATED_GROUPS:
        if inp.index in group and any(i in group for i in inp.open_indices):
            vetoes.append(f"correlated position already open in {'/'.join(sorted(group))} -- same bet")
    if inp.minutes_from_open > NO_NEW_ENTRY_AFTER_MIN:
        vetoes.append("too late in the day for a new entry (square-off 15:10 IST)")
    if inp.event_day and regime != "VOLATILE":
        vetoes.append("event day: only defined-risk volatile-regime trades allowed")
    if inp.breakeven_move_pct is not None:
        need = inp.breakeven_move_pct + 2 * inp.friction_pct
        if expected_move_pct(inp) < need:
            vetoes.append(f"expected move {expected_move_pct(inp):.2f}% < breakeven + 2x friction ({need:.2f}%)")
    if plan["lots"] is not None and plan["lots"] <= 0:
        vetoes.append("risk budget buys 0 lots at this max loss per lot -- no trade")
    if score < SCORE_THRESHOLD:
        vetoes.append(f"evidence score {score:.0f}/100 below {SCORE_THRESHOLD:.0f} threshold")

    plan = dict(plan, time_stop_min=TIME_STOPS_MIN.get(setup),
                max_risk_definition=("debit paid (spread/calendar)" if expression != "naked_atm_itm"
                                     else "premium stop distance x lot size"))
    action = "NO_TRADE" if vetoes else "TRADE"
    return Decision(regime=regime, action=action, setup=setup, direction=direction,
                    expression=expression, score=score, score_breakdown=breakdown,
                    vetoes=vetoes, reasons=reasons + [expr_why], risk_plan=plan,
                    data_quality=quality)


def format_decision(d):
    lines = [f"Regime: {d.regime}   Action: {d.action}"]
    if d.setup:
        side = "LONG / CE" if d.direction > 0 else "SHORT / PE"
        lines.append(f"Setup: {d.setup} ({side})   Expression: {d.expression}   Score: {d.score:.0f}/100")
        lines.append("Score groups: " + ", ".join(f"{k}={v:g}" for k, v in d.score_breakdown.items()))
    for flag in (d.data_quality or {}).get("flags", []):
        lines.append(f"  DATA QUALITY: {flag}")
    lines += [f"  - {r}" for r in d.reasons]
    lines += [f"  VETO: {v}" for v in d.vetoes]
    rp = d.risk_plan
    if rp:
        lines.append(f"Risk: {rp['risk_per_trade_pct']}% of capital = Rs {rp['risk_amount']:,.0f}, "
                     f"lots={rp['lots']}, daily stop {rp['daily_stop_r']:g}R, square-off {rp['square_off_ist']} IST"
                     + (f", time stop {rp['time_stop_min']} min" if rp.get('time_stop_min') else ""))
    return "\n".join(lines)
