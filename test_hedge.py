import sys, datetime as dt, math
import pandas as pd, hedge as hg

# --- pricing sanity
assert abs(hg.bs_price(100, 100, 1, 0.2, "CE", 0.0) - 7.9656) < 0.01          # textbook value
assert abs(hg.bs_price(100, 100, 1, 0.2, "PE", 0.0) - 7.9656) < 0.01
for ty, k in (("CE", 105), ("PE", 95)):
    p = hg.bs_price(100, k, 0.3, 0.27, ty); iv = hg.implied_vol(p, 100, k, 0.3, ty); assert abs(iv - 0.27) < 1e-4, iv
assert hg.implied_vol(0.0, 100, 100, 1, "CE") is None and hg.implied_vol(500, 100, 100, 1, "CE") is None
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
now = dt.datetime(2026, 12, 3, 11, 0, tzinfo=IST)
t = hg.years_to(dt.date(2026, 12, 8), now); assert 0.0135 < t < 0.016
assert hg.years_to(dt.date(2026, 12, 2), now) == 0.0

# --- synthetic NIFTY chain: spot 25500, step 50, lot 65
spot, atm, step, lot = 25500.0, 25500.0, 50, 65
rows = []
for k in range(24800, 26201, 50):
    for ty in ("CE", "PE"):
        intr = hg.intrinsic(ty, k, spot)
        rows.append({"strike": float(k), "type": ty, "symbol": f"NIFTY26D08{k}{ty}", "lot": lot,
                     "ltp": round(intr + 150 * math.exp(-abs(k - spot) / 250), 2)})
ch = pd.DataFrame(rows)
support, resistance = 25200.0, 25900.0
cap = 200000

