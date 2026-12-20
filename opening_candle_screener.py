"""Screener (Opening Candle Strategy): first 09:15 candle + Fib + daily-pivot open, for indices and F&O stocks.

Rules (read from the NIFTY 30s screenshot; shown for a SHORT, a green first candle mirrors it for a LONG):
  1. Daily Traditional pivots (P, R1-R4, S1-S4) from the PREVIOUS day's high / low / close (TradingView "Pivots Traditional Auto").
  2. The day must OPEN within `near_pct` % of any pivot level.
  3. The first candle (`first_minutes`, default 1 minute) sets the bias: red = SHORT (buy ATM PE), green = LONG (buy ATM CE).
  4. Fib on the first candle (red: 1 = high, 0 = low).
       ENTRY  = 0.236 retrace, first touch after the candle and before `entry_cutoff`
       STOP   = 0.618 retrace
       TARGET = indices: `target_opt` ATM option points / `delta` index points (default 20 / 0.5 = 40 index points)
                stocks : `stock_target_pct` % of the entry price (option points are not comparable across stocks)
  5. One trade per symbol per day. The target is not checked on the entry bar itself. Anything still open at `exit_time`
     (or after `max_hold_min` minutes, if set) is closed there (TIMED+ / TIMED-).
     A bar that touches both stop and target is resolved by `tie`: "stop" (default, conservative), "target", or "skip".
REVERSE mode (`reverse`=True): same trigger, opposite side. Red first candle -> BUY the retrace at the entry Fib;
     TARGET = the old stop level (stop_fib); STOP = `stop_scale` x the old target distance below the entry (1.0 = mirror).
Costs: `cost_opt` option points per index trade, `cost_pct` % per stock trade are subtracted in the net_* columns.
  Cost realism (v3 decision): the `cost_opt` default stays 2.0 option points ONLY for comparability with the historical
  Reverse v2 backtest (16 trades/year over 4 indices, PF 0.892, net -10.1 option pts at that 2-point cost). 2.0 points is
  likely optimistic for a real ATM round trip (spread + brokerage + taxes), so every backtest summary also shows cost
  sensitivity: net at 1x / 2x / 3x the configured cost (`cost_sensitivity_table`, `net_opt_pts_cost_{1,2,3}x` in
  `summarize`). Judge a preset at 2x-3x cost, not at the 1x headline.
Funnel diagnostics (v3): `run_backtest` also returns "funnel", a per-symbol (+ TOTAL) count of every rejection reason
  (see FUNNEL_REASONS / `classify_outcome`), trades before the daily cap, cap removals and trades kept, so it is visible
  WHICH filter is starving the sample. This is additive: "trades" / "skips" / "notes" / "params" are unchanged.
Daily cap (indices only): `max_index_trades` per day and `stop_after_losses` closed losses, applied in entry-time order.
Option P&L is an estimate (index points x delta): no option history is used. Paper / research only, no orders are placed.
Pure logic (pivots, evaluate_day, summarize) is separate from Kite fetching and from the Streamlit tab (render_tab).
"""
import time
import threading
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd

IST = timezone(timedelta(hours=5, minutes=30))
OPEN_M, CLOSE_M = 9 * 60 + 15, 15 * 60 + 29          # session minutes of the day (first and last 1-minute bar)

DEFAULTS = dict(
    near_pct=0.15,            # |open - pivot level| must be within this % of the open
    min_range_pct=0.05,       # first-candle range must be at least this % of the open
    first_minutes=1,
    entry_fib=0.236, stop_fib=0.618,
    target_opt=20.0, delta=0.5,          # indices: option points and assumed delta
    stock_target_pct=0.5,                # stocks: target as % of the entry price
    entry_cutoff="11:00", exit_time="15:15",
    reverse=False, stop_scale=1.0, tie="stop", max_hold_min=0, skip_weekend=True,
    entry_mode="touch",       # "touch" = old rule | "confirm" = fill at the CLOSE of the touch bar, judge from the next bar
    stop_rr=0.0,              # >0: stop distance = stop_rr x target distance (1.0 = 1:1) instead of the fixed index-point stop
    min_reward_cost_x=0.0,    # >0: skip the trade if option reward < this many times the cost
    # cost_opt=2.0 kept for historical comparability with the Reverse v2 backtest, NOT because it is realistic;
    # summaries show net at 1x/2x/3x this cost (see module docstring).
    cost_opt=2.0, cost_pct=0.02, max_index_trades=0, stop_after_losses=0,
)

# Every way a symbol-day can fail to become a kept trade, in funnel order. The first group is returned by evaluate_day as
# (None, reason); the NO_ENTRY sub-reasons used to be conflated under status "NO_ENTRY" and are now also carried in the
# result's additive "reject_reason" field ("" on a trade); "daily_cap_removed" is applied after evaluate_day, per symbol.
FUNNEL_REASONS = ("no_prev_day", "no_data", "weekend_session", "bad_fib_settings", "not_near_pivot", "range_too_small",
                  "no_touch_before_cutoff", "confirm_closed_back", "confirm_no_next_bar", "confirm_past_target",
                  "reward_cost_too_small", "ambiguous_bar_skipped")

# One-click presets. "Reverse (suggested)" = the filters found in the one-year index log: entries only in the first 15 minutes,
# open very close to the pivot, no tiny first candles, caps on correlated index trades, costs charged. Tuned on the same data
# it is tested on, so check it with the first-half / second-half table before trusting it.
PRESETS = {
    "Original (screenshot)": dict(DEFAULTS),
    "Reverse (suggested)": {**DEFAULTS, "reverse": True, "entry_fib": 0.5, "stop_fib": 0.618, "near_pct": 0.08,
                            "min_range_pct": 0.22, "entry_cutoff": "09:30", "max_index_trades": 2, "stop_after_losses": 2},
}
PRESETS["Reverse v2 (confirmed entry)"] = {**PRESETS["Reverse (suggested)"], "entry_mode": "confirm", "stop_rr": 1.0,
                                          "min_reward_cost_x": 3.0, "tie": "stop"}
