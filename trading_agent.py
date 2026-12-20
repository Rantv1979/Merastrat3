#!/usr/bin/env python3
"""
Paper-only helper agent: an offline demo and a trade-history report. Nothing else.

    python trading_agent.py demo                 # synthetic prices, no network, no login
    python trading_agent.py unified-demo         # 4 synthetic days, regime router
    python trading_agent.py scanner-demo         # synthetic sector scan -> OI -> paper intent
    python trading_agent.py board-demo           # synthetic Signal Board (tabulated + alerts)
    python trading_agent.py report --csv FILE    # audit an exported trade-history CSV

What this is NOT (v2 honesty fix -- the README used to promise more than existed):
  * There is no `run` command, no live-data mode and no AI veto. Those are NOT implemented.
  * It never sends a broker order, never asks for or reads credentials, and makes no network calls.
  * Paper trading / research only. Nothing here is financial advice.

The demo exercises the shared measurement/risk modules (execution.py for bid/ask fills, friction and
charges; risk_budget.py for correlated-index and daily-loss checks) on made-up numbers, so the cost
and risk rules can be eyeballed without a login. The report summarises a CSV of closed paper trades
and labels small samples as what they are: insufficient / unproven, not evidence of edge.
"""
import argparse
import csv
import math
import os
import statistics
import sys

BANNER = "PAPER ONLY -- synthetic/demo data, no broker orders, no network, no login. Not financial advice."


# --------------------------------------------------------------------------- small helpers
def _as_float(value, keys=()):
    """Best-effort float from a number, a dict, a tuple/list, or an object with attributes.

    execution.py / risk_budget.py are shared modules; their helpers may return a plain float or a
    small record. The demo should display either without caring which."""
    if value is None:
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    if isinstance(value, dict):
        for k in keys:
            if k in value:
                got = _as_float(value[k], keys)
                if got is not None:
                    return got
        # last resort: a single numeric value in the dict
        nums = [float(v) for v in value.values() if isinstance(v, (int, float)) and not isinstance(v, bool)]
        return nums[0] if len(nums) == 1 else None
    if isinstance(value, (list, tuple)):
        for item in value:
            got = _as_float(item, keys)
            if got is not None:
                return got
        return None
    for k in keys:
        if hasattr(value, k):
            got = _as_float(getattr(value, k), keys)
            if got is not None:
                return got
    return None


def _fmt(value, suffix=""):
    return "n/a" if value is None else f"{value:,.2f}{suffix}"


# --------------------------------------------------------------------------- demo
def _quote_row(bid, ask, ltp):
    """A synthetic quote row carrying every common key spelling, so execution.py finds what it needs."""
    return {
        "bid": bid, "ask": ask, "ltp": ltp, "last_price": ltp,
        "best_bid": bid, "best_ask": ask, "bid_price": bid, "ask_price": ask,
        "depth": {"buy": [{"price": bid, "quantity": 1}], "sell": [{"price": ask, "quantity": 1}]},
    }


def _call_check(risk_budget, open_calls, closed_today, index, direction):
    """risk_budget.check_new_call(...) -> (allowed: bool, reason: str), per the shared spec."""
    result = risk_budget.check_new_call(open_calls, closed_today, index, direction)
    if isinstance(result, (list, tuple)) and len(result) >= 2:
        return bool(result[0]), str(result[1])
    if isinstance(result, dict):
        allowed = result.get("allowed", result.get("ok", result.get("passed", False)))
        return bool(allowed), str(result.get("reason", ""))
    allowed = getattr(result, "allowed", getattr(result, "ok", getattr(result, "passed", None)))
    if allowed is not None:
        return bool(allowed), str(getattr(result, "reason", ""))
    return bool(result), ""


def _open_call(index, direction):
    return {"index": index, "direction": direction, "status": "OPEN", "setup": "Momentum",
            "type": "CE" if direction == "BULLISH" else "PE", "pnl_r": 0.0, "pnl_net_per_lot": 0.0}


def _closed_call(index, pnl_r, pnl_net):
    return {"index": index, "direction": "BULLISH", "status": "SL HIT", "setup": "Momentum",
            "type": "CE", "pnl_r": pnl_r, "net_r": pnl_r, "r_multiple": pnl_r,
            "pnl": pnl_net, "pnl_net": pnl_net, "pnl_net_per_lot": pnl_net, "net_pnl": pnl_net}


