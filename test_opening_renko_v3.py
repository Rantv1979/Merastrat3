"""Opening Candle v3 + Renko ORB v2 (research) tests: funnel diagnostics, presets, scaled brick, range filter,
cost sensitivity / expectancy / profit factor. Pure logic, no Kite, no Streamlit.
Run: python3 test_opening_renko_v3.py
"""
import math
import sys

import pandas as pd

sys.path.insert(0, sys.argv[1] if len(sys.argv) > 1 else ".")
import opening_candle_screener as ocs
import renko_orb_screener as rk

fails = []


def check(name, cond, info=""):
    print(("PASS " if cond else "FAIL ") + name
          + ((" | " + str(info)) if (not cond and not (isinstance(info, str) and info == "")) else ""))
    if not cond:
        fails.append(name)


# ============================================================================ Opening Candle: presets
V2 = ocs.PRESETS["Reverse v2 (confirmed entry)"]
V3 = ocs.PRESETS["Reverse v3 (research — wider sample)"]
check("oc v2 unchanged: near 0.08, range 0.22, cutoff 09:30, confirm, stop_rr 1, reward/cost 3, caps 2/2",
      (V2["near_pct"], V2["min_range_pct"], V2["entry_cutoff"], V2["entry_mode"], V2["stop_rr"],
       V2["min_reward_cost_x"], V2["max_index_trades"], V2["stop_after_losses"], V2["entry_fib"], V2["reverse"])
      == (0.08, 0.22, "09:30", "confirm", 1.0, 3.0, 2, 2, 0.5, True), V2)
check("oc v3: near 0.15, range 0.12, cutoff 10:00",
      (V3["near_pct"], V3["min_range_pct"], V3["entry_cutoff"]) == (0.15, 0.12, "10:00"), V3)
check("oc v3 keeps v2 confirm/stop_rr/caps/reward-cost/fib/first_minutes",
      all(V3[k] == V2[k] for k in ("entry_mode", "stop_rr", "max_index_trades", "stop_after_losses",
                                   "min_reward_cost_x", "entry_fib", "stop_fib", "reverse", "tie", "first_minutes"))
      and V3["first_minutes"] == 1, V3)
check("oc v3 differs from v2 in exactly the three widened filters",
      {k for k in V2 if V2[k] != V3[k]} == {"near_pct", "min_range_pct", "entry_cutoff"},
      {k for k in V2 if V2[k] != V3[k]})
check("oc v3 indices = the same 4 as v2",
      ocs.PRESET_INDICES["Reverse v3 (research — wider sample)"] == ["BANKNIFTY", "SENSEX", "BANKEX", "NIFTY"])
check("oc cost_opt default stays 2.0 (historical comparability; sensitivity shown instead)",
      ocs.DEFAULTS["cost_opt"] == 2.0 and V3["cost_opt"] == 2.0)

# ============================================================================ Opening Candle: funnel classification
check("classify: (None, reason) passes through", ocs.classify_outcome(None, "not_near_pivot") == "not_near_pivot")
check("classify: NO_ENTRY uses reject_reason sub-reason",
      ocs.classify_outcome({"status": "NO_ENTRY", "reject_reason": "confirm_closed_back"}, None) == "confirm_closed_back")
check("classify: NO_ENTRY without sub-reason falls back to no_entry",
      ocs.classify_outcome({"status": "NO_ENTRY"}, None) == "no_entry")
check("classify: AMBIG", ocs.classify_outcome({"status": "AMBIG", "reject_reason": "ambiguous_bar_skipped"}, None)
      == "ambiguous_bar_skipped")
check("classify: a trade is None", ocs.classify_outcome({"status": "WIN", "reject_reason": ""}, None) is None)
check("classify: (None, None) is unknown, not a crash", ocs.classify_outcome(None, None) == "unknown")

f = ocs.build_funnel([
    {"symbol": "NIFTY", "days": 10, "counts": {"not_near_pivot": 6, "range_too_small": 3, "no_touch_before_cutoff": 1},
     "trades_before_cap": 0, "daily_cap_removed": 0, "trades_kept": 0},
    {"symbol": "SENSEX", "days": 10, "counts": {"not_near_pivot": 2, "reward_cost_too_small": 1},
     "trades_before_cap": 7, "daily_cap_removed": 2, "trades_kept": 5},
])
check("funnel: one row per symbol + TOTAL", list(f["symbol"]) == ["NIFTY", "SENSEX", "TOTAL"], f)
tot = f.iloc[-1]
check("funnel TOTAL sums reasons/days/trades/cap",
      (tot["days"], tot["not_near_pivot"], tot["range_too_small"], tot["trades_before_cap"],
       tot["daily_cap_removed"], tot["trades_kept"]) == (20, 8, 3, 7, 2, 5), tot.to_dict())