# Reverse v3 is a RESEARCH / sample-generation preset, NOT a claimed-profitable strategy. Reverse v2 produced only
# 16 trades/year across 4 indices (zero NIFTY, PF 0.892, net -10.1 option pts after the 2-point cost): too few trades to
# judge anything. v3 widens exactly the three filters that starve the sample (near_pct 0.08 -> 0.15, min_range_pct
# 0.22 -> 0.12 on the 1-minute first candle, entry cutoff 09:30 -> 10:00) and keeps everything else from v2 (confirm
# entry, entry_fib 0.5, stop_rr 1.0, min_reward_cost_x 3, daily caps 2 / stop-after-2-losses). Its job is to generate a
# sample big enough to measure with the funnel + first/second-half split; widening filters can just as easily admit
# worse trades, so do not read a bigger trade count as an edge.
PRESETS["Reverse v3 (research — wider sample)"] = {**PRESETS["Reverse v2 (confirmed entry)"], "near_pct": 0.15,
                                                  "min_range_pct": 0.12, "entry_cutoff": "10:00"}
PRESET_INDICES = {"Original (screenshot)": None, "Reverse (suggested)": ["BANKNIFTY", "SENSEX", "BANKEX"],
                  "Reverse v2 (confirmed entry)": ["BANKNIFTY", "SENSEX", "BANKEX", "NIFTY"],
                  "Reverse v3 (research — wider sample)": ["BANKNIFTY", "SENSEX", "BANKEX", "NIFTY"]}


def _mins(hhmm):
    h, m = str(hhmm).split(":")
    return int(h) * 60 + int(m)


def pivots(h, l, c):
    """TradingView 'Traditional' pivots."""
    p = (h + l + c) / 3.0
    return {"P": p, "R1": 2 * p - l, "S1": 2 * p - h, "R2": p + (h - l), "S2": p - (h - l),
            "R3": h + 2 * (p - l), "S3": l - 2 * (h - p), "R4": 3 * p + (h - 3 * l), "S4": 3 * p - (3 * h - l)}


def _first_true(mask):
    i = int(np.argmax(mask)) if len(mask) else 0
    return i if len(mask) and mask[i] else None


def evaluate_day(day, prev_hlc, p=None, index=False, live=False):
    """One symbol, one session. `day`: DataFrame ts/open/high/low/close from 09:15; `prev_hlc`: previous day's (high, low, close).
    `live`=True when the session is still running (no forced time exit: an open trade shows as OPEN, no entry yet as WAITING).
    Returns (result_dict, None) when the setup exists, else (None, reason)."""
    p = {**DEFAULTS, **(p or {})}
    if day is None or day.empty:
        return None, "no_data"
    ts = day["ts"].reset_index(drop=True)
    t0 = ts.iloc[0]
    if p["skip_weekend"] and t0.weekday() >= 5:
        return None, "weekend_session"
    if p["stop_fib"] <= p["entry_fib"]:
        return None, "bad_fib_settings"
    split = t0 + pd.Timedelta(minutes=int(p["first_minutes"]))
    fmask = (ts < split).to_numpy()
    first, rest = day[fmask], day[~fmask]
    o = float(first["open"].iloc[0])
    lvl, dist = min(((k, abs(o - v)) for k, v in pivots(*prev_hlc).items()), key=lambda z: z[1])
    if dist > o * p["near_pct"] / 100.0:
        return None, "not_near_pivot"
    H, L, C = float(first["high"].max()), float(first["low"].min()), float(first["close"].iloc[-1])
    rng = H - L
    if rng < o * p["min_range_pct"] / 100.0 or C == o:
        return None, "range_too_small"
    red = C < o                                    # first-candle colour; the Fib retrace triggers from this side
    fib = (lambda r: L + r * rng) if red else (lambda r: H - r * rng)       # 0 = first-candle extreme, 1 = other end
    entry, old_stop = fib(p["entry_fib"]), fib(p["stop_fib"])
    tpts = p["target_opt"] / p["delta"] if index else entry * p["stock_target_pct"] / 100.0
    if p["reverse"]:                               # opposite side: target = old stop level, stop = scaled old target distance
        t_short = not red
        tgt = old_stop
        stop = entry + tpts * p["stop_scale"] if t_short else entry - tpts * p["stop_scale"]
    else:
        t_short = red
        stop = old_stop
        tgt = entry - tpts if t_short else entry + tpts
    side = "SHORT / PE" if t_short else "LONG / CE"
    base = dict(mode="Reverse" if p["reverse"] else "Original", fc_colour="Red" if red else "Green", side=side, pivot=lvl,
                open=round(o, 2), open_to_pivot=round(dist, 2), fc_high=round(H, 2), fc_low=round(L, 2), fc_range=round(rng, 2),
                entry=round(entry, 2), stop=round(stop, 2), target=round(tgt, 2), entry_time="", exit="", exit_hm="", status="",
                pts=0.0, pnl_pct=0.0, est_option_pts=np.nan, net_opt_pts=np.nan, net_pct=np.nan, reject_reason="")
    if rest.empty:
        return {**base, "status": "WAITING"}, None
    hi, lo, cl = rest["high"].to_numpy(float), rest["low"].to_numpy(float), rest["close"].to_numpy(float)
    mins = (rest["ts"].dt.hour * 60 + rest["ts"].dt.minute).to_numpy()
    cutoff_m, exit_m = _mins(p["entry_cutoff"]), _mins(p["exit_time"])
    ie = _first_true(((hi >= entry) if red else (lo <= entry)) & (mins <= cutoff_m))     # the retrace trigger (either mode)
    if ie is None:
        waiting = live and mins[-1] < cutoff_m
        return {**base, "status": "WAITING" if waiting else "NO_ENTRY",
                "reject_reason": "" if waiting else "no_touch_before_cutoff"}, None
    t_mask_off = True
    if p["entry_mode"] == "confirm":
        # Fill at the CLOSE of the bar that touched the entry. Order inside that bar is unknown, so nothing in it is judged.
        fill = float(cl[ie])
        if (red and fill < entry) or ((not red) and fill > entry):          # touched the level but closed back through it
            return {**base, "status": "NO_ENTRY", "reject_reason": "confirm_closed_back"}, None
        ie += 1
        if ie >= len(hi):
            return {**base, "status": "WAITING" if live else "NO_ENTRY",
                    "reject_reason": "" if live else "confirm_no_next_bar"}, None
        entry = fill
        if p["reverse"]:
            tgt = old_stop
            if (t_short and tgt > entry) or ((not t_short) and tgt < entry):   # price already ran past the target: chasing
                return {**base, "status": "NO_ENTRY", "reject_reason": "confirm_past_target"}, None
            stop_d = abs(tgt - entry) * p["stop_rr"] if p["stop_rr"] > 0 else tpts * p["stop_scale"]
            stop = entry + stop_d if t_short else entry - stop_d
        if index and p["min_reward_cost_x"] > 0 and abs(tgt - entry) * p["delta"] < p["min_reward_cost_x"] * p["cost_opt"]:
            return {**base, "status": "NO_ENTRY", "reject_reason": "reward_cost_too_small"}, None
        base.update(entry=round(entry, 2), stop=round(stop, 2), target=round(tgt, 2))
        t_mask_off = False                                                   # the new entry bar is clean: target counts from it
    n = len(hi) - ie
    big = n + 1
    s_mask = (hi[ie:] >= stop) if t_short else (lo[ie:] <= stop)
    t_mask = (lo[ie:] <= tgt) if t_short else (hi[ie:] >= tgt)
    if t_mask_off:
        t_mask[0] = False                                                # touch mode: order inside the entry bar is unknown
    x_mask = mins[ie:] >= exit_m
    if p["max_hold_min"]:
        x_mask = x_mask | (mins[ie:] >= mins[ie] + int(p["max_hold_min"]))
    s, t, x = (_first_true(m) for m in (s_mask, t_mask, x_mask))
    s, t, x = (big if v is None else v for v in (s, t, x))
    k = None
    if s < big and s == t and s <= x:                                    # one bar touched both levels
        rule = p["tie"]
        status = {"stop": "LOSS", "target": "WIN", "skip": "AMBIG"}[rule]
        k, px = s, (tgt if rule == "target" else stop)
    elif s < big and s < t and s <= x:
        k, px, status = s, stop, "LOSS"
    elif t < big and t < s and t <= x:
        k, px, status = t, tgt, "WIN"
    elif x < big:
        k = x; px = float(cl[ie + k]); status = None
    else:
        k = n - 1; px = float(cl[-1]); status = "OPEN" if live else None
    if status == "AMBIG":
        return {**base, "status": "AMBIG", "reject_reason": "ambiguous_bar_skipped",
                "entry_time": rest["ts"].iloc[ie].strftime("%H:%M")}, None
    pts = (entry - px) if t_short else (px - entry)
    if status is None:
        status = "TIMED+" if pts > 0 else "TIMED-"
    out = {**base, "status": status, "entry_time": rest["ts"].iloc[ie].strftime("%H:%M"),
           "exit_hm": rest["ts"].iloc[ie + k].strftime("%H:%M"), "exit": round(px, 2), "pts": round(pts, 2),
           "pnl_pct": round(pts / entry * 100.0, 3)}
    if index:
        out["est_option_pts"] = round(pts * p["delta"], 2)
        out["net_opt_pts"] = round(pts * p["delta"] - p["cost_opt"], 2)
    else:
        out["net_pct"] = round(pts / entry * 100.0 - p["cost_pct"], 3)
    return out, None