def cmd_demo(_args):
    print("=" * 78)
    print("trading_agent.py demo")
    print(BANNER)
    print("=" * 78)
    try:
        import execution
        import risk_budget
    except ImportError as exc:
        print(f"\nCannot run the demo: a shared module is missing ({exc}).", file=sys.stderr)
        print("The demo needs execution.py (bid/ask fills, friction, charges) and risk_budget.py "
              "(correlated-index / daily-loss checks) next to this file.", file=sys.stderr)
        print("No network was used and nothing was traded. `report` works without those modules.",
              file=sys.stderr)
        return 2

    # ---- 1. fills pay the spread: buy at the ask, sell at the bid (never at LTP) ----
    entry_row = _quote_row(bid=99.25, ask=100.75, ltp=100.0)
    exit_row = _quote_row(bid=99.25, ask=100.75, ltp=100.0)   # same quote: isolates pure friction
    print("\n1) Fills pay the spread (synthetic quote: bid 99.25 / ask 100.75 / LTP 100.00)")
    entry = _as_float(execution.entry_fill(entry_row), ("price", "fill", "fill_price", "entry", "ask"))
    exit_ = _as_float(execution.exit_fill(exit_row), ("price", "fill", "fill_price", "exit", "bid"))
    print(f"   entry fill (buy at ask) : {_fmt(entry)}   <- not the LTP of 100.00")
    print(f"   exit fill  (sell at bid): {_fmt(exit_)}   <- not the LTP of 100.00")
    if entry is not None and exit_ is not None:
        print(f"   price P&L at unchanged LTP: {exit_ - entry:+.2f} per unit "
              f"(the round-trip spread, paid before charges)")

    # ---- 2. friction, and what happens if friction is worse than assumed ----
    print("\n2) Round-trip friction and sensitivity (if the edge dies at 2x friction, it was never edge)")
    qty = 65
    try:
        friction_raw = execution.round_trip_friction(entry_row, exit_row, qty=qty)
    except TypeError:
        friction_raw = execution.round_trip_friction(entry_row, exit_row)
    friction = _as_float(friction_raw,
                         ("total_per_unit", "friction", "total", "round_trip_friction", "cost", "per_unit"))
    print(f"   round-trip friction per unit (qty {qty}): {_fmt(friction)}")
    sensitivity = None
    for call in (lambda: execution.friction_sensitivity(entry_row, exit_row, qty=qty),
                 lambda: execution.friction_sensitivity(entry_row, exit_row),
                 lambda: execution.friction_sensitivity(entry, exit_),
                 lambda: execution.friction_sensitivity(friction)):
        try:
            sensitivity = call()
            break
        except TypeError:
            continue
    shown = False
    if isinstance(sensitivity, dict) and sensitivity:
        for mult in sorted(sensitivity, key=lambda k: str(k)):
            val = _as_float(sensitivity[mult], ("total_per_unit", "friction", "total", "cost", "pnl", "net"))
            print(f"   friction x{mult}: {_fmt(val)} per unit")
            shown = True
    elif isinstance(sensitivity, (list, tuple)) and sensitivity:
        for i, item in enumerate(sensitivity, 1):
            val = _as_float(item, ("total_per_unit", "friction", "total", "cost", "pnl", "net"))
            print(f"   friction x{i}: {_fmt(val)} per unit")
            shown = True
    if not shown and friction is not None:
        for mult in (1, 2, 3):
            print(f"   friction x{mult}: {friction * mult:,.2f} per unit")
    charges = None
    for call in (lambda: execution.estimate_charges(entry, exit_, qty),
                 lambda: execution.estimate_charges(entry_row, exit_row, qty),
                 lambda: execution.estimate_charges(entry, exit_, qty=qty)):
        try:
            charges = _as_float(call(), ("total", "charges", "total_charges", "cost", "amount"))
            break
        except TypeError:
            continue
    print(f"   estimated charges for qty {qty}: {_fmt(charges)} "
          f"(entry {_fmt(entry)} -> exit {_fmt(exit_)})")

    # ---- 3. correlated indices are one bet, not diversification ----
    print("\n3) Correlated-group cap (NIFTY and SENSEX are ~the same bet)")
    try:
        cfg = risk_budget.RiskConfig()
        print(f"   risk config: {cfg}")
    except Exception as exc:  # config shape is risk_budget's business; the checks below are the point
        print(f"   risk config: (could not instantiate defaults: {exc})")
    allowed, reason = _call_check(risk_budget, [_open_call("NIFTY", "BULLISH")], [], "SENSEX", "BULLISH")
    print(f"   NIFTY BULLISH already open -> new SENSEX BULLISH call: "
          f"{'ALLOWED' if allowed else 'BLOCKED'}" + (f" -- {reason}" if reason else ""))
    allowed2, reason2 = _call_check(risk_budget, [_open_call("NIFTY", "BULLISH")], [], "BANKNIFTY", "BULLISH")
    print(f"   NIFTY BULLISH already open -> new BANKNIFTY BULLISH call: "
          f"{'ALLOWED' if allowed2 else 'BLOCKED'}" + (f" -- {reason2}" if reason2 else "")
          + "  (different correlated group)")

    # ---- 4. daily-loss stop ----
    print("\n4) Daily-loss stop (a bad day ends; it does not get averaged down)")
    closed_today = [_closed_call("NIFTY", -1.0, -1625.0), _closed_call("BANKNIFTY", -1.0, -1625.0),
                    _closed_call("SENSEX", -1.0, -1625.0), _closed_call("BANKEX", -1.0, -1625.0)]
    allowed3, reason3 = _call_check(risk_budget, [], closed_today, "NIFTY", "BULLISH")
    print(f"   after {len(closed_today)} closed losers today "
          f"({sum(c['pnl_r'] for c in closed_today):+.1f}R, "
          f"{sum(c['pnl_net_per_lot'] for c in closed_today):+,.0f} net/lot) "
          f"-> new NIFTY BULLISH call: {'ALLOWED' if allowed3 else 'BLOCKED'}"
          + (f" -- {reason3}" if reason3 else ""))

    # ---- 5. time stop illustration ----
    print("\n5) Time stop illustration (Momentum: 60 minutes, then out whatever the P&L)")
    print("   10:00  Momentum call opened (paper) at the ask, 100.75")
    print("   10:30  premium drifting sideways; theta is bleeding, no target/stop hit")
    print("   11:00  60-minute time stop reached -> closed at the bid, whatever it is.")
    print("          A momentum thesis that has not worked in an hour is not momentum any more;")
    print("          holding on only pays theta/IV-crush for a view the market already rejected.")

    print("\nDemo finished. Paper only: no orders were sent, no network was used, no login happened.")
    return 0