check("funnel: canonical reasons are columns even when zero", tot["confirm_past_target"] == 0 and tot["no_prev_day"] == 0)
check("funnel reconciles: days = reasons + trades_before_cap, kept = before_cap - cap_removed",
      all(r["days"] == sum(r[c] for c in ocs.FUNNEL_REASONS) + r["trades_before_cap"]
          and r["trades_kept"] == r["trades_before_cap"] - r["daily_cap_removed"] for _, r in f.iterrows()))
check("funnel: empty input -> empty frame with the funnel columns",
      ocs.build_funnel([]).empty and "daily_cap_removed" in ocs.build_funnel([]).columns)
f2 = ocs.build_funnel([{"symbol": "X", "days": 1, "counts": {"some_new_reason": 1},
                        "trades_before_cap": 0, "daily_cap_removed": 0, "trades_kept": 0}])
check("funnel: non-canonical reason kept, not dropped", f2.iloc[0]["some_new_reason"] == 1, f2)

# ============================================================================ Opening Candle: run_backtest funnel (synthetic)
# First candle (red): open 25000, high 25100, low 24900, close 24980 -> range 200, entry Fib 0.5 = 25000,
# reverse target Fib 0.618 = 25023.6. Prev-day pivots all at X when prev H=L=C=X.
def oc_day(date, sets=None, first=(25000, 25100, 24900, 24980), base=24980.0, n=120):
    ts = pd.date_range(f"{date} 09:15", periods=n, freq="min")
    df = pd.DataFrame({"ts": ts, "open": base, "high": base, "low": base, "close": base})
    df.loc[0, ["open", "high", "low", "close"]] = first
    for hm, v in (sets or {}).items():
        i = df.index[df["ts"].dt.strftime("%H:%M") == hm][0]
        df.loc[i, ["open", "high", "low", "close"]] = v
    return df


WIN_SETS = {"09:16": (24980, 25005, 24980, 25002),          # touch, confirm fill 25002 (reward 21.6 idx = 10.8 opt >= 3x cost)
            "09:17": (25002, 25030, 24990, 25025)}          # target 25023.6 hit, stop 24980.4 untouched
DAYS = ["2026-03-02", "2026-03-03", "2026-03-04", "2026-03-05"]     # Mon-Thu
minutes = {
    1: pd.concat([oc_day(DAYS[0], WIN_SETS),                                  # A: WIN (cap candidate)
                  oc_day(DAYS[1], WIN_SETS),                                  # A: prev pivots at 26000 -> not_near_pivot
                  oc_day(DAYS[2]),                                            # A: never touches 25000 -> no_touch_before_cutoff
                  oc_day(DAYS[3], {"09:16": (24980, 25025, 24980, 25020)})],  # A: fill 25020, reward 1.8 opt < 6 -> reward_cost_too_small
                 ignore_index=True),
    2: pd.concat([oc_day(DAYS[0], WIN_SETS),                                  # B: WIN (cap candidate)
                  oc_day(DAYS[1], first=(25000, 25005, 24995, 24998)),        # B: range 10 < 0.12% -> range_too_small
                  oc_day(DAYS[2], {"09:16": (24980, 25005, 24970, 24990)}),   # B: touched, closed back -> confirm_closed_back
                  oc_day(DAYS[3], {**WIN_SETS, "09:17": (25002, 25030, 24970, 25010)})],  # B: both levels, tie=skip -> AMBIG
                 ignore_index=True),
}
daily = {1: [25000, 26000, 25000, 25000, 25000], 2: [25000] * 5}    # 2026-03-01 .. 2026-03-05 pivot levels
orig_hist, orig_fetch = ocs._hist, ocs.fetch_minutes
try:
    ocs._hist = lambda kite, token, start, end, interval, pace: [
        {"date": pd.Timestamp("2026-03-01") + pd.Timedelta(days=i), "open": x, "high": x, "low": x, "close": x}
        for i, x in enumerate(daily[token])]
    ocs.fetch_minutes = lambda kite, token, start, end, pace=0.36, stop=lambda: False: minutes[token]
    p = {**V3, "max_index_trades": 1, "tie": "skip"}        # cap 1/day so the two same-day WINs lose one to the cap
    res = ocs.run_backtest(None, [("AAA", 1, True), ("BBB", 2, True)], p, days=30, pace=0)
finally:
    ocs._hist, ocs.fetch_minutes = orig_hist, orig_fetch