def apply_daily_cap(trades, max_trades, stop_after):
    """Indices only: per day, in entry-time order, take at most `max_trades` and stop after `stop_after` CLOSED losses
    (a loss counts only once its exit time has passed when the next trade would be taken). Returns (kept, n_removed)."""
    if trades.empty or not (max_trades or stop_after):
        return trades, 0
    keep, removed = [], 0
    for (_, typ), g in trades.groupby(["date", "type"], sort=False):
        if typ != "Index":
            keep += list(g.index)
            continue
        taken = []
        for i, r in g.sort_values("entry_time").iterrows():
            losses = sum(1 for j in taken if trades.at[j, "status"] == "LOSS" and trades.at[j, "exit_hm"] <= r["entry_time"])
            if (max_trades and len(taken) >= max_trades) or (stop_after and losses >= stop_after):
                removed += 1
                continue
            taken.append(i)
        keep += taken
    return trades.loc[sorted(keep)].reset_index(drop=True), removed


# ---------------------------------------------------------------------------------------------- history from Kite
def _norm(rows, session_only):
    df = pd.DataFrame(rows or [])
    if df.empty:
        return df
    ts = pd.to_datetime(df["date"])
    if ts.dt.tz is not None:
        ts = ts.dt.tz_convert("Asia/Kolkata").dt.tz_localize(None)
    df = pd.DataFrame({"ts": ts, "open": df["open"].astype(float), "high": df["high"].astype(float),
                       "low": df["low"].astype(float), "close": df["close"].astype(float)})
    if session_only:
        m = df["ts"].dt.hour * 60 + df["ts"].dt.minute
        df = df[(m >= OPEN_M) & (m <= CLOSE_M)]
    return df.sort_values("ts").reset_index(drop=True)


def _hist(kite, token, start, end, interval, pace, tries=3):
    for k in range(tries):
        try:
            time.sleep(pace)                                  # Kite allows about 3 historical calls a second
            return kite.historical_data(int(token), start, end, interval) or []
        except Exception as e:
            if type(e).__name__ == "TokenException" or k == tries - 1:
                raise
            time.sleep(1.5 * (k + 1))


def fetch_minutes(kite, token, start, end, pace=0.36, stop=lambda: False):
    rows, a = [], start
    while a < end and not stop():
        b = min(a + timedelta(days=59), end)                 # minute data is capped at 60 days per request
        rows += _hist(kite, token, a, b, "minute", pace)
        a = b + timedelta(seconds=1)
    return _norm(rows, True)


def _daily_hlc(daily):
    return {r.ts.date(): (r.high, r.low, r.close) for r in daily.itertuples()}


def _split_days(minutes):
    return {d: g.reset_index(drop=True) for d, g in minutes.groupby(minutes["ts"].dt.date)}


def classify_outcome(res, why):
    """Funnel bucket for one evaluate_day outcome: a FUNNEL_REASONS string, or None if it became a trade.
    Pure and additive: statuses/reasons are read, never changed. A legacy WAITING row in a backtest (only possible when
    a day has no bars after the first candle) still counts as a trade row, exactly as run_backtest has always treated it."""
    if res is None:
        return why or "unknown"
    if res.get("status") == "NO_ENTRY":
        return res.get("reject_reason") or "no_entry"
    if res.get("status") == "AMBIG":
        return res.get("reject_reason") or "ambiguous_bar_skipped"
    return None


