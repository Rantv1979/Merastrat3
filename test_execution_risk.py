"""v2 Phase-0 tests: honest fills/costs (execution.py), portfolio risk budget
(risk_budget.py), time stops (option_chain.is_time_stop), evidence gates
(backtest_gate thresholds). Pure/synthetic only — no network, no broker.

Run: python3 test_execution_risk.py .
"""
import datetime as dt
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import backtest_gate as bg
import execution as ex
import option_chain as oc
import risk_budget as rb

_n = 0


def check(name, cond):
    global _n
    _n += 1
    assert cond, name


# ---------------------------------------------------------------- honest fills
q = {"bid": 99.25, "ask": 100.75, "ltp": 100.0}  # 1.5% spread on Rs100 premium
snap = ex.quote_snapshot(q)
check("snapshot mid/spread", snap["mid"] == 100.0 and abs(snap["spread"] - 1.5) < 1e-9
      and abs(snap["spread_pct"] - 1.5) < 1e-9)
ef, xf = ex.entry_fill(q), ex.exit_fill(q)
check("entry fills at ask, not LTP", ef["fill_price"] == 100.75 and ef["source"] == "ask" and not ef["estimated"])
check("exit fills at bid, not LTP", xf["fill_price"] == 99.25 and xf["source"] == "bid" and not xf["estimated"])
check("unchanged LTP still loses the spread", abs((xf["fill_price"] - ef["fill_price"]) + 1.5) < 1e-9)

# fallbacks are estimated and flagged, never silently LTP
f1 = ex.entry_fill({"ltp": 100.0, "spread_pct": 1.5})
check("LTP-only entry adds half spread, flagged", abs(f1["fill_price"] - 100.75) < 1e-9 and f1["estimated"])
f2 = ex.exit_fill({"ltp": 100.0, "spread_pct": 1.5})
check("LTP-only exit subtracts half spread, flagged", abs(f2["fill_price"] - 99.25) < 1e-9 and f2["estimated"])
check("no usable price -> no fill", ex.entry_fill({})["fill_price"] is None)

# ---------------------------------------------------------------- charges/friction
ch = ex.estimate_charges(100.75, 99.25, qty=65)
check("charges: brokerage both orders", ch["brokerage"] == 40.0)
check("charges: STT on sell premium only", abs(ch["stt"] - 0.0015 * 99.25 * 65) < 1e-6)
check("charges total/per-unit consistent", abs(ch["total"] - ch["per_unit"] * 65) < 1e-6 and ch["total"] > 60)

fr = ex.round_trip_friction(q, q, qty=65)
check("friction includes full spread", abs(fr["spread_cost_per_unit"] - 1.5) < 1e-9)
check("friction total = spread + charges", abs(fr["total_per_unit"]
      - (fr["spread_cost_per_unit"] + fr["charges_per_unit"])) < 1e-9)
sens = ex.friction_sensitivity(q, q, qty=65)
check("friction sensitivity 1x<2x<3x, steps = spread cost",
      sens[1.0] < sens[2.0] < sens[3.0] and abs((sens[2.0] - sens[1.0]) - 1.5) < 1e-9)
# old model assumed Rs0.50/unit round-trip slippage; honest friction here is ~5x that
check("honest friction >> old 0.50 assumption", fr["total_per_unit"] > 2.0)

# ---------------------------------------------------------------- risk budget
check("correlated groups", rb.group_of("NIFTY") == rb.group_of("SENSEX")
      and rb.group_of("BANKNIFTY") == rb.group_of("BANKEX")
      and rb.group_of("NIFTY") != rb.group_of("BANKNIFTY"))
ok, why = rb.check_new_call([{"index": "NIFTY", "direction": "BULLISH"}], [], "SENSEX", "BULLISH")
check("SENSEX blocked while NIFTY open (same group)", not ok and "group" in why.lower())
ok, _ = rb.check_new_call([{"index": "NIFTY", "direction": "BULLISH"}], [], "BANKNIFTY", "BULLISH")
check("BANKNIFTY allowed alongside NIFTY", ok)
ok, why = rb.check_new_call(
    [{"index": "NIFTY", "direction": "BULLISH"}, {"index": "BANKNIFTY", "direction": "BEARISH"}],
    [], "SENSEX", "BEARISH")
check("third concurrent call blocked (total cap)", not ok)
ok, why = rb.check_new_call([], [{"pnl_r": -1.0}] * 3, "NIFTY", "BULLISH")
check("daily loss stop at -3R blocks new calls", not ok and "loss" in why.lower())
ok, _ = rb.check_new_call([], [{"pnl_r": -2.9}], "NIFTY", "BULLISH")
check("above daily loss stop still allowed", ok)
ok, why = rb.check_new_call([], [{"pnl": -3000, "risk_amt": 1000}] * 3, "NIFTY", "BULLISH")
check("daily loss stop via pnl/risk_amt fallback", not ok)

# ---------------------------------------------------------------- time stops
t0 = dt.datetime(2026, 12, 19, 9, 30)
check("momentum max hold 60m", oc.MAX_HOLD_MINUTES["Momentum"] == 60
      and not oc.is_time_stop("Momentum", t0, t0 + dt.timedelta(minutes=59))
      and oc.is_time_stop("Momentum", t0, t0 + dt.timedelta(minutes=60)))
fib = [k for k in oc.MAX_HOLD_MINUTES if k != "Momentum"]
check("fib max hold 90m", fib and oc.MAX_HOLD_MINUTES[fib[0]] == 90
      and oc.is_time_stop(fib[0], t0, t0 + dt.timedelta(minutes=91)))
check("scalp has no new time stop here", oc.SCALP_SETUP not in oc.MAX_HOLD_MINUTES
      and not oc.is_time_stop(oc.SCALP_SETUP, t0, t0 + dt.timedelta(hours=5)))

# ---------------------------------------------------------------- evidence gates
check("gate needs >=20 trades (was 5)", bg.BT_MIN_TRADES == 20)
check("gate OOS needs >=8 trades (was 3)", bg.BT_OOS_MIN_TRADES == 8)

print(f"EXECUTION/RISK TESTS OK ({_n} checks)")