check("oc run_backtest: legacy keys still present", {"trades", "skips", "notes", "params"} <= set(res), list(res))
check("oc run_backtest: additive funnel + cap_removed_by_symbol keys",
      "funnel" in res and "cap_removed_by_symbol" in res, list(res))
fun, tot = res["funnel"], res["funnel"].iloc[-1]
check("oc funnel TOTAL: 8 symbol-days, 2 trades before cap, 1 cap removal, 1 kept",
      (tot["days"], tot["trades_before_cap"], tot["daily_cap_removed"], tot["trades_kept"]) == (8, 2, 1, 1), tot.to_dict())
for reason in ("not_near_pivot", "range_too_small", "no_touch_before_cutoff", "confirm_closed_back",
               "reward_cost_too_small", "ambiguous_bar_skipped"):
    check(f"oc funnel TOTAL counts {reason} once", tot[reason] == 1, tot.to_dict())
check("oc funnel per-symbol rows present", list(fun["symbol"]) == ["AAA", "BBB", "TOTAL"], list(fun["symbol"]))
check("oc funnel AAA: not_near + no_touch + reward_cost, 1 trade before cap",
      (fun.iloc[0]["not_near_pivot"], fun.iloc[0]["no_touch_before_cutoff"], fun.iloc[0]["reward_cost_too_small"],
       fun.iloc[0]["trades_before_cap"]) == (1, 1, 1, 1), fun.iloc[0].to_dict())
check("oc funnel BBB: range + confirm_closed_back + ambiguous, 1 trade before cap",
      (fun.iloc[1]["range_too_small"], fun.iloc[1]["confirm_closed_back"], fun.iloc[1]["ambiguous_bar_skipped"],
       fun.iloc[1]["trades_before_cap"]) == (1, 1, 1, 1), fun.iloc[1].to_dict())
check("oc cap_removed_by_symbol sums to the funnel cap removals",
      sum(res["cap_removed_by_symbol"].values()) == 1, res["cap_removed_by_symbol"])
check("oc trades: exactly the 1 kept WIN, reject_reason blank on a trade",
      len(res["trades"]) == 1 and res["trades"].iloc[0]["status"] == "WIN"
      and res["trades"].iloc[0]["reject_reason"] == "", res["trades"])
sk = res["skips"].set_index("symbol")
check("oc skips legacy shape: no_entry still aggregates the NO_ENTRY sub-reasons",
      sk.loc["AAA", "no_entry"] == 2 and sk.loc["AAA", "not_near_pivot"] == 1
      and sk.loc["BBB", "no_entry"] == 1 and sk.loc["BBB", "ambiguous_bar_skipped"] == 1, res["skips"])

# direct evaluate_day sub-reasons not covered above
r, _ = ocs.evaluate_day(oc_day(DAYS[0], {"09:16": (24980, 25030, 24980, 25028)}), (25000, 25000, 25000), V3, index=True)
check("oc confirm_past_target: fill 25028 already beyond target 25023.6",
      r["status"] == "NO_ENTRY" and r["reject_reason"] == "confirm_past_target", r)
r, why = ocs.evaluate_day(oc_day(DAYS[0]), (26000, 26000, 26000), V3, index=True)
check("oc not_near_pivot reason string unchanged", r is None and why == "not_near_pivot", why)

# ============================================================================ summaries: PF / expectancy / cost sensitivity
t = pd.DataFrame([
    {"status": "WIN", "type": "Index", "est_option_pts": 10.0, "net_opt_pts": 8.0, "pnl_pct": 0.08, "net_pct": float("nan")},
    {"status": "LOSS", "type": "Index", "est_option_pts": -6.0, "net_opt_pts": -8.0, "pnl_pct": -0.06, "net_pct": float("nan")},
    {"status": "WIN", "type": "Stock", "est_option_pts": float("nan"), "net_opt_pts": float("nan"), "pnl_pct": 1.0, "net_pct": 0.98},
])
s = ocs.summarize(t)
check("summarize legacy keys intact", s["trades"] == 3 and s["wins"] == 2 and s["net_opt_pts"] == 0.0, s)
check("cost sensitivity index: 1x = headline 0, 2x = -4, 3x = -8 (2 trades x 2pt cost)",
      (s["net_opt_pts_cost_1x"], s["net_opt_pts_cost_2x"], s["net_opt_pts_cost_3x"]) == (0.0, -4.0, -8.0), s)
check("cost sensitivity stocks: 1x 0.98, 2x 0.96, 3x 0.94",
      all(abs(s[f"net_pct_stocks_cost_{k}x"] - v) < 1e-9 for k, v in ((1, 0.98), (2, 0.96), (3, 0.94))), s)