def build_funnel(per_symbol):
    """Funnel table from per-symbol tallies. `per_symbol`: [{symbol, days, counts:{reason:n}, trades_before_cap,
    daily_cap_removed, trades_kept}]. Returns a DataFrame, one row per symbol plus a TOTAL row; every canonical reason
    is a column (0 when it never fired, so a filter that kills nothing is visible too), and for each row
    days = sum(reason counts) + trades_before_cap and trades_kept = trades_before_cap - daily_cap_removed."""
    cols = ["symbol", "days", *FUNNEL_REASONS, "trades_before_cap", "daily_cap_removed", "trades_kept"]
    rows = []
    for e in per_symbol or []:
        counts = e.get("counts") or {}
        row = {"symbol": e.get("symbol", ""), "days": int(e.get("days", 0)),
               "trades_before_cap": int(e.get("trades_before_cap", 0)),
               "daily_cap_removed": int(e.get("daily_cap_removed", 0)),
               "trades_kept": int(e.get("trades_kept", 0))}
        for r in FUNNEL_REASONS:
            row[r] = int(counts.get(r, 0))
        for r, n in counts.items():                       # keep any non-canonical reason rather than dropping it
            if r not in row:
                row[r] = int(n)
        rows.append(row)
    if not rows:
        return pd.DataFrame(columns=cols)
    df = pd.DataFrame(rows).fillna(0)
    extra = [c for c in df.columns if c not in cols]
    df = df[cols[:2] + list(FUNNEL_REASONS) + extra + cols[2 + len(FUNNEL_REASONS):]]
    total = {c: (int(df[c].sum()) if c != "symbol" else "TOTAL") for c in df.columns}
    return pd.concat([df, pd.DataFrame([total])], ignore_index=True)


# ---------------------------------------------------------------------------------------------------- run modes
def run_backtest(kite, items, p, days=365, progress=None, stop=lambda: False, pace=0.36):
    """items: [(name, token, is_index)]. Returns dict(trades, skips, notes, params, funnel, cap_removed_by_symbol).
    "funnel" (additive, v3) is build_funnel()'s per-symbol + TOTAL rejection table; "skips" keeps its legacy shape."""
    say = progress or (lambda t: None)
    end = datetime.now(IST).replace(tzinfo=None)
    start = end - timedelta(days=int(days))
    trades, skips, notes, funnel_rows = [], [], [], []
    for n, (name, token, is_idx) in enumerate(items, 1):
        if stop():
            notes.append("Cancelled: partial result.")
            break
        say(f"{name} ({n}/{len(items)})")
        try:
            daily = _norm(_hist(kite, token, start - timedelta(days=10), end, "day", pace), False)
            minutes = fetch_minutes(kite, token, start, end, pace, stop)
        except Exception as e:
            notes.append(f"{name}: {type(e).__name__}: {str(e)[:100]}")
            if type(e).__name__ == "TokenException":
                notes.append("Kite access token expired: log in again.")
                break
            continue
        if daily.empty or minutes.empty:
            notes.append(f"{name}: no history returned")
            continue
        hlc, per_day = _daily_hlc(daily), _split_days(minutes)
        dates = sorted(hlc)
        counts, funnel_counts, n_trades = {}, {}, 0
        for d, g in per_day.items():
            pos = dates.index(d) if d in hlc else None
            if pos is None or pos == 0:
                counts["no_prev_day"] = counts.get("no_prev_day", 0) + 1
                funnel_counts["no_prev_day"] = funnel_counts.get("no_prev_day", 0) + 1
                continue
            res, why = evaluate_day(g, hlc[dates[pos - 1]], p, is_idx, live=False)
            bucket = classify_outcome(res, why)
            if bucket is not None:
                funnel_counts[bucket] = funnel_counts.get(bucket, 0) + 1
            if res is None:
                counts[why] = counts.get(why, 0) + 1
            elif res["status"] in ("NO_ENTRY", "AMBIG"):
                key = "no_entry" if res["status"] == "NO_ENTRY" else "ambiguous_bar_skipped"
                counts[key] = counts.get(key, 0) + 1
            else:
                n_trades += 1
                trades.append({"date": d, "symbol": name, "type": "Index" if is_idx else "Stock", **res})
        skips.append({"symbol": name, "days": len(per_day), **counts})
        funnel_rows.append({"symbol": name, "days": len(per_day), "counts": funnel_counts,
                            "trades_before_cap": n_trades, "daily_cap_removed": 0, "trades_kept": n_trades})
    tr = pd.DataFrame(trades)
    cap_removed_by_symbol = {}
    if not tr.empty:
        tr["date"] = tr["date"].astype(str)
        before_cap = tr["symbol"].value_counts().to_dict()
        tr, cut = apply_daily_cap(tr.sort_values(["date", "entry_time"]).reset_index(drop=True),
                                  int(p["max_index_trades"]), int(p["stop_after_losses"]))
        kept = tr["symbol"].value_counts().to_dict() if not tr.empty else {}
        # apply_daily_cap's signature/return is unchanged; per-symbol removals are the before/after difference.
        cap_removed_by_symbol = {s: int(n - kept.get(s, 0)) for s, n in before_cap.items() if n - kept.get(s, 0)}
        for row in funnel_rows:
            row["daily_cap_removed"] = cap_removed_by_symbol.get(row["symbol"], 0)
            row["trades_kept"] = row["trades_before_cap"] - row["daily_cap_removed"]
        if cut:
            notes.append(f"Daily cap removed {cut} index trades (max {p['max_index_trades'] or 'any'} per day, "
                         f"stop after {p['stop_after_losses'] or 'no'} losses).")
    return {"trades": tr, "skips": pd.DataFrame(skips).fillna(0), "notes": notes, "params": dict(p),
            "funnel": build_funnel(funnel_rows), "cap_removed_by_symbol": cap_removed_by_symbol}