# long exposure
rws, pay = hg.build_structures(ch, spot, atm, step, support, resistance, "BEARISH", "long", cap)
names = [r["Structure"] for r in rws]; print(names)
assert "Protective PE (ATM)" in names and "Collar (PE support + CE resistance)" in names and "Bear call spread (credit)" in names
assert "Bull put spread (credit)" not in names and not any("Protective CE" in n for n in names)
by = {r["Structure"]: r for r in rws}
pe_atm = ch[(ch.type == "PE") & (ch.strike == atm)].ltp.iloc[0]
p = by["Protective PE (ATM)"]
assert p["Net premium / lot"] == round(pe_atm * lot, 0) and p["Max loss / lot (alone)"] == round(pe_atm * lot, 0)
assert p["Lots in capital"] == int(cap // (pe_atm * lot))
# protective PE with 1 lot long: worst case = premium (at ATM strike) ; limited
assert abs(p["Worst case with 1 lot exposure"] - round(pe_atm * lot, 0)) <= 1
# collar alone has unlimited loss (short CE), but is sized on the combined worst case
c = by["Collar (PE support + CE resistance)"]
assert c["Max loss / lot (alone)"] == "unlimited" and c["Risk basis"].startswith("worst case") and c["Lots in capital"] >= 0
assert c["Worst case with 1 lot exposure"] > 0
# collar combined floor: spot->support loss + net debit
pe_s = ch[(ch.type == "PE") & (ch.strike == support)].ltp.iloc[0]; ce_r = ch[(ch.type == "CE") & (ch.strike == resistance)].ltp.iloc[0]
expect = ((spot - support) + (pe_s - ce_r)) * lot
assert abs(c["Worst case with 1 lot exposure"] - expect) <= 1, (c["Worst case with 1 lot exposure"], expect)
# credit spread: defined risk = width - credit
bc = by["Bear call spread (credit)"]
ce_up = ch[(ch.type == "CE") & (ch.strike == resistance)].ltp.iloc[0]; ce_up2 = ch[(ch.type == "CE") & (ch.strike == resistance + 100)].ltp.iloc[0]
assert abs(bc["Max loss / lot (alone)"] - ((100 - (ce_up - ce_up2)) * lot)) <= 1 and bc["Net premium / lot"] < 0
# scenarios: protective PE + long exposure is flat-ish on a crash, and hedge alone gains
sc = hg.scenario_table(pay, spot, "long", lot); print(sc[["Structure", "-3%", "0%", "+3%"]].to_string())
r_ = sc[sc.Structure == "Protective PE (ATM)"].iloc[0]; assert r_["-3%"] > -1.1 * pe_atm * lot and r_["+3%"] > r_["0%"]
alone = hg.scenario_table(pay, spot, None, lot); assert alone[alone.Structure == "Protective PE (ATM)"]["-3%"].iloc[0] > 0

# short exposure mirrors
rws2, _ = hg.build_structures(ch, spot, atm, step, support, resistance, "BULLISH", "short", cap)
n2 = [r["Structure"] for r in rws2]; assert "Protective CE (ATM)" in n2 and "Bull put spread (credit)" in n2 and not any("Protective PE" in n for n in n2)
# no exposure + neutral: both families and both credit spreads
rws3, _ = hg.build_structures(ch, spot, atm, step, support, resistance, "NEUTRAL / RANGE", None, cap)
n3 = [r["Structure"] for r in rws3]; assert "Protective PE (ATM)" in n3 and "Protective CE (ATM)" in n3 and "Bull put spread (credit)" in n3 and "Bear call spread (credit)" in n3
assert [r for r in rws3 if r["Structure"].startswith("Collar")][0]["Lots in capital"] == 0     # unlimited alone and no exposure: cannot size
# wall too close to ATM falls back to 3 strikes
r4, _ = hg.build_structures(ch, spot, atm, step, 25480.0, 25520.0, "BEARISH", "long", cap)
assert "BUY 25350 PE" in [x for x in r4 if x["Structure"].startswith("Protective PE (at")][0]["Legs"]

# --- calendar
t_n, t_f = 0.015, 0.06
iv = 0.16
near = hg.bs_price(spot, 25500, t_n, iv, "PE"); far = hg.bs_price(spot, 25500, t_f, iv, "PE")
cal = hg.calendar_spread("PE", 25500, near, far, spot, t_n, t_f, lot, cap)
assert abs(cal["iv_far"] - 16.0) < 0.2 and abs(cal["iv_near"] - 16.0) < 0.2
assert abs(cal["debit"] - (far - near)) < 0.01
assert cal["lots"] == cal["lots_by_budget"] == int(cap // cal["max_loss_per_lot"])   # v2 key kept, budget-only
assert cal["lots_recommended"] == int(0.10 * cap // cal["max_loss_per_lot"])          # v3: 10% risk cap
sc = cal["scenarios"]; print(sc)
assert sc["0%"] > 0 and sc["0%"] > sc["-3%"] and sc["0%"] > sc["+3%"]               # best near the strike
assert sc["-3%"] >= -cal["max_loss_per_lot"] - 1 and sc["+3%"] >= -cal["max_loss_per_lot"] - 1   # loss capped near the debit
assert hg.calendar_spread("PE", 25500, near, far, spot, t_f, t_n, lot, cap) is None
print("HEDGE TESTS OK")

# --- recommend()
rws, pay = hg.build_structures(ch, spot, atm, step, support, resistance, "BEARISH", "long", cap)
notional = spot * lot
r1 = hg.recommend(rws, pay, spot, lot, "long", notional, 200000)
assert r1["status"] == "ok" and r1["hedge_lots"] == 1 and r1["name"] == "Protective PE (ATM)", r1.get("name")
assert r1["cost"] == round(pe_atm * lot, 0) and abs(r1["worst_hedged"] - r1["cost"]) <= 1
assert r1["worst_unhedged"] == round(notional * 0.10, 0) and r1["alt"] is not None and r1["alt"]["cost"] <= r1["cost"]
sc = r1["scenarios"]; assert list(sc.index) == ["Without hedge", "With hedge"] and sc.loc["With hedge", "-3%"] > sc.loc["Without hedge", "-3%"]
assert sc.loc["Without hedge", "0%"] == 0 and sc.loc["With hedge", "0%"] == -r1["cost"]
# smaller budget forces a cheaper hedge (collar has the smallest worst case among the cheap ones)
r2 = hg.recommend(rws, pay, spot, lot, "long", notional, 5000)
assert r2["status"] == "ok" and r2["name"].startswith("Collar") and r2["cost"] <= 5000, r2.get("name")
# 2 lakh exposure is a fraction of a lot: say so, do not build a trade
r3 = hg.recommend(rws, pay, spot, lot, "long", 200000, 200000)
assert r3["status"] == "too_small" and r3["coverage"] > 8 and r3["one_lot_cost"] > 0
# 3 lots of exposure -> 3 lots of hedge, cost x3
r4 = hg.recommend(rws, pay, spot, lot, "long", 3 * notional, 200000)
assert r4["hedge_lots"] == 3 and r4["cost"] == 3 * round(pe_atm * lot, 0) or abs(r4["cost"] - 3 * pe_atm * lot) <= 2
# nothing affordable
r5 = hg.recommend([x for x in rws if x["Structure"].startswith("Protective")], pay, spot, lot, "long", notional, 100)
assert r5["status"] == "over_budget" and r5["cheapest_cost"] > 100
# short exposure uses calls
rs, ps = hg.build_structures(ch, spot, atm, step, support, resistance, "BULLISH", "short", cap)
r6 = hg.recommend(rs, ps, spot, lot, "short", notional, 200000); assert r6["status"] == "ok" and "CE" in r6["legs"] and r6["scenarios"].loc["With hedge", "+3%"] > r6["scenarios"].loc["Without hedge", "+3%"]
assert hg.recommend(rws, pay, spot, lot, None, notional, 1000)["status"] == "no_exposure"
print("RECOMMEND TESTS OK")

# --- adjustment / kinds / wall strikes
dn, up = hg.wall_strikes(ch, spot, atm, step, support, resistance); assert (dn, up) == (25200.0, 25900.0)
rws, pay = hg.build_structures(ch, spot, atm, step, support, resistance, "NEUTRAL / RANGE", "long", cap)
for r in rws:
    k = hg.kind_of(r["Structure"]); assert k in hg.MARGIN_HINT, r["Structure"]
    txt = hg.adjustment(r["Structure"], r["_legs"], spot); assert "Index" in txt and "expiry" in txt.lower() and len(txt) > 40, txt
byn = {r["Structure"]: r for r in rws}
assert "26,000" not in hg.adjustment("Protective PE (ATM)", byn["Protective PE (ATM)"]["_legs"], spot)
assert "25,892" in hg.adjustment("Protective PE (ATM)", byn["Protective PE (ATM)"]["_legs"], spot) or "25,882" in hg.adjustment("Protective PE (ATM)", byn["Protective PE (ATM)"]["_legs"], spot)   # 25500*1.015 = 25,882.5
assert hg.kind_of("Calendar PE 25500") == "Calendar" and "25,245" in hg.adjustment("Calendar PE", [{"strike": 25500.0}], spot, 25500.0)
print("ADJUST TESTS OK")

# --- calendar v3: risk sizing, friction, IV term structure, dedupe, no-trade gate, OI mismatch
# screenshot case: debit ~Rs6,497/lot, Rs1L budget -> 1 lot recommended (<=10% at risk), NOT ~15 lots / 97%
near_s = hg.bs_price(25750, 25750, 4 / 365, 0.13, "CE"); far_s = near_s + 6497 / lot
cal_s = hg.calendar_spread("CE", 25750, near_s, far_s, 25750, 4 / 365, 11 / 365, lot, 100000)
assert cal_s["debit_per_lot"] == 6497 and cal_s["lots_by_budget"] >= 14, cal_s
assert cal_s["lots_recommended"] == 1 and cal_s["capital_at_risk_recommended"] <= 10000, cal_s
assert cal_s["max_loss_per_lot"] == cal_s["debit_per_lot"] + cal_s["friction_per_lot"] > cal_s["debit_per_lot"]
# friction is deducted from every scenario, gross kept separately
assert cal_s["friction_per_lot"] > 0 and cal_s["friction_charges_per_lot"] > 0
for lbl in cal_s["scenarios"]:
    assert cal_s["scenarios_before_friction"][lbl] - cal_s["scenarios_after_friction"][lbl] == cal_s["friction_per_lot"]
    assert cal_s["scenarios"][lbl] == cal_s["scenarios_after_friction"][lbl]
# quoted bid/ask drives spread friction: (2 + 4) pts round trip x lot, charges overridden off
f_q = hg.calendar_spread("CE", 25750, near_s, far_s, 25750, 4 / 365, 11 / 365, lot, 100000, charges_per_lot=0,
                         near_bid=near_s - 1, near_ask=near_s + 1, far_bid=far_s - 2, far_ask=far_s + 2)
assert f_q["friction_per_lot"] == 6 * lot and "bid/ask" in f_q["friction_source"], f_q["friction_source"]
f_0 = hg.calendar_spread("CE", 25750, near_s, far_s, 25750, 4 / 365, 11 / 365, lot, 100000,
                         charges_per_lot=0, friction_pts_per_leg=0)
assert f_0["friction_per_lot"] == 0 and f_0["scenarios"] == f_0["scenarios_before_friction"]
# too_big: 1 lot fits the Rs50k budget but not the 10% (Rs5k) risk cap -> no trade, with reason
cal_big = hg.calendar_spread("CE", 25750, near_s, far_s, 25750, 4 / 365, 11 / 365, lot, 50000)
assert cal_big["lots_by_budget"] >= 1 and cal_big["lots_recommended"] == 0 and cal_big["sizing_status"] == "too_big"
assert "risk cap" in cal_big["sizing_reason"]
cand_s = {"name": "Calendar CE 25750 (ATM)", "type": "CE", "strike": 25750,
          "near_expiry": dt.date(2026, 12, 22), "far_expiry": dt.date(2026, 12, 29), "cal": cal_s}
r_ok = hg.recommend_calendar([cand_s], 100000, oi_view={"direction": "BULLISH", "strength": "Strong"})
assert r_ok["status"] == "ok" and r_ok["best"]["cal"]["lots_recommended"] == 1, r_ok["status"]
assert "BULLISH" in r_ok["oi_mismatch_warning"] and "range" in r_ok["oi_mismatch_warning"]
assert hg.recommend_calendar([cand_s], 100000, oi_view={"direction": "NEUTRAL / RANGE", "strength": "Strong"})["oi_mismatch_warning"] == ""
assert hg.recommend_calendar([cand_s], 100000, oi_view={"direction": "BULLISH", "strength": "Weak"})["oi_mismatch_warning"] == ""
r_big = hg.recommend_calendar([cand_s], 50000)
assert r_big["status"] == "too_big" and r_big["best"] is None and "NO TRADE" in r_big["reason"], r_big
assert hg.recommend_calendar([cand_s], 1000)["status"] == "over_budget"
# configurable risk cap: 50% of Rs1L allows more lots, still capped by the cap not the budget
assert hg.calendar_spread("CE", 25750, near_s, far_s, 25750, 4 / 365, 11 / 365, lot, 100000,
                          max_risk_pct=50)["lots_recommended"] == int(50000 // cal_s["max_loss_per_lot"])

# IV term structure: far IV >> near IV warns; flat IV does not
near_lo = hg.bs_price(spot, 25500, t_n, 0.10, "CE"); far_hi = hg.bs_price(spot, 25500, t_f, 0.16, "CE")
cal_iv = hg.calendar_spread("CE", 25500, near_lo, far_hi, spot, t_n, t_f, lot, cap)
assert cal_iv["iv_warning"] and cal_iv["iv_spread_pts"] > 5 and "paying up" in cal_iv["iv_warning_text"], cal_iv
assert not cal["iv_warning"] and cal["iv_warning_text"] == ""   # flat 16% IV calendar above

def mkcand(name, ty, strike, far_exp, max_loss, scen, friction=300, iv_spread=0.0):
    return {"name": name, "type": ty, "strike": strike, "near_expiry": dt.date(2026, 12, 22), "far_expiry": far_exp,
            "cal": {"type": ty, "strike": strike, "debit_per_lot": max_loss - friction, "friction_per_lot": friction,
                    "max_loss_per_lot": max_loss, "iv_near": 12.0, "iv_far": 12.0 + iv_spread,
                    "iv_spread_pts": iv_spread, "iv_warning": iv_spread > 0.5, "iv_warning_text": "x" if iv_spread > 0.5 else "",
                    "scenarios": scen, "scenarios_after_friction": scen,
                    "score_per_rupee_at_risk": sum(scen[k] for k in ("-1%", "0%", "+1%")) / 3 / max_loss}}

good = {"-3%": -4000, "-2%": -2000, "-1%": -500, "0%": 4000, "+1%": -500, "+2%": -2000, "+3%": -4000}  # avg 1000
# dedupe: CE/PE same strike+expiries collapse to the cheaper one; a different far expiry survives
ce_c = mkcand("Calendar CE 25750", "CE", 25750, dt.date(2026, 12, 29), 6800, good)
pe_c = mkcand("Calendar PE 25750", "PE", 25750, dt.date(2026, 12, 29), 6500, good)
ce_far2 = mkcand("Calendar CE 25750 far2", "CE", 25750, dt.date(2027, 1, 5), 9000, good)
kept, removed, note = hg.dedupe_calendars([ce_c, pe_c, ce_far2])
assert removed == 1 and [c["name"] for c in kept] == ["Calendar PE 25750", "Calendar CE 25750 far2"] and "duplicate" in note
r_dd = hg.recommend_calendar([ce_c, pe_c], 100000)
assert r_dd["duplicates_removed"] == 1 and r_dd["best"]["type"] == "PE" and r_dd["alt"] is None
# no-trade gate: best avg after friction ~0 (score < 10% of max loss) -> NO TRADE, not the least-bad calendar
flat = {"-3%": -4000, "-2%": -2000, "-1%": -100, "0%": 200, "+1%": -100, "+2%": -2000, "+3%": -4000}
r_nt = hg.recommend_calendar([mkcand("Calendar CE 25750", "CE", 25750, dt.date(2026, 12, 29), 6500, flat)], 100000)
assert r_nt["status"] == "no_trade" and r_nt["best"] is None and "NO TRADE" in r_nt["reason"], r_nt
assert r_nt["best_candidate"] is not None and r_nt["best_score"] < r_nt["min_score"] == hg.CAL_MIN_SCORE
# ...but the same candidate passes with an explicitly lowered threshold, and a good one passes by default
assert hg.recommend_calendar([mkcand("Calendar CE 25750", "CE", 25750, dt.date(2026, 12, 29), 6500, flat)],
                             100000, min_score=-0.01)["status"] == "ok"
assert hg.recommend_calendar([pe_c], 100000)["status"] == "ok"
# IV penalty in ranking: identical economics, far-IV-inflated one (different far expiry) ranks second
iv_bad = mkcand("Calendar CE 25750 iv", "CE", 25750, dt.date(2027, 1, 5), 6500, good, iv_spread=6.0)
r_iv = hg.recommend_calendar([iv_bad, pe_c], 100000)
assert r_iv["status"] == "ok" and r_iv["best"]["name"] == "Calendar PE 25750", r_iv["best"]["name"]
assert r_iv["alt"]["cal"]["iv_penalty"] > 0 and r_iv["alt"]["cal"]["ranking_score"] < r_iv["alt"]["cal"]["score_per_rupee_at_risk"]
# backward compatibility: all v2 candidate keys still present
for key in ("type", "strike", "debit_per_lot", "debit", "iv_near", "iv_far", "lots", "max_loss_per_lot", "scenarios", "pnl"):
    assert key in cal_s, key
print("CALENDAR V3 TESTS OK")