check("profit factor 8/8 = 1.0", s["profit_factor"] == 1.0, s["profit_factor"])
check("expectancy opt pts = avg net = 0", s["expectancy_opt_pts"] == 0.0 and s["avg_opt_pts"] == 0.0, s)
check("expectancy R is nan without risk_opt (opening trades), not invented", math.isnan(s["expectancy_r"]), s)
check("cost_sensitivity_table labels multipliers",
      list(ocs.cost_sensitivity_table(t)["Cost"]) == ["1x configured cost", "2x configured cost", "3x configured cost"])
check("summarize empty: trades 0 and new keys present as nan",
      ocs.summarize(pd.DataFrame())["trades"] == 0 and math.isnan(ocs.summarize(pd.DataFrame())["profit_factor"]))
check("profit_factor inf with profits and no losses",
      ocs.profit_factor(t.iloc[[0]]) == float("inf"))

# ============================================================================ Renko: presets + scaled brick
LEG = rk.PRESETS["Legacy (fixed 20pt brick)"]
RK2 = rk.PRESETS["Renko v2 (scaled brick, research)"]
check("rk legacy preset is exactly DEFAULTS (fixed 20, filter off, cutoff 11:00)",
      LEG == rk.DEFAULTS and LEG["brick_mode"] == "fixed" and LEG["brick_idx"] == 20.0
      and LEG["min_range_pct"] == 0.0 and LEG["entry_cutoff"] == "11:00", LEG)
check("rk v2: scaled brick 0.08% of spot, min range 0.30%, cutoff 10:59",
      (RK2["brick_mode"], RK2["brick_pct_of_spot"], RK2["min_range_pct"], RK2["entry_cutoff"])
      == ("scaled", 0.08, 0.30, "10:59"), RK2)
check("rk v2 differs from legacy only in brick sizing / range filter / cutoff",
      {k for k in LEG if LEG[k] != RK2[k]} == {"brick_mode", "min_range_pct", "entry_cutoff"},
      {k for k in LEG if LEG[k] != RK2[k]})
check("brick_size fixed: 20 pts on any index", rk.brick_size(LEG, True, 25600) == 20.0 and rk.brick_size(LEG, True, 83000) == 20.0)
check("brick_size scaled: 0.08% of spot (NIFTY ~20.48, SENSEX 66.4)",
      abs(rk.brick_size(RK2, True, 25600) - 20.48) < 1e-9 and abs(rk.brick_size(RK2, True, 83000) - 66.4) < 1e-9)
check("brick_size stock: still brick_pct % of anchor, preset does not change it",
      abs(rk.brick_size(RK2, False, 1000.0) - 2.0) < 1e-9 and RK2["brick_pct"] == LEG["brick_pct"] == 0.2)


def rk_day(sets=None, date="2026-03-02", n=375, anchor=25000.0, hi=25040.0, lo=24980.0, after=25045.0):
    """First 15m: high `hi`, low `lo`, close/anchor `anchor`; from 09:30 flat at `after`. `sets`: {"HH:MM": (o,h,l,c)}."""
    ts = pd.date_range(f"{date} 09:15", periods=n, freq="min")
    df = pd.DataFrame({"ts": ts, "open": anchor, "high": anchor, "low": anchor, "close": anchor})
    df.loc[1, ["high", "low"]] = [hi, lo]
    late = df["ts"].dt.strftime("%H:%M") >= "09:30"
    df.loc[late, ["open", "high", "low", "close"]] = after
    for hm, v in (sets or {}).items():
        i = df.index[df["ts"].dt.strftime("%H:%M") == hm][0]
        df.loc[i, ["open", "high", "low", "close"]] = v
    return df


# scaled brick on a 50,000 index = 40 pts; trigger is the first lattice top above H=50090
r, _ = rk.evaluate_day(rk_day(anchor=50000.0, hi=50090.0, lo=49910.0, after=50050.0), RK2, index=True)
check("rk scaled evaluate: brick 40, trigger_up 50120, range_pct 0.36 recorded",
      r["brick"] == 40.0 and r["trigger_up"] == 50120.0 and abs(r["range_pct"] - 0.36) < 1e-9
      and r["brick_mode"] == "scaled" and r["status"] == "NO_ENTRY", r)
r, _ = rk.evaluate_day(rk_day(anchor=50000.0, hi=50090.0, lo=49910.0, after=50050.0), LEG, index=True)
check("rk legacy evaluate: brick 20, trigger_up 50100 (finer grid on a big index)",
      r["brick"] == 20.0 and r["trigger_up"] == 50100.0 and r["brick_mode"] == "fixed", r)