def run_latest(kite, items, p, progress=None, stop=lambda: False, pace=0.36):
    """Setup check on the most recent session: waiting / triggered / finished, with entry, stop and target."""
    say = progress or (lambda t: None)
    now = datetime.now(IST).replace(tzinfo=None)
    rows, notes = [], []
    for n, (name, token, is_idx) in enumerate(items, 1):
        if stop():
            notes.append("Cancelled: partial result.")
            break
        say(f"{name} ({n}/{len(items)})")
        try:
            daily = _norm(_hist(kite, token, now - timedelta(days=20), now, "day", pace), False)
            minutes = _norm(_hist(kite, token, now - timedelta(days=6), now, "minute", pace), True)
        except Exception as e:
            notes.append(f"{name}: {type(e).__name__}: {str(e)[:100]}")
            if type(e).__name__ == "TokenException":
                break
            continue
        if daily.empty or minutes.empty:
            continue
        per_day = _split_days(minutes)
        d = max(per_day)
        hlc = {k: v for k, v in _daily_hlc(daily).items() if k < d}
        if not hlc:
            continue
        live = d == now.date() and now.hour * 60 + now.minute < CLOSE_M + 1
        res, _ = evaluate_day(per_day[d], hlc[max(hlc)], p, is_idx, live=live)
        if res:
            rows.append({"symbol": name, "type": "Index" if is_idx else "Stock", "date": d, **res})
    return {"rows": pd.DataFrame(rows), "notes": notes, "session": rows[0]["date"] if rows else None}


# ------------------------------------------------------------------------------------------------------ summaries
def profit_factor(trades):
    """Gross profit / gross loss on index trades' net_opt_pts (after the configured cost). inf if profits and no losses,
    nan if there are no index trades. Shared by the Opening Candle and Renko ORB summaries."""
    if trades is None or trades.empty or "net_opt_pts" not in trades:
        return float("nan")
    net = trades.loc[trades["type"] == "Index", "net_opt_pts"].dropna() if "type" in trades else trades["net_opt_pts"].dropna()
    if net.empty:
        return float("nan")
    gains, losses = float(net[net > 0].sum()), float(-net[net < 0].sum())
    return gains / losses if losses > 0 else (float("inf") if gains > 0 else float("nan"))


def expectancy_r(trades):
    """Mean R per index trade: net_opt_pts / risk_opt (after cost), over trades carrying a positive risk_opt.
    Renko ORB trades carry risk_opt; Opening Candle trades do not, so this is nan there rather than invented."""
    if trades is None or trades.empty or not {"net_opt_pts", "risk_opt"} <= set(trades.columns):
        return float("nan")
    t = trades[(trades["risk_opt"] > 0) & trades["net_opt_pts"].notna()]
    if "type" in t:
        t = t[t["type"] == "Index"]
    return float((t["net_opt_pts"] / t["risk_opt"]).mean()) if len(t) else float("nan")


def cost_sensitivity(trades, multipliers=(1, 2, 3)):
    """Net at k x the configured cost, for each k in `multipliers`: {k: {"net_opt_pts": ..., "net_pct_stocks": ...}}.
    The configured cost is recovered as (gross - net) from the trade columns, so no params are needed and 1x always
    reproduces the headline net exactly. This is the v3 cost-realism check: the 2.0-point default is kept only for
    comparability with the historical Reverse v2 backtest, so read the 2x/3x rows before believing any net."""
    if trades is None or trades.empty:
        return {k: {"net_opt_pts": float("nan"), "net_pct_stocks": float("nan")} for k in multipliers}
    gross_opt = float(trades["est_option_pts"].sum(skipna=True))
    cost_opt_total = gross_opt - float(trades["net_opt_pts"].sum(skipna=True))
    idx = trades["type"] == "Index" if "type" in trades else pd.Series(False, index=trades.index)
    gross_pct = float(trades.loc[~idx, "pnl_pct"].sum()) if "pnl_pct" in trades else float("nan")
    cost_pct_total = gross_pct - float(trades["net_pct"].sum(skipna=True))
    return {k: {"net_opt_pts": gross_opt - k * cost_opt_total,
                "net_pct_stocks": gross_pct - k * cost_pct_total} for k in multipliers}


def cost_sensitivity_table(trades, multipliers=(1, 2, 3)):
    """cost_sensitivity as a labelled DataFrame for the tabs."""
    sens = cost_sensitivity(trades, multipliers)
    return pd.DataFrame([{"Cost": f"{k}x configured cost", "Index net (option pts)": round(v["net_opt_pts"], 1),
                          "Stocks net (%)": round(v["net_pct_stocks"], 2)} for k, v in sens.items()])


def summarize(trades):
    if trades.empty:
        nan = float("nan")
        return {"trades": 0, "wins": 0, "losses": 0, "timed_plus": 0, "timed_minus": 0, "win_rate_target": nan,
                "win_rate_profitable": nan, "net_pct_stocks_gross": 0.0, "net_pct_stocks": 0.0,
                "net_opt_pts_gross": 0.0, "net_opt_pts": 0.0, "index_trades": 0, "stock_trades": 0,
                "avg_opt_pts": nan, "profit_factor": nan, "expectancy_r": nan, "expectancy_opt_pts": nan,
                "net_opt_pts_cost_1x": nan, "net_opt_pts_cost_2x": nan, "net_opt_pts_cost_3x": nan,
                "net_pct_stocks_cost_1x": nan, "net_pct_stocks_cost_2x": nan, "net_pct_stocks_cost_3x": nan}
    c = trades["status"].value_counts()
    w, l, tp, tm = (int(c.get(k, 0)) for k in ("WIN", "LOSS", "TIMED+", "TIMED-"))
    n = len(trades)
    idx = trades["type"] == "Index"
    sens = cost_sensitivity(trades, (1, 2, 3))
    avg_opt = float(trades.loc[idx, "net_opt_pts"].mean()) if idx.any() else float("nan")
    return {"trades": n, "wins": w, "losses": l, "timed_plus": tp, "timed_minus": tm,
            "win_rate_target": 100.0 * w / n, "win_rate_profitable": 100.0 * (w + tp) / n,
            "net_pct_stocks_gross": float(trades.loc[~idx, "pnl_pct"].sum()),
            "net_pct_stocks": float(trades["net_pct"].sum(skipna=True)),
            "net_opt_pts_gross": float(trades["est_option_pts"].sum(skipna=True)),
            "net_opt_pts": float(trades["net_opt_pts"].sum(skipna=True)),
            "index_trades": int(idx.sum()), "stock_trades": int((~idx).sum()),
            "avg_opt_pts": avg_opt, "expectancy_opt_pts": avg_opt,
            "profit_factor": profit_factor(trades), "expectancy_r": expectancy_r(trades),
            "net_opt_pts_cost_1x": sens[1]["net_opt_pts"], "net_opt_pts_cost_2x": sens[2]["net_opt_pts"],
            "net_opt_pts_cost_3x": sens[3]["net_opt_pts"],
            "net_pct_stocks_cost_1x": sens[1]["net_pct_stocks"], "net_pct_stocks_cost_2x": sens[2]["net_pct_stocks"],
            "net_pct_stocks_cost_3x": sens[3]["net_pct_stocks"]}