# --------------------------------------------------------------------------- unified demo
def cmd_unified_demo(_args):
    """Four synthetic days through the Unified Regime-Adaptive router. No network/login."""
    try:
        from unified_strategy import Signal, UnifiedInputs, decide, format_decision
    except Exception as exc:
        print(f"\nCannot run unified-demo: unified_strategy.py missing ({exc}).", file=sys.stderr)
        return 1
    print("=" * 78)
    print("trading_agent.py unified-demo -- Unified Regime-Adaptive (URA)")
    print(BANNER)
    print("Combining losing strategies does not create edge. Each setup trades ONLY")
    print("in its regime; conflicts resolve to NO-TRADE. Default state is NO-TRADE.")
    print("=" * 78)
    scenarios = [
        ("Day 1: TREND UP -- expansion, VWAP/breadth/sectors agree",
         UnifiedInputs(first15_range_pct=0.55, expected_day_range_pct=0.9, vwap_slope_pct=0.12,
                       breadth_pct_long=72, sector_agreement=0.6, india_vix=13, iv_percentile=40,
                       dte=3, spread_pct=0.4, oi_bias=0.5, breakeven_move_pct=0.25,
                       capital=500000, max_loss_per_lot=2500,
                       momentum=Signal(1, 0.85), renko=Signal(1, 0.7))),
        ("Day 2: RANGE -- small range, flat VWAP, balanced breadth",
         UnifiedInputs(first15_range_pct=0.15, expected_day_range_pct=0.8, vwap_slope_pct=0.01,
                       breadth_pct_long=50, india_vix=12, iv_percentile=35, dte=4, spread_pct=0.4,
                       breakeven_move_pct=0.15, capital=500000, max_loss_per_lot=2000,
                       fib=Signal(1, 0.8))),
        ("Day 3: VOLATILE / EVENT -- high VIX, extreme IV, big gap",
         UnifiedInputs(gap_pct=0.9, event_day=True, india_vix=26, iv_percentile=90,
                       first15_range_pct=0.8, expected_day_range_pct=1.4, breadth_pct_long=70,
                       spread_pct=0.8, dte=2, breakeven_move_pct=0.4,
                       capital=500000, max_loss_per_lot=3000, momentum=Signal(1, 0.85))),
        ("Day 4: CONFLICTING -- expansion but breadth/sectors disagree",
         UnifiedInputs(first15_range_pct=0.55, expected_day_range_pct=0.9, vwap_slope_pct=0.12,
                       breadth_pct_long=35, sector_agreement=-0.5, momentum=Signal(1, 0.9))),
    ]
    for title, inp in scenarios:
        print(f"\n{title}")
        print(format_decision(decide(inp)))
    print("\nPaper only: no orders were sent, no network was used, no login happened.")
    print("Profitability is UNPROVEN until >=200 forward paper trades under frozen rules.")
    return 0


