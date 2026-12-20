"""v6 institutional modules + bug regressions. Run: python3 test_institutional_v6.py"""
import os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pandas as pd

import auction_engine as ae
import decision_engine as de
import execution_quality as eq
import futures_intelligence as fi
import market_data as md
import options_volatility as ov
import orderflow_engine as ofe
import unified_strategy as ura
import validation as val
from unified_adapter import attach_data_quality

N = 0
def check(cond, label):
    global N; N += 1
    assert cond, label
    print("PASS", label)

# --- bug 1: missing IV fails closed
base = dict(first15_range_pct=.55, expected_day_range_pct=.9, vwap_slope_pct=.12,
            breadth_pct_long=72, sector_agreement=.6, india_vix=13, dte=3,
            spread_pct=.4, breakeven_move_pct=.25, capital=500000,
            max_loss_per_lot=2500, momentum=ura.Signal(1, .85))
d = ura.decide(ura.UnifiedInputs(iv_percentile=None, **base))
check(d.expression != "naked_atm_itm", "unknown IV: no naked premium")
check(d.score_breakdown.get("volatility", 0) == 0, "unknown IV: volatility scores 0")
check(any("UNKNOWN" in r for r in d.reasons), "unknown IV: reason stated")
check(ura.decide(ura.UnifiedInputs(iv_percentile=40, **base)).action == "TRADE",
      "known IV strong trend still trades")

# --- data quality gate via adapter
now = time.time()
inp = ura.UnifiedInputs(iv_percentile=40, **base)
stale = [md.Measurement("NIFTY", 26120, exchange_ts=now-3600, received_ts=now-3600,
                        source="kite", unit="pts", data_type="quote")]
check(ura.decide(attach_data_quality(inp, stale, ["quote"], now)).action == "NO_TRADE",
      "stale critical data vetoes")
fresh = [md.Measurement("NIFTY", 26120, exchange_ts=now, received_ts=now,
                        source="kite", unit="pts", data_type="quote")]
check(ura.decide(attach_data_quality(inp, fresh, ["quote"], now)).action == "TRADE",
      "fresh data passes gate")
check(md.fail_closed([], required_types=["quote"]).status == "UNKNOWN",
      "missing required data is UNKNOWN (fail-closed)")

# --- auction
bars, px = [], 26100.0
for i in range(90):
    o, px = px, px + (0.4 if i < 15 else 1.6)
    bars.append({"ts": 1700000000+i*60, "open": o, "high": px+4, "low": o-4,
                 "close": px, "volume": 1000+25*i})
ctx = ae.analyse_auction(bars, prev_high=26180, prev_low=25980, prev_close=26050)
check(ctx.profile.poc and ctx.profile.val < ctx.profile.poc <= ctx.profile.vah + 1,
      "volume profile POC inside value area")
check(ctx.initial_balance.high > ctx.initial_balance.low, "initial balance")
check(ctx.vwap.vwap > 0, "VWAP computed")
check(all(s.auto_trade is False for s in ctx.signals), "research signals never auto-trade")
check(ae.analyse_auction([]).status == "insufficient_data", "empty bars -> insufficient, no crash")

# --- orderflow-lite / futures
snaps = [{"ts": 1000+i*30, "bid": 99, "bid_qty": 900+100*i, "ask": 101,
          "ask_qty": 700-40*i, "ltp": 100, "volume": 1000*(i+1)} for i in range(5)]
check(ofe.analyse_orderflow(snaps).imbalance > 0, "OFI-lite imbalance sign")
check(ofe.analyse_orderflow(snaps[:1]).status == "insufficient_data",
      "single snapshot insufficient")
fut = fi.analyse_futures(spot=26120, futures_price=26138, oi=1050000, prior_oi=1000000,
                         prior_spot=26100, prior_futures_price=26112, days_to_expiry=3)
check(fut.basis == 18 and fut.quadrant == "long_buildup", "futures basis + quadrant")
check(fi.analyse_futures().status == "unknown", "futures missing -> unknown")

# --- options volatility fail-closed
check(ov.iv_percentile(13.5, [10+0.15*i for i in range(40)]).is_known, "IVP known")
check(not ov.iv_percentile(13.5, [12, 13]).is_known, "short IV history unknown")
check(ov.favourable_points(ov.iv_percentile(None, []), 20) == 0,
      "unknown IV scores zero points")

# --- execution quality
rec = eq.ExecutionRecord(decision_price=119.0, fill_price=119.5, bid=118.75,
                         ask=119.5, qty=65, side="BUY", charges=32.5)
check(abs(rec.implementation_shortfall_rs - 65.0) < 1e-6, "implementation shortfall Rs")
check(eq.aggregate_report([])["status"] == "unknown", "empty execution report unknown")

# --- decision engine layers + calibration
eng = de.evaluate(location_auction={"state": "PASS"}, participation={"state": "UNKNOWN"},
                  options_intel={"state": "PASS"}, execution_quality={"spread_pct": .4},
                  unified_decision=ura.decide(ura.UnifiedInputs(iv_percentile=40, **base)))
check(eng.action == "TRADE", "all critical PASS -> TRADE")
check(de.evaluate().action == "NO-TRADE", "no evidence -> NO-TRADE")
check("NOT a probability" in de.format_layer_table(eng), "score labelled not probability")
cal = de.calibration([{"score": 85, "outcome_r": 1.0}, {"score": 82, "outcome_r": -1.0}])
check(any(c["n"] == 2 and abs(c["expectancy_r"]) < 1e-9 for c in cal), "calibration buckets")

# --- validation
df = pd.DataFrame({"pnl": [100, -50, 80, -40, 60, -30, 90, -20],
                   "cost": [10]*8, "regime": ["TREND"]*4 + ["RANGE"]*4})
splits = val.walk_forward_splits(100, folds=4)
check(splits and all(s["train_end"] <= s["test_start"] for s in splits),
      "walk-forward no lookahead")
stress = val.cost_stress(df)
check(stress[0]["total"] > stress[1]["total"] > stress[2]["total"],
      "cost stress monotonic")
check(len(val.regime_breakdown(df)) == 2, "regime breakdown")
abl = val.ablation_compare(df, df.assign(pnl=df.pnl + 5))
check(abl["delta"]["expectancy"] > 0, "ablation delta sign")

print(f"\nall {N} checks passed")