def group_table(trades, col):
    if trades.empty:
        return pd.DataFrame()
    g = trades.groupby(col, observed=True)
    out = pd.DataFrame({"Trades": g.size(), "Wins": g["status"].apply(lambda s: (s == "WIN").sum()),
                        "Losses": g["status"].apply(lambda s: (s == "LOSS").sum()),
                        "Timed+": g["status"].apply(lambda s: (s == "TIMED+").sum()),
                        "Timed-": g["status"].apply(lambda s: (s == "TIMED-").sum()),
                        "Net opt pts (idx, after cost)": g["net_opt_pts"].sum().round(1),
                        "Net % (stocks, after cost)": g["net_pct"].sum().round(2)})
    out["Win % (target)"] = (100.0 * out["Wins"] / out["Trades"]).round(1)
    return out.reset_index()


def split_table(trades):
    """First half vs second half of the trading days: the quick out-of-sample check."""
    if trades.empty:
        return pd.DataFrame()
    days = sorted(trades["date"].unique())
    mid = days[len(days) // 2]
    rows = []
    for label, part in ((f"First half (to {mid})", trades[trades["date"] < mid]),
                        (f"Second half (from {mid})", trades[trades["date"] >= mid])):
        s = summarize(part)
        if s["trades"]:
            rows.append({"Period": label, "Trades": s["trades"], "Win % (target)": round(s["win_rate_target"], 1),
                         "Net opt pts (idx, after cost)": round(s["net_opt_pts"], 1), "Avg opt pts / index trade": round(s["avg_opt_pts"], 2),
                         "Net % (stocks, after cost)": round(s["net_pct_stocks"], 2)})
    return pd.DataFrame(rows)


def slot_table(trades):
    if trades.empty:
        return pd.DataFrame()
    m = trades["entry_time"].str[:2].astype(int) * 60 + trades["entry_time"].str[3:].astype(int)
    slot = pd.cut(m, [0, 9 * 60 + 20, 9 * 60 + 30, 10 * 60, 24 * 60], labels=["09:15-09:20", "09:20-09:30", "09:30-10:00", "after 10:00"], right=False)
    return group_table(trades.assign(entry_slot=slot), "entry_slot").rename(columns={"entry_slot": "Entry time"})


# --------------------------------------------------------------------------------------------------- Streamlit tab
def _worker(fn, box, kite, items, p, extra):
    try:
        box["result"] = fn(kite, items, p, progress=lambda t: box.__setitem__("progress", t),
                           stop=lambda: box.get("cancel", False), **extra)
        box["status"] = "done"
    except Exception as e:
        box["status"], box["error"] = "error", f"{type(e).__name__}: {str(e)[:200]}"


def _index_items(st, kite, index_config, picked):
    cache = st.session_state.setdefault("oc_index_tokens", {})
    items = []
    for name in picked:
        if name not in cache:
            exch, sym = index_config[name]["spot_key"].split(":", 1)
            tok = next((r["instrument_token"] for r in kite.instruments(exch) if r.get("tradingsymbol") == sym), None)
            cache[name] = tok
        if cache[name]:
            items.append((name, cache[name], True))
    return items


def render_tab(kite_mgr, index_config, stock_symbols):
    import streamlit as st
    st.subheader("Screener (Opening Candle Strategy)")
    st.caption("First 09:15 candle + Fib when the day opens near a daily pivot level. Indices and F&O stocks. "
               "Kite history only; option P&L is an index-points x delta estimate. Paper / research only: no orders are placed.")
    if not (getattr(kite_mgr, "is_authenticated", False) and getattr(kite_mgr, "kite", None) is not None):
        st.info("Log in to Kite Connect in the sidebar: this screener reads Kite's 1-minute and daily history.")
        return
    kite = kite_mgr.kite
    preset = st.radio("Strategy", list(PRESETS), horizontal=True, key="oc_preset",
                      help="Original = the screenshot rules. Reverse (suggested) = buy the retrace, with the filters, costs and daily caps "
                           "found in the one-year index log. Reverse v3 (research) widens near-pivot / min-range / entry cutoff only to "
                           "generate a bigger sample to measure - it is NOT claimed profitable. Changing it reloads the settings below; "
                           "you can still edit every value.")
    P, k = PRESETS[preset], f"_{list(PRESETS).index(preset)}"          # widget keys change with the preset so defaults reload
    if preset.startswith("Reverse v3"):
        st.warning("Reverse v3 is a research / sample-generation preset, NOT a claimed-profitable strategy: Reverse v2 gave only "
                   "16 trades/year across 4 indices (zero NIFTY, PF 0.892, net -10.1 option pts after the 2-point cost), too few to "
                   "judge. v3 widens near-pivot (0.15%), min first-candle range (0.12%) and the entry cutoff (10:00) to get a "
                   "measurable sample; use the funnel table and the first/second-half split before drawing any conclusion.")
    all_idx = list(index_config)
    c1, c2 = st.columns([2, 1])
    picked = c1.multiselect("Indices", all_idx, default=[i for i in (PRESET_INDICES[preset] or all_idx) if i in all_idx], key="oc_indices" + k)
    use_stocks = c2.checkbox("Include F&O stocks", PRESET_INDICES[preset] is None, key="oc_stocks" + k)
    only = st.multiselect("Limit stocks (empty = all F&O stocks)", [s.replace(".NS", "") for s in stock_symbols], key="oc_only" + k) if use_stocks else []
    mode = st.radio("Mode", ["Latest session screener", "Backtest"], horizontal=True, key="oc_mode")
    days = 365
    if mode == "Backtest":
        days = st.number_input("Days of history", 30, 730, 365, key="oc_days",
                               help="1-minute history is fetched in 59-day pieces: all F&O stocks for a year takes roughly 10 minutes.")
    with st.expander("Strategy settings", expanded=False):
        p = dict(P)
        a, b, c, d = st.columns(4)
        p["near_pct"] = a.number_input("Open within pivot (%)", 0.01, 2.0, float(P["near_pct"]), 0.01, key="oc_near" + k)
        p["min_range_pct"] = b.number_input("Min 1st-candle range (%)", 0.0, 2.0, float(P["min_range_pct"]), 0.01, key="oc_minr" + k)
        p["first_minutes"] = c.selectbox("First candle (min)", [1, 3, 5, 15],
                                         [1, 3, 5, 15].index(int(P["first_minutes"])) if int(P["first_minutes"]) in (1, 3, 5, 15) else 0,
                                         key="oc_fm" + k,
                                         help="Length of the opening candle that sets bias and the Fib range. Presets use 1 minute; "
                                              "the min-range % filter is much stricter on a 1-minute candle than on a 15-minute one.")
        p["entry_cutoff"] = d.text_input("Entry until (HH:MM)", P["entry_cutoff"], key="oc_cut" + k)
        a, b, c, d = st.columns(4)
        p["entry_fib"] = a.number_input("Entry Fib", 0.05, 0.9, float(P["entry_fib"]), 0.01, key="oc_ef" + k)
        p["stop_fib"] = b.number_input("Stop Fib (reverse: target)", 0.1, 1.5, float(P["stop_fib"]), 0.01, key="oc_sf" + k)
        p["target_opt"] = c.number_input("Index target (option pts)", 1.0, 200.0, float(P["target_opt"]), 1.0, key="oc_to" + k)
        p["delta"] = d.number_input("ATM delta", 0.2, 0.9, float(P["delta"]), 0.05, key="oc_dl" + k)
        a, b, c, d = st.columns(4)
        p["reverse"] = a.checkbox("Reverse (buy the retrace)", bool(P["reverse"]), key="oc_rev" + k)
        p["stop_scale"] = b.number_input("Reverse stop = x old target distance", 0.2, 2.0, float(P["stop_scale"]), 0.1, key="oc_ss" + k,
                                         help="1.0 mirrors the old target (40 index points). Try 0.5-0.6 for a tighter stop.")
        p["max_hold_min"] = c.number_input("Time stop (min, 0 = off)", 0, 240, int(P["max_hold_min"]), 5, key="oc_hold" + k)
        p["tie"] = d.selectbox("Bar touches stop AND target", ["stop", "target", "skip"],
                               ["stop", "target", "skip"].index(P["tie"]) if P["tie"] in ("stop", "target", "skip") else 0, key="oc_tie" + k,
                               help="stop = count a loss (conservative); target = count a win; skip = drop the trade as ambiguous.")
        a, b, c, d = st.columns(4)
        p["cost_opt"] = a.number_input("Index cost (option pts / trade)", 0.0, 10.0, float(P["cost_opt"]), 0.25, key="oc_co" + k,
                                       help="Round trip: spread + brokerage + taxes, in option points. The 2.0 default is kept only for "
                                            "comparability with the historical Reverse v2 backtest and is probably optimistic; the backtest "
                                            "summary shows net at 1x / 2x / 3x this cost.")
        p["cost_pct"] = b.number_input("Stock cost (% / trade)", 0.0, 0.5, float(P["cost_pct"]), 0.005, key="oc_cp" + k)
        p["max_index_trades"] = c.number_input("Max index trades / day (0 = off)", 0, 6, int(P["max_index_trades"]), key="oc_mt" + k)
        p["stop_after_losses"] = d.number_input("Stop after N index losses (0 = off)", 0, 6, int(P["stop_after_losses"]), key="oc_sl" + k)
        a, b, c = st.columns(3)
        p["entry_mode"] = a.selectbox("Entry fill", ["touch", "confirm"], ["touch", "confirm"].index(P["entry_mode"]), key="oc_em" + k,
                                      help="touch = fill inside the bar that touches the level (stop in that bar counts, target does not). "
                                           "confirm = fill at that bar's close and judge only the bars after it (no guessing).")
        p["stop_rr"] = b.number_input("Stop = x target distance (0 = fixed)", 0.0, 3.0, float(P["stop_rr"]), 0.1, key="oc_rr" + k)
        p["min_reward_cost_x"] = c.number_input("Min reward / cost (x, 0 = off)", 0.0, 10.0, float(P["min_reward_cost_x"]), 0.5, key="oc_rc" + k)
        a, b, c = st.columns(3)
        p["stock_target_pct"] = a.number_input("Stock target (% of price)", 0.1, 5.0, float(P["stock_target_pct"]), 0.1, key="oc_stp" + k)
        p["exit_time"] = b.text_input("Time exit (HH:MM)", P["exit_time"], key="oc_exit" + k)
        p["skip_weekend"] = c.checkbox("Skip Sat/Sun special sessions", bool(P["skip_weekend"]), key="oc_wk" + k)
    box = st.session_state.setdefault("oc_box", {"status": "idle"})
    running = box.get("status") == "running"
    if st.button("Cancel" if running else "▶ Run", key="oc_run", type="primary"):
        if running:
            box["cancel"] = True
        else:
            try:
                items = _index_items(st, kite, index_config, picked)
                if use_stocks:
                    want = [s for s in stock_symbols if not only or s.replace(".NS", "") in only]
                    items += [(s.replace(".NS", ""), kite_mgr.get_instrument_token(s), False) for s in want]
                items = [i for i in items if i[1]]
            except Exception as e:
                st.error(f"Could not load Kite instruments: {type(e).__name__}: {str(e)[:150]}")
                items = []
            if items:
                box.clear()
                box.update(status="running", progress="starting", started=time.time(), mode=mode, n=len(items))
                fn, extra = (run_backtest, {"days": int(days)}) if mode == "Backtest" else (run_latest, {})
                threading.Thread(target=_worker, args=(fn, box, kite, items, p, extra), daemon=True).start()
                running = True
    if running:
        st.info(f"Running {box.get('mode')}: {box.get('progress')} · {time.time() - box.get('started', time.time()):.0f}s "
                f"of {box.get('n')} symbols (continues in the background; the page refreshes itself)")
        return
    if box.get("status") == "error":
        st.error(f"Failed: {box.get('error')}")
        return
    res = box.get("result")
    if not res:
        st.caption("Pick the universe and press Run.")
        return
    for n in res.get("notes", [])[:8]:
        st.caption(n)
    if box.get("mode") == "Backtest":
        _show_backtest(st, res)
    else:
        _show_latest(st, res)


def _show_latest(st, res):
    df = res["rows"]
    if df.empty:
        st.warning("No symbol opened near a pivot with a valid first candle in the latest session (or no data came back).")
        return
    st.markdown(f"**Latest session: {res['session']}**  ·  {len(df)} setups")
    order = {"OPEN": 0, "WAITING": 1, "WIN": 2, "LOSS": 3, "TIMED+": 4, "TIMED-": 4, "NO_ENTRY": 5, "AMBIG": 6}
    df = df.assign(_o=df["status"].map(order)).sort_values(["_o", "symbol"]).drop(columns="_o")
    cols = ["symbol", "type", "mode", "fc_colour", "side", "status", "pivot", "open_to_pivot", "fc_range", "entry", "stop", "target",
            "entry_time", "exit", "pts", "pnl_pct", "est_option_pts", "net_opt_pts", "net_pct"]
    st.dataframe(df[cols], hide_index=True, width="stretch")
    st.download_button("⬇️ Download (CSV)", df.to_csv(index=False).encode("utf-8"), "opening_candle_latest.csv", "text/csv", key="oc_dl_latest")
    st.caption("WAITING = valid setup, price has not yet retraced to the entry Fib level. OPEN = entered, stop and target not hit yet. "
               "NO_ENTRY = entry window closed without a touch.")


def _show_funnel(st, res):
    funnel = res.get("funnel")
    if funnel is not None and not funnel.empty:
        st.markdown("**Funnel: why symbol-days did not become trades** (per symbol + TOTAL; "
                    "days = rejection counts + trades_before_cap, trades_kept = trades_before_cap - daily_cap_removed)")
        st.dataframe(funnel, hide_index=True, width="stretch")
        st.caption("Read across a row to see which filter starves that symbol (e.g. not_near_pivot vs range_too_small vs "
                   "no_touch_before_cutoff vs confirm_closed_back / reward_cost_too_small). A preset with a handful of "
                   "trades a year cannot be judged, however good its win rate looks.")


def _show_backtest(st, res):
    t = res["trades"]
    if t.empty:
        st.warning("No trades found. Widen 'Open within pivot (%)', the entry window or the history window.")
        _show_funnel(st, res)
        with st.expander("Days skipped (why)"):
            st.dataframe(res["skips"], hide_index=True, width="stretch")
        return
    s = summarize(t)
    pr = res["params"]
    st.markdown(f"**{'Reverse' if pr.get('reverse') else 'Original'}** · costs: {pr['cost_opt']} option pts per index trade, "
                f"{pr['cost_pct']}% per stock trade · tie rule: {pr['tie']}")
    m = st.columns(6)
    m[0].metric("Trades", s["trades"]); m[1].metric("Target hit (wins)", s["wins"]); m[2].metric("Stopped (losses)", s["losses"])
    m[3].metric("Win rate (target)", f"{s['win_rate_target']:.1f}%")
    m[4].metric("Index net, after cost (option pts)", f"{s['net_opt_pts']:+.0f}")
    m[5].metric("Stocks net, after cost (%)", f"{s['net_pct_stocks']:+.1f}")
    st.caption(f"Timed exits +/-: {s['timed_plus']} / {s['timed_minus']}. Index trades: {s['index_trades']}, avg {s['avg_opt_pts']:+.2f} option pts each after cost "
               f"(before cost: {s['net_opt_pts_gross']:+.0f} total). Stock trades: {s['stock_trades']}, {s['net_pct_stocks_gross']:+.1f}% before cost. "
               "Net % is the underlying's move summed over trades, not capital.")
    if s["index_trades"]:
        st.caption(f"Profit factor (index, after cost): {s['profit_factor']:.2f}. Expectancy: {s['expectancy_opt_pts']:+.2f} option pts / index trade"
                   + (f", {s['expectancy_r']:+.3f} R" if s["expectancy_r"] == s["expectancy_r"] else "") + ".")
    st.markdown("**Cost sensitivity** (the configured cost - 2.0 option pts by default - is kept only for comparability with the "
                "historical Reverse v2 backtest and is probably optimistic; judge the strategy at 2x-3x cost)")
    st.dataframe(cost_sensitivity_table(t, (1, 2, 3)), hide_index=True, width="stretch")
    _show_funnel(st, res)
    sp = split_table(t)
    if not sp.empty:
        st.markdown("**First half vs second half** (a strategy tuned on one half should still work on the other)")
        st.dataframe(sp, hide_index=True, width="stretch")
    for title, tab in (("By entry time", slot_table(t)), ("By symbol", group_table(t, "symbol")), ("By pivot level", group_table(t, "pivot")),
                       ("By side", group_table(t, "side")), ("By month", group_table(t.assign(month=t["date"].str[:7]), "month"))):
        if not tab.empty:
            st.markdown(f"**{title}**")
            st.dataframe(tab, hide_index=True, width="stretch")
    with st.expander("Days skipped (why)"):
        st.dataframe(res["skips"], hide_index=True, width="stretch")
    st.markdown("**All trades**")
    st.dataframe(t, hide_index=True, width="stretch")
    st.download_button("⬇️ Download trades (CSV)", t.to_csv(index=False).encode("utf-8"), "opening_candle_backtest.csv", "text/csv", key="oc_dl_bt")
    st.caption("1-minute bars: when one bar touches both stop and target the 'tie' rule decides; the target is not checked on the entry bar. "
               "Fills are assumed exactly at the Fib level. Costs are a flat estimate: use real bid-ask spreads before trading.")