# --------------------------------------------------------------------------- scanner demo
def cmd_scanner_demo(_args):
    """Synthetic 09:15 sector scan -> >2% picks -> OI levels -> 1st-OTM paper intent.

    Exercises nse_data demo fixtures (labelled DEMO, no network call is made),
    sector_scanner, oi_levels and unified_adapter on made-up numbers."""
    try:
        import nse_data
        from sector_scanner import StockRow, rank_sectors, select_movers
        from oi_levels import make_snapshot, momentum_direction, build_paper_intent
        from unified_adapter import to_unified_fields
    except Exception as exc:
        print(f"\nCannot run scanner-demo: a v5 module is missing ({exc}).", file=sys.stderr)
        return 1
    print("=" * 78)
    print("trading_agent.py scanner-demo -- sector scanner + OI levels (v5)")
    print(BANNER)
    print("Heatmap below is the DEMO fixture from nse_data.py, not live NSE data.")
    print("=" * 78)

    ranking = rank_sectors(nse_data.demo_sector_rows())
    print("\n1) Sector heatmap at 09:15 (DEMO data), ranked by move + breadth")
    for sector in ranking.ranked:
        breadth = (f"{sector.advances} up / {sector.declines} down"
                   if sector.advances is not None else "breadth n/a")
        print(f"   {sector.name:<16} {sector.pct_change:+.2f}%  {breadth:<14} {sector.direction}")

    stocks = [
        StockRow("DEMOIT1", sector="IT", last=4231.5, pct_change=3.21, volume=2210000, rvol=2.1),
        StockRow("DEMOIT2", sector="IT", last=1898.0, pct_change=2.40, volume=3100000, rvol=1.4),
        StockRow("DEMOIT3", sector="IT", last=545.0, pct_change=1.20, volume=900000, rvol=1.1),
        StockRow("DEMOBANK1", sector="BANK", last=1745.0, pct_change=2.05, volume=2800000, rvol=0.9),
        StockRow("DEMOREAL1", sector="REALTY", last=826.2, pct_change=-2.80, volume=1400000, rvol=1.9),
        StockRow("DEMOFMCG1", sector="FMCG", last=512.0, pct_change=3.50, volume=5000000, rvol=2.5),
    ]
    picks = select_movers(ranking, stocks, threshold_pct=2.0, snapshot_time="09:15")
    print("\n2) Stocks already >2% inside a trending sector, same direction (09:15 snapshot)")
    for pick in picks:
        print(f"   {pick.direction:<5} {pick.symbol:<10} {pick.pct_change:+.2f}%  "
              f"score {pick.score:.2f}")
        print(f"         {pick.reason}")
    print("   (DEMOIT3 is below 2% and DEMOFMCG1's sector is flat -- both ignored.)")

    spot = 26120.0
    def row(strike, typ, oi, oi_chg, bid, ask, delta):
        mid = (bid + ask) / 2
        return {"strike": strike, "type": typ, "symbol": f"NIFTY{int(strike)}{typ}",
                "lot": 65, "ltp": mid, "oi": oi, "oi_chg": oi_chg, "volume": 100000,
                "bid": bid, "ask": ask, "spread_pct": (ask - bid) / mid * 100,
                "iv_pct": 12.5, "delta": delta}
    chain = [
        row(25900, "PE", 1000000, 120000, 42.0, 42.6, -0.22),
        row(26000, "PE", 1800000, 300000, 68.0, 68.8, -0.34),
        row(26100, "PE", 700000, 80000, 105.0, 106.2, -0.46),
        row(26200, "PE", 500000, 20000, 152.0, 153.5, -0.58),
        row(26100, "CE", 600000, 40000, 138.0, 139.4, 0.55),
        row(26200, "CE", 800000, 60000, 118.0, 119.5, 0.44),
        row(26300, "CE", 1500000, 100000, 82.0, 82.9, 0.33),
        row(26400, "CE", 900000, 50000, 54.0, 54.7, 0.23),
    ]
    snapshot = make_snapshot(chain, spot, index="NIFTY", source="DEMO")
    levels = snapshot.levels
    momentum = momentum_direction(spot, vwap=26080, open_price=26050,
                                  oi_change_bias=levels.oi_change_bias)
    print(f"\n3) NIFTY OI levels (synthetic chain, spot {spot:g})")
    print(f"   support {levels.support:g} (max PE OI below spot)   "
          f"resistance {levels.resistance:g} (max CE OI above spot)")
    print(f"   PCR {levels.pcr:.2f}   max pain {levels.max_pain:g}   "
          f"OI-change bias {levels.oi_change_bias:+.2f}")
    print(f"   momentum: {momentum.direction} -- " + "; ".join(momentum.reasons))

    intent = build_paper_intent(chain, spot, momentum.direction, snapshot=snapshot,
                                expected_move_pct=1.2, qty=65)
    print("\n4) 1st-OTM paper intent (entry at the ask, never LTP; NOT an order)")
    if intent.ok:
        print(f"   {intent.status}: BUY {intent.symbol} ({intent.option_type} "
              f"{intent.strike:g}) at ask {intent.entry_price:g}")
        print(f"   stop premium {intent.stop_premium:g} | target premium "
              f"{intent.target_premium:g} ({intent.reward_risk:.2f}R) | "
              f"invalidation {intent.invalidation_level:g} | time stop "
              f"{intent.time_stop_min} min | square-off {intent.square_off} IST")
    else:
        print(f"   {intent.status}: no paper trade")
    for reason in intent.reasons:
        print(f"   - {reason}")
    for veto in intent.vetoes:
        print(f"   VETO: {veto}")

    fields = to_unified_fields(ranking, snapshot)
    print("\n5) Unified router inputs from scanner + OI (unified_adapter)")
    print("   " + ", ".join(f"{k}={v:g}" for k, v in fields.items()))
    print("\nPaper only: no orders were sent, no network was used, no login happened.")
    print("Profitability is UNPROVEN until >=200 forward paper trades under frozen rules.")
    return 0


