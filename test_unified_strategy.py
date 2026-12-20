"""Tests for unified_strategy.py (pure logic). Run: python3 test_unified_strategy.py ."""
import sys
from unified_strategy import Signal, UnifiedInputs, classify_regime, decide

FAIL = []
def check(name, cond):
    print(("PASS " if cond else "FAIL ") + name)
    if not cond:
        FAIL.append(name)

def trend(**kw):
    base = dict(first15_range_pct=0.55, expected_day_range_pct=0.9, vwap_slope_pct=0.12,
                breadth_pct_long=72, sector_agreement=0.6, india_vix=13, iv_percentile=40,
                dte=3, spread_pct=0.4, oi_bias=0.5, breakeven_move_pct=0.25,
                capital=500000, max_loss_per_lot=2500, momentum=Signal(1, 0.85))
    base.update(kw); return UnifiedInputs(**base)

# regimes
check("trend up classified", classify_regime(trend())[0] == "TREND_UP")
check("trend down classified", classify_regime(trend(vwap_slope_pct=-0.12, breadth_pct_long=28,
      sector_agreement=-0.6))[0] == "TREND_DOWN")
check("range classified", classify_regime(UnifiedInputs(
    first15_range_pct=0.15, expected_day_range_pct=0.8, vwap_slope_pct=0.01,
    breadth_pct_long=50))[0] == "RANGE")
check("volatile on high VIX", classify_regime(trend(india_vix=26))[0] == "VOLATILE")
check("volatile on event gap", classify_regime(trend(event_day=True, gap_pct=0.9))[0] == "VOLATILE")
check("conflict -> NO_TRADE", classify_regime(trend(breadth_pct_long=35,
      sector_agreement=-0.5))[0] == "NO_TRADE")
check("mixed -> NO_TRADE default", classify_regime(UnifiedInputs(
    first15_range_pct=0.25, expected_day_range_pct=0.8, vwap_slope_pct=0.04,
    breadth_pct_long=55))[0] == "NO_TRADE")

# router
d = decide(trend())
check("trend trades Momentum", d.action == "TRADE" and d.setup == "Momentum" and d.direction == 1)
check("trend fair IV naked", d.expression == "naked_atm_itm")
check("trend rich IV debit spread", decide(trend(iv_percentile=80)).expression == "debit_spread")
check("expiry day no naked", decide(trend(expiry_day=True, dte=0)).expression == "debit_spread")
d = decide(UnifiedInputs(first15_range_pct=0.15, expected_day_range_pct=0.8, vwap_slope_pct=0.01,
           breadth_pct_long=50, india_vix=12, iv_percentile=35, dte=4, spread_pct=0.4,
           breakeven_move_pct=0.15, capital=500000, max_loss_per_lot=2000, fib=Signal(1, 0.8)))
check("range trades Fib calendar", d.action == "TRADE" and d.setup == "Fib 0.50" and d.expression == "calendar")
d = decide(trend(india_vix=26, iv_percentile=90, event_day=True, gap_pct=0.9,
                 first15_range_pct=0.8, expected_day_range_pct=1.4, breadth_pct_long=70,
                 spread_pct=0.8, dte=2, breakeven_move_pct=0.4, max_loss_per_lot=3000))
check("volatile never naked", d.expression in (None, "debit_spread"))
check("scalp against trend not eligible",
      decide(trend(momentum=Signal(), scalp=Signal(-1, 0.9))).action == "NO_TRADE")
check("renko never standalone",
      decide(trend(momentum=Signal(), renko=Signal(1, 0.95))).action == "NO_TRADE")
check("fib not traded in trend",
      decide(trend(momentum=Signal(), fib=Signal(1, 0.9))).action == "NO_TRADE")

# vetoes
check("wide spread veto", decide(trend(spread_pct=2.0)).action == "NO_TRADE")
check("expected move veto", decide(trend(breakeven_move_pct=2.0)).action == "NO_TRADE")
check("daily stop veto", decide(trend(daily_realised_r=-2.0)).action == "NO_TRADE")
check("correlated open veto", decide(trend(open_indices=("SENSEX",))).action == "NO_TRADE")
check("late entry veto", decide(trend(minutes_from_open=330)).action == "NO_TRADE")
check("0 lots = no trade", decide(trend(capital=100000)).action == "NO_TRADE")
check("lots sized from risk", decide(trend()).risk_plan["lots"] == 1)  # 0.75% of 5L=3750 // 2500
check("score groups capped", all(v <= 20 for v in decide(trend()).score_breakdown.values()))
check("time stop momentum 60", decide(trend()).risk_plan["time_stop_min"] == 60)

# --- v6 intentional behaviour change: missing IV percentile fails CLOSED.
# Previously it silently defaulted to 50 (good vol score + naked allowed).
# Now: volatility group = 0, explicit data-quality flag/reason, and the
# expression is a debit spread or NO-TRADE -- never naked, never calendar.
for bad_iv in (None, float("nan"), "n/a", -5, 150):
    d = decide(trend(iv_percentile=bad_iv))
    check(f"unknown IV {bad_iv!r}: never naked", d.expression != "naked_atm_itm")
    check(f"unknown IV {bad_iv!r}: vol group zero", d.score_breakdown["volatility"] == 0)
    check(f"unknown IV {bad_iv!r}: quality flag",
          d.data_quality["iv_percentile_known"] is False and bool(d.data_quality["flags"]))
    check(f"unknown IV {bad_iv!r}: reason states it",
          any("IV percentile is UNKNOWN" in r for r in d.reasons))
d = decide(trend(iv_percentile=None))
check("unknown IV strong trend: debit spread (or no-trade)",
      d.expression == "debit_spread" and d.action in ("TRADE", "NO_TRADE"))
check("unknown IV weak evidence: score veto -> NO-TRADE",
      decide(trend(iv_percentile=None, breadth_pct_long=58, sector_agreement=0.2,
                   oi_bias=0.0, spread_pct=1.2,
                   momentum=Signal(1, 0.4))).action == "NO_TRADE")
d = decide(UnifiedInputs(first15_range_pct=0.15, expected_day_range_pct=0.8, vwap_slope_pct=0.01,
           breadth_pct_long=50, india_vix=12, iv_percentile=None, dte=4, spread_pct=0.4,
           breakeven_move_pct=0.15, capital=500000, max_loss_per_lot=2000, fib=Signal(1, 0.8)))
check("unknown IV range: no calendar", d.expression != "calendar")
check("known IV quality clean", decide(trend()).data_quality["iv_percentile_known"] is True
      and decide(trend()).data_quality["flags"] == [])

print("\n" + ("all passed" if not FAIL else f"{len(FAIL)} FAILED: {FAIL}"))
sys.exit(1 if FAIL else 0)