# ============================================================================ Renko: min-range filter
narrow = rk_day(hi=25025.0, lo=24985.0)                     # range 40 / 25000 = 0.16% < 0.30%
r, _ = rk.evaluate_day(narrow, RK2, index=True)
check("rk range filter: 0.16% range -> RANGE_TOO_SMALL under v2", r["status"] == "RANGE_TOO_SMALL", r)
r, _ = rk.evaluate_day(narrow, LEG, index=True)
check("rk range filter off in legacy: same day is not range-rejected", r["status"] != "RANGE_TOO_SMALL", r["status"])
r, _ = rk.evaluate_day(rk_day(hi=25037.5, lo=24962.5), RK2, index=True)   # range 75 / 25000 = exactly 0.30%
check("rk range filter boundary: exactly 0.30% passes", r["status"] != "RANGE_TOO_SMALL", r)
check("rk RANGE_TOO_SMALL is a skip status", "RANGE_TOO_SMALL" in rk.SKIP_STATUSES)

orig_fetch = rk.ocs.fetch_minutes
try:
    rk.ocs.fetch_minutes = lambda *a, **k: narrow
    res = rk.run_backtest(None, [("TEST", 1, True)], dict(RK2), days=5, pace=0)
finally:
    rk.ocs.fetch_minutes = orig_fetch
check("rk run_backtest counts range_too_small in skips, no trades",
      res["trades"].empty and res["skips"].iloc[0]["range_too_small"] == 1, res["skips"])

# entry cutoff: trigger close on the 11:00 bar is inside legacy (11:00) but outside v2 (10:59)
LEGACY_MODES = {"sl_mode": "brick", "tp_mode": "bricks", "max_stop_bricks": 0}
late_break = rk_day({"11:00": (25050, 25061, 25049, 25060)}, hi=25050.0, lo=24950.0)  # range 0.40% passes filter; trigger_up 25060
r, _ = rk.evaluate_day(late_break, {**RK2, **LEGACY_MODES}, index=True)
check("rk v2 cutoff 10:59: 11:00 breakout is NO_ENTRY", r["status"] == "NO_ENTRY", r["status"])
r, _ = rk.evaluate_day(late_break, {**LEG, **LEGACY_MODES}, index=True)
check("rk legacy cutoff 11:00: 11:00 breakout enters", r["status"] != "NO_ENTRY", r["status"])
r, _ = rk.evaluate_day(rk_day({"10:59": (25050, 25061, 25049, 25060)}, hi=25050.0, lo=24950.0), {**RK2, **LEGACY_MODES}, index=True)
check("rk v2 cutoff 10:59: 10:59 breakout enters", r["status"] != "NO_ENTRY", r["status"])

# ============================================================================ Renko: summary metrics
rt = pd.DataFrame([
    {"status": "WIN", "type": "Index", "est_option_pts": 17.0, "net_opt_pts": 15.0, "risk_opt": 10.0,
     "pnl_pct": 0.1, "net_pct": float("nan")},
    {"status": "LOSS", "type": "Index", "est_option_pts": -10.0, "net_opt_pts": -12.0, "risk_opt": 10.0,
     "pnl_pct": -0.1, "net_pct": float("nan")},
    {"status": "TIMED+", "type": "Index", "est_option_pts": 7.0, "net_opt_pts": 5.0, "risk_opt": 20.0,
     "pnl_pct": 0.05, "net_pct": float("nan")},
])
s = rk.summarize(rt)
check("rk expectancy R = mean(1.5, -1.2, 0.25) = 0.1833", abs(s["expectancy_r"] - 0.55 / 3) < 1e-9, s["expectancy_r"])
check("rk profit factor = 20/12 = 1.667", abs(s["profit_factor"] - 20 / 12) < 1e-9, s["profit_factor"])
check("rk net at 1x cost = 8, at 2x cost = 2 (3 trades x 2pt cost)",
      s["net_opt_pts_cost_1x"] == 8.0 and s["net_opt_pts_cost_2x"] == 2.0, s)
check("rk expectancy opt pts = 8/3", abs(s["expectancy_opt_pts"] - 8 / 3) < 1e-9, s)
check("rk helpers re-exported", rk.profit_factor(rt) == s["profit_factor"] and rk.expectancy_r(rt) == s["expectancy_r"]
      and rk.cost_sensitivity(rt, (1, 2))[2]["net_opt_pts"] == 2.0)

print("\n%d failed" % len(fails) if fails else "\nall passed")
sys.exit(1 if fails else 0)