# --------------------------------------------------------------------------- report
# Liberal column matching: normalise headers to lowercase alphanumerics, then try these spellings.
_R_COLUMNS = ("pnlr", "rmultiple", "netr", "r", "expectancyr", "pnlrmultiple", "realisedr", "realizedr")
_CURRENCY_COLUMNS = ("pnlnetperlot", "pnlnet", "netpnl", "pnl", "profit", "netprofit", "profitloss",
                     "pl", "pnlperlot", "realisedpnl", "realizedpnl", "amount")


def _norm_header(name):
    return "".join(ch for ch in str(name).lower() if ch.isalnum())


def _parse_number(raw):
    if raw is None:
        return None
    text = str(raw).strip().replace(",", "").replace("₹", "").replace("Rs.", "").replace("%", "")
    if not text or text.lower() in ("nan", "none", "-", "--"):
        return None
    negative = text.startswith("(") and text.endswith(")")
    text = text.strip("()").strip()
    try:
        value = float(text)
    except ValueError:
        return None
    return -value if negative else value


def _read_series(path):
    """Return (values, unit_label, column_name) preferring an R column over a currency column."""
    with open(path, newline="", encoding="utf-8-sig") as fh:
        reader = csv.DictReader(fh)
        if not reader.fieldnames:
            raise ValueError("the file has no header row")
        by_norm = {}
        for name in reader.fieldnames:
            if name is not None:
                by_norm.setdefault(_norm_header(name), name)
        rows = list(reader)
    if not rows:
        raise ValueError("the file has a header but no trade rows")
    for candidates, unit in ((_R_COLUMNS, "R"), (_CURRENCY_COLUMNS, "currency")):
        for cand in candidates:
            column = by_norm.get(cand)
            if column is None:
                continue
            values = [v for v in (_parse_number(r.get(column)) for r in rows) if v is not None]
            if values:
                return values, unit, column
    raise ValueError(
        "no recognisable P&L column found (looked for e.g. pnl_r / r_multiple / R, or pnl / profit / "
        f"net_pnl); columns present: {', '.join(str(c) for c in reader.fieldnames)}")


def cmd_report(args):
    path = args.csv
    if not os.path.isfile(path):
        print(f"error: file not found: {path}", file=sys.stderr)
        return 2
    try:
        values, unit, column = _read_series(path)
    except (OSError, ValueError, csv.Error, UnicodeDecodeError) as exc:
        print(f"error: could not read trade history from {path}: {exc}", file=sys.stderr)
        return 2

    n = len(values)
    wins = sum(1 for v in values if v > 0)
    losses = sum(1 for v in values if v < 0)
    expectancy = statistics.fmean(values)
    gross_win = sum(v for v in values if v > 0)
    gross_loss = -sum(v for v in values if v < 0)
    profit_factor = (gross_win / gross_loss) if gross_loss > 0 else (math.inf if gross_win > 0 else 0.0)
    equity = peak = max_dd = 0.0
    for v in values:
        equity += v
        peak = max(peak, equity)
        max_dd = max(max_dd, peak - equity)

    suffix = "R" if unit == "R" else ""
    print(BANNER)
    print(f"Trade-history report: {path}")
    print(f"  P&L column used : {column} ({'R multiples' if unit == 'R' else 'currency'})")
    print(f"  closed trades   : {n}  ({wins} wins, {losses} losses, {n - wins - losses} scratch)")
    print(f"  win rate        : {wins / n:.1%}" if n else "  win rate        : n/a")
    print(f"  expectancy      : {expectancy:+.3f}{suffix} per trade")
    if n >= 2:
        se = statistics.stdev(values) / math.sqrt(n)
        print(f"  expectancy 95% CI: {expectancy - 1.96 * se:+.3f}{suffix} to "
              f"{expectancy + 1.96 * se:+.3f}{suffix}  (mean +/- 1.96*SE; day-clustering makes the "
              f"true interval wider)")
    print(f"  profit factor   : {'inf' if math.isinf(profit_factor) else f'{profit_factor:.2f}'}")
    print(f"  total           : {sum(values):+,.2f}{suffix}")
    print(f"  max drawdown    : {max_dd:,.2f}{suffix} (cumulative, peak-to-trough, in file order)")
    if n < 100:
        print(f"  WARNING: insufficient sample -- {n} closed trades is below 100, so this is not proof "
              f"of edge or of no edge, whatever the numbers above say.")
    if n < 200:
        print(f"  WARNING: unproven -- below 200 closed trades a setup is unproven; judge it on "
              f">= 200 forward paper trades (day-block bootstrap), not on this sample.")
    return 0


# --------------------------------------------------------------------------- CLI
def cmd_institutional_demo(_args):
    """One synthetic trend day through all 7 institutional layers. No network."""
    import time as _time
    try:
        import auction_engine as ae
        import decision_engine as de
        import execution_quality as eq
        import futures_intelligence as fi
        import market_data as md
        import options_volatility as ov
        import orderflow_engine as ofe
        import validation as val
        from unified_adapter import attach_data_quality
        from unified_strategy import Signal, UnifiedInputs, decide, format_decision
    except Exception as exc:
        print(f"\nCannot run institutional-demo: v6 module missing ({exc}).", file=sys.stderr)
        return 1
    print("=" * 78)
    print("trading_agent.py institutional-demo -- Institutional Decision Engine (v6)")
    print(BANNER)
    print("Score is an evidence score /100, NOT a probability. OFI-lite is snapshot")
    print("imbalance, NOT institutional order detection. Default state is NO-TRADE.")
    print("=" * 78)
    # Synthetic 1-min bars: acceptance above opening range, rising VWAP.
    bars, px = [], 26100.0
    for i in range(90):
        drift = 0.4 if i < 15 else 1.6
        o, px = px, px + drift
        bars.append({"ts": 1700000000 + i * 60, "open": o, "high": px + 4,
                     "low": o - 4, "close": px, "volume": 1000 + 25 * i})
    ctx = ae.analyse_auction(bars, prev_high=26180, prev_low=25980, prev_close=26050)
    print(f"\nAuction: POC {ctx.profile.poc:.0f}  VAL {ctx.profile.val:.0f}  "
          f"VAH {ctx.profile.vah:.0f}  VWAP {ctx.vwap.vwap:.0f}  "
          f"IB {ctx.initial_balance.low:.0f}-{ctx.initial_balance.high:.0f}")
    for s in ctx.signals:
        print(f"  research {s.name}: dir {s.direction:+d} strength {s.strength:.2f} "
              f"[{s.label}, auto_trade={s.auto_trade}]")
    snaps = [{"ts": 1700005400 + i * 30, "bid": px - 1, "bid_qty": 900 + 120 * i,
              "ask": px + 1, "ask_qty": 700 - 40 * i, "ltp": px, "volume": 5000 * (i + 1)}
             for i in range(6)]
    of = ofe.analyse_orderflow(snaps)
    print(f"\nParticipation (OFI-lite): imbalance {of.imbalance:+.2f}, "
          f"spread expansion {of.spread_expansion} -- snapshot imbalance only")
    fut = fi.analyse_futures(spot=px, futures_price=px + 18, oi=1050000,
                             prior_oi=1000000, prior_basis=12,
                             prior_spot=26100, prior_futures_price=26112,
                             days_to_expiry=3)
    print(f"Futures: basis {fut.basis:.0f} pts, quadrant {fut.quadrant}, "
          f"divergence {fut.divergence}")
    ivp = ov.iv_percentile(13.5, [10 + 0.15 * i for i in range(40)])
    print(f"Options vol: IV percentile {ivp.value:.0f} ({ivp.status}); "
          f"missing IV would be UNKNOWN and fail closed (v6 fix)")
    now = _time.time()
    inp = UnifiedInputs(first15_range_pct=0.55, expected_day_range_pct=0.9,
                        vwap_slope_pct=0.12, breadth_pct_long=72, sector_agreement=0.6,
                        india_vix=13, iv_percentile=float(ivp.value), dte=3,
                        spread_pct=0.4, oi_bias=0.5, breakeven_move_pct=0.25,
                        capital=500000, max_loss_per_lot=2500,
                        momentum=Signal(1, 0.85))
    inp = attach_data_quality(inp, [md.Measurement(
        "NIFTY", px, exchange_ts=now, received_ts=now, source="demo",
        unit="pts", data_type="quote")], required_types=["quote"], now=now)
    d = decide(inp)
    print("\nUnified router:\n" + format_decision(d))
    eng = de.evaluate(
        location_auction={"state": "PASS", "evidence": "acceptance above IB/VWAP"},
        participation={"state": "PASS", "evidence": f"OFI-lite {of.imbalance:+.2f}"},
        options_intel={"state": "PASS", "evidence": f"IVP {ivp.value:.0f}, basis {fut.basis:.0f}"},
        execution_quality={"spread_pct": 0.4},
        unified_decision=d)
    print("\nInstitutional layers:\n" + de.format_layer_table(eng))
    rec = eq.ExecutionRecord(decision_price=119.0, fill_price=119.5, bid=118.75,
                             ask=119.5, qty=65, side="BUY", charges=32.5)
    print(f"\nExecution quality: shortfall Rs {rec.implementation_shortfall_rs:.0f} "
          f"({rec.implementation_shortfall_bps:.0f} bps), spread cost "
          f"Rs {rec.spread_cost_rs:.0f}")
    cal = de.calibration([{"score": 85, "outcome_r": 1.2}, {"score": 82, "outcome_r": -1.0},
                          {"score": 55, "outcome_r": -1.0}])
    print("Calibration buckets (synthetic): " +
          ", ".join(f"{c['bucket']} n={c['n']} exp={c['expectancy_r']}" for c in cal if c["n"]))
    print("\nPaper only: no orders were sent, no network was used, no login happened.")
    print("Profitability is UNPROVEN until >=200 forward paper trades under frozen rules.")
    return 0


# --------------------------------------------------------------------------- board demo
def cmd_board_demo(_args):
    """Synthetic trend/range/volatile days -> tabulated Signal Board rows.

    Exercises signal_board.py through the real engines (unified router, OI
    paper intent, sector scanner) on made-up numbers, labelled DEMO.
    Demonstrates dedupe (same signal twice = 1 row, 1 alert) and that a
    NO-TRADE row never alerts. No Streamlit, no network, no login."""
    try:
        import signal_board as sb
    except Exception as exc:
        print(f"\nCannot run board-demo: signal_board.py missing ({exc}).", file=sys.stderr)
        return 1
    print("=" * 100)
    print("trading_agent.py board-demo -- Institutional Signal Board (v7)")
    print(BANNER)
    print(sb.BOARD_HEADER)
    print("Sound in the app: BUY-side rising 660->880 Hz, SELL-side (incl. BUY PE) "
          "falling 880->660 Hz, once per new LIVE ACTIVE signal. DEMO/NO-TRADE/WATCH never beep.")
    print("=" * 100)
    for title, board, alerts in sb.demo_scenarios():
        print(f"\n{title}")
        print(sb.format_table(board.sorted_rows()))
        for a in alerts:
            print(f"   ALERT [{a.tone}-side tone] {a.message} @ {a.time_ist} IST")
        if not alerts:
            print("   ALERTS: none")
        for r in board.sorted_rows():
            print(f"   {r.instrument} {r.signal}: {r.reason}")
    # Dedupe + NO-TRADE proof on a fresh board.
    print("\nDedupe / no-alert proof (fresh board):")
    board = sb.SignalBoard(cooldown_min=30)
    row = sb.SignalRow(time_ist="2026-01-05 09:45", instrument="NIFTY",
                       segment="INDEX OPTION", signal="BUY CE",
                       strategy=sb.STRATEGY_MAP["Momentum"][0], regime="TREND_UP",
                       strike=26200, expiry="DEMO weekly", entry=119.5,
                       stop_loss=83.65, target1=198.7, score=81.8,
                       evidence_level="LITERATURE", status="ACTIVE",
                       reason="synthetic dedupe proof", source="DEMO")
    first = board.submit(row)
    again = sb.SignalRow(time_ist="2026-01-05 09:50", instrument="NIFTY",
                         segment="INDEX OPTION", signal="BUY CE",
                         strategy=sb.STRATEGY_MAP["Momentum"][0], regime="TREND_UP",
                         strike=26200, expiry="DEMO weekly", entry=121.0,
                         stop_loss=84.7, target1=198.7, score=82.5,
                         evidence_level="LITERATURE", status="ACTIVE",
                         reason="same signal re-emitted 5 min later (updated entry)",
                         source="DEMO")
    second = board.submit(again)
    no_trade = board.submit(sb.watch_row(
        "SENSEX", "conflicting evidence -- stand aside (NO-TRADE never alerts)",
        "2026-01-05 09:52", source="DEMO", regime="NO_TRADE"))
    print(sb.format_table(board.sorted_rows()))
    print(f"   same BUY CE submitted twice within 30-min cooldown -> "
          f"{len([r for r in board.rows if r.signal == 'BUY CE'])} row, "
          f"{len(first) + len(second)} alert(s) total (entry updated to "
          f"{board.rows[0].entry:g}, no duplicate, no repeat beep)")
    print(f"   NO-TRADE row alerts: {len(no_trade)} (must be 0)")
    print("\nExcluded strategies (never on the board):")
    for ex in sb.EXCLUDED_STRATEGIES:
        print(f"   - {ex['name']}: {ex['reason']}")
    print("\nPaper only: no orders were sent, no network was used, no login happened.")
    print("Profitability is UNPROVEN until >=200 forward paper trades under frozen rules.")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="trading_agent.py",
        description="Paper-only helper: offline demo + trade-history report. "
                    "No broker orders, no credentials, no network. Not financial advice. "
                    "(There is no live `run` mode and no AI veto -- not implemented.)")
    sub = parser.add_subparsers(dest="command", metavar="{demo,unified-demo,scanner-demo,institutional-demo,board-demo,report}")
    sub.add_parser("demo", help="synthetic-price demo of fills/friction/risk checks (no network/login)")
    sub.add_parser("unified-demo", help="4 synthetic days through the Unified Regime-Adaptive router")
    sub.add_parser("scanner-demo", help="synthetic sector scan -> >2%% picks -> OI levels -> paper intent")
    sub.add_parser("institutional-demo", help="synthetic day through the 7-layer institutional decision engine")
    sub.add_parser("board-demo", help="synthetic Signal Board: tabulated rows + alert events + dedupe proof")
    report = sub.add_parser("report", help="summarise a trade-history CSV")
    report.add_argument("--csv", required=True, metavar="FILE",
                        help="CSV of closed trades with an R column (pnl_r/r_multiple/R) or a "
                             "currency P&L column (pnl/profit/net_pnl/...)")
    args = parser.parse_args(argv)
    if args.command == "demo":
        return cmd_demo(args)
    if args.command == "unified-demo":
        return cmd_unified_demo(args)
    if args.command == "scanner-demo":
        return cmd_scanner_demo(args)
    if args.command == "institutional-demo":
        return cmd_institutional_demo(args)
    if args.command == "board-demo":
        return cmd_board_demo(args)
    if args.command == "report":
        return cmd_report(args)
    parser.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
