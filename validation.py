"""Backtest validation utilities -- pure pandas/numpy, synthetic-safe.

No Streamlit/Kite/network, no lookahead helpers: walk-forward splits are
strictly chronological (train always ends before test begins, optional
embargo gap), ablation comparison bootstraps expectancy with a fixed seed so
results are reproducible, cost stress re-prices trades at 1x/2x/3x costs
instead of assuming the modelled cost was right, and regime breakdown keeps
a strategy honest about where its P&L actually came from.

Trade frames: a DataFrame (or list of dicts / 1-D array of P&L values) with a
P&L column. Auto-detected in order: pnl, pnl_net, net_pnl, pnl_net_per_lot,
pnl_per_lot, profit, outcome_r, r_multiple -- pass ``pnl_col`` to be exact.
Cost column auto-detected: cost, costs, charges, total_charges, friction.
Empty/malformed input returns empty/None metrics with reasons, never raises
and never reports a flattering zero expectancy as if it were measured.
"""
import numpy as np
import pandas as pd

PNL_COLUMNS = ("pnl", "pnl_net", "net_pnl", "pnl_net_per_lot", "pnl_per_lot",
               "profit", "outcome_r", "r_multiple")
COST_COLUMNS = ("cost", "costs", "charges", "total_charges", "friction",
                "cost_rs", "charges_rs")
DEFAULT_SEED = 42


# ------------------------------------------------------------------ helpers
def _as_frame(trades):
    if trades is None:
        return pd.DataFrame()
    if isinstance(trades, pd.DataFrame):
        return trades.copy()
    if isinstance(trades, (pd.Series, np.ndarray, list, tuple)):
        values = list(trades)
        if values and isinstance(values[0], dict):
            return pd.DataFrame(values)
        return pd.DataFrame({"pnl": values})
    return pd.DataFrame(trades)


def _pick_column(df, requested, candidates):
    if requested is not None:
        return requested if requested in df.columns else None
    for name in candidates:
        if name in df.columns:
            return name
    return None


def _pnl_values(trades, pnl_col=None):
    """(float ndarray of finite P&L, column used or None)."""
    df = _as_frame(trades)
    col = _pick_column(df, pnl_col, PNL_COLUMNS)
    if col is None or df.empty:
        return np.array([], dtype=float), col
    values = pd.to_numeric(df[col], errors="coerce").to_numpy(dtype=float)
    return values[np.isfinite(values)], col


def _metrics(values):
    """Core trade metrics from a P&L array. max_drawdown is <= 0 (peak-to-
    trough of cumulative P&L, in P&L units); profit_factor is inf when there
    are gains and no losses, None when it is undefined (no trades, or all
    scratches)."""
    values = np.asarray(values, dtype=float)
    values = values[np.isfinite(values)]
    n = int(len(values))
    if n == 0:
        return {"n": 0, "total": None, "expectancy": None, "win_rate": None,
                "profit_factor": None, "max_drawdown": None,
                "max_drawdown_abs": None, "avg_win": None, "avg_loss": None,
                "best": None, "worst": None}
    gains, losses = values[values > 0], values[values < 0]
    cumulative = np.concatenate(([0.0], np.cumsum(values)))
    drawdown = cumulative - np.maximum.accumulate(cumulative)
    max_dd = float(drawdown.min())
    if len(losses) and losses.sum() < 0:
        pf = float(gains.sum() / abs(losses.sum())) if len(gains) else 0.0
    elif len(gains):
        pf = float("inf")
    else:
        pf = None
    return {"n": n, "total": float(values.sum()),
            "expectancy": float(values.mean()),
            "win_rate": float((values > 0).mean()),
            "profit_factor": pf, "max_drawdown": max_dd,
            "max_drawdown_abs": abs(max_dd),
            "avg_win": float(gains.mean()) if len(gains) else None,
            "avg_loss": float(losses.mean()) if len(losses) else None,
            "best": float(values.max()), "worst": float(values.min())}


def trade_metrics(trades, pnl_col=None):
    """Public metrics for one trade set (see _metrics for definitions)."""
    values, col = _pnl_values(trades, pnl_col)
    out = _metrics(values)
    out["pnl_col"] = col
    out["status"] = "known" if out["n"] else "unknown"
    out["reasons"] = [] if out["n"] else \
        ["no usable trades/P&L column; metrics unknown"]
    return out


# ----------------------------------------------------------- walk-forward
def walk_forward_splits(n, folds=5, expanding=True, embargo=0):
    """Chronological walk-forward splits over ``n`` ordered observations.

    The data is cut into ``folds + 1`` contiguous segments; fold i trains on
    everything before segment i+1 (expanding) or on the single segment before
    it (rolling, ``expanding=False``) and tests on segment i+1, so every test
    block is strictly after its train block. ``embargo`` drops that many
    observations between train end and test start (leakage guard for
    overlapping labels). Returns [] when n cannot support the folds.

    Each split: {fold, train_start, train_end, test_start, test_end
    (end-exclusive), train_idx, test_idx} with index lists for direct
    ``df.iloc[split["train_idx"]]`` use."""
    n, folds, embargo = int(n), int(folds), int(embargo)
    if n <= 0 or folds < 1 or embargo < 0:
        return []
    segment = n // (folds + 1)
    if segment < 1:
        return []
    splits = []
    for i in range(folds):
        test_start = segment * (i + 1)
        test_end = n if i == folds - 1 else segment * (i + 2)
        train_end = test_start - embargo
        train_start = 0 if expanding else max(0, train_end - segment)
        if train_end <= train_start or test_end <= test_start:
            continue
        splits.append({
            "fold": i + 1,
            "train_start": train_start, "train_end": train_end,
            "test_start": test_start, "test_end": test_end,
            "train_idx": list(range(train_start, train_end)),
            "test_idx": list(range(test_start, test_end)),
        })
    return splits


# --------------------------------------------------------------- bootstrap
def _bootstrap_mean_ci(values, n_bootstrap, seed, ci):
    """Percentile bootstrap CI for the mean; deterministic for a given seed.
    (None, None) for empty input; a point interval for a single value."""
    values = np.asarray(values, dtype=float)
    if len(values) == 0:
        return None, None
    if len(values) == 1:
        return float(values[0]), float(values[0])
    rng = np.random.default_rng(seed)
    draws = rng.choice(values, size=(int(n_bootstrap), len(values)), replace=True)
    means = draws.mean(axis=1)
    alpha = (1.0 - ci) / 2.0
    return (float(np.quantile(means, alpha)),
            float(np.quantile(means, 1.0 - alpha)))


def _bootstrap_delta_ci(baseline, variant, n_bootstrap, seed, ci):
    """Bootstrap CI for variant-minus-baseline expectancy, resampling each
    set independently (ablations rarely share identical trade lists, so a
    paired bootstrap would pretend to a precision that is not there)."""
    if len(baseline) == 0 or len(variant) == 0:
        return None, None
    rng = np.random.default_rng(seed)
    base_means = rng.choice(baseline, size=(int(n_bootstrap), len(baseline)),
                            replace=True).mean(axis=1)
    var_means = rng.choice(variant, size=(int(n_bootstrap), len(variant)),
                           replace=True).mean(axis=1)
    deltas = var_means - base_means
    alpha = (1.0 - ci) / 2.0
    return (float(np.quantile(deltas, alpha)),
            float(np.quantile(deltas, 1.0 - alpha)))


def ablation_compare(baseline_df, variant_df, pnl_col=None,
                     n_bootstrap=2000, seed=DEFAULT_SEED, ci=0.95):
    """Compare a variant against its baseline (one feature/filter changed).

    Returns {baseline, variant, delta, status, reasons} where each side has
    n/total/expectancy/win_rate/profit_factor/max_drawdown plus a bootstrap
    expectancy CI, and delta carries expectancy/total/PF/maxDD differences
    with a bootstrap CI for the expectancy delta. A delta whose CI straddles
    zero is indistinguishable from noise at this sample size -- that is the
    point of reporting it. Deterministic: same inputs + seed, same CI."""
    base_values, base_col = _pnl_values(baseline_df, pnl_col)
    var_values, var_col = _pnl_values(variant_df, pnl_col)
    baseline, variant = _metrics(base_values), _metrics(var_values)
    for metrics, values, col in ((baseline, base_values, base_col),
                                 (variant, var_values, var_col)):
        lo, hi = _bootstrap_mean_ci(values, n_bootstrap, seed, ci)
        metrics.update({"pnl_col": col, "expectancy_ci_low": lo,
                        "expectancy_ci_high": hi})
    reasons = []
    if baseline["n"] == 0:
        reasons.append("baseline has no usable trades")
    if variant["n"] == 0:
        reasons.append("variant has no usable trades")

    def _delta(key):
        a, b = baseline[key], variant[key]
        if a is None or b is None or not np.isfinite(a) or not np.isfinite(b):
            return None
        return float(b - a)

    d_lo, d_hi = _bootstrap_delta_ci(base_values, var_values,
                                     n_bootstrap, seed, ci)
    delta = {"expectancy": _delta("expectancy"), "total": _delta("total"),
             "win_rate": _delta("win_rate"),
             "profit_factor": _delta("profit_factor"),
             "max_drawdown": _delta("max_drawdown"),
             "expectancy_ci_low": d_lo, "expectancy_ci_high": d_hi,
             "ci_level": ci, "n_bootstrap": int(n_bootstrap), "seed": seed}
    if d_lo is not None and d_lo <= 0 <= d_hi:
        reasons.append("expectancy delta CI straddles zero: "
                       "indistinguishable from noise at this n")
    return {"baseline": baseline, "variant": variant, "delta": delta,
            "status": "known" if baseline["n"] and variant["n"] else "unknown",
            "reasons": reasons}


# -------------------------------------------------------------- cost stress
def cost_stress(trades, multipliers=(1.0, 2.0, 3.0), pnl_col=None,
                cost_col=None, per_trade_cost=None, pnl_is_net=True):
    """Re-price trades at scaled costs: what survives 2x/3x friction?

    Cost per trade comes from ``cost_col`` (auto-detected) or the scalar /
    array ``per_trade_cost``. With ``pnl_is_net=True`` (default) the P&L
    already paid 1x cost, so stressed P&L = pnl - (m - 1) * cost; with
    ``pnl_is_net=False`` (gross P&L) it is pnl - m * cost. Costs are taken
    as magnitudes. Without any cost information the rows are status
    "unknown" with None metrics -- assuming zero cost would be fail-open.

    Returns one dict per multiplier: {multiplier, status, reasons, n, total,
    expectancy, win_rate, profit_factor, max_drawdown, ...}."""
    df = _as_frame(trades)
    col = _pick_column(df, pnl_col, PNL_COLUMNS)
    rows = []
    if col is None or df.empty:
        for m in multipliers:
            rows.append(dict(multiplier=float(m), status="unknown",
                             reasons=["no usable trades/P&L column"],
                             **_metrics(np.array([]))))
        return rows
    pnl = pd.to_numeric(df[col], errors="coerce").to_numpy(dtype=float)
    costs = None
    found_cost_col = _pick_column(df, cost_col, COST_COLUMNS)
    if found_cost_col is not None:
        costs = pd.to_numeric(df[found_cost_col], errors="coerce").to_numpy(dtype=float)
    elif per_trade_cost is not None:
        costs = np.broadcast_to(
            np.asarray(per_trade_cost, dtype=float), pnl.shape).astype(float).copy() \
            if np.ndim(per_trade_cost) else np.full(pnl.shape, float(per_trade_cost))
    usable = np.isfinite(pnl)
    if costs is not None:
        usable &= np.isfinite(costs)
    pnl = pnl[usable]
    costs = np.abs(costs[usable]) if costs is not None else None
    for m in multipliers:
        m = float(m)
        if costs is None:
            rows.append(dict(multiplier=m, status="unknown",
                             reasons=["no cost column and no per_trade_cost: "
                                      "cost stress unknown, not zero"],
                             **_metrics(np.array([]))))
            continue
        stressed = pnl - ((m - 1.0) if pnl_is_net else m) * costs
        rows.append(dict(multiplier=m,
                         status="known" if len(stressed) else "unknown",
                         reasons=[] if len(stressed) else ["no usable trades"],
                         **_metrics(stressed)))
    return rows


# ----------------------------------------------------------- regime split
def regime_breakdown(df, regime_col="regime", pnl_col=None):
    """Per-regime trade metrics as a DataFrame, sorted by total P&L desc.

    Columns: regime, n, total, expectancy, win_rate, profit_factor,
    max_drawdown, share_of_trades, share_of_total. Missing regime values are
    labelled "UNKNOWN" rather than dropped. Empty input or a missing
    regime/P&L column returns an empty DataFrame with those columns."""
    columns = ["regime", "n", "total", "expectancy", "win_rate",
               "profit_factor", "max_drawdown", "share_of_trades",
               "share_of_total"]
    frame = _as_frame(df)
    col = _pick_column(frame, pnl_col, PNL_COLUMNS)
    if frame.empty or regime_col not in frame.columns or col is None:
        return pd.DataFrame(columns=columns)
    work = pd.DataFrame({
        "regime": frame[regime_col].astype(object)
                  .where(frame[regime_col].notna(), "UNKNOWN").astype(str),
        "pnl": pd.to_numeric(frame[col], errors="coerce"),
    }).dropna(subset=["pnl"])
    if work.empty:
        return pd.DataFrame(columns=columns)
    total_pnl, total_n = work["pnl"].sum(), len(work)
    rows = []
    for regime, group in work.groupby("regime", sort=False):
        m = _metrics(group["pnl"].to_numpy(dtype=float))
        rows.append({"regime": regime, "n": m["n"], "total": m["total"],
                     "expectancy": m["expectancy"], "win_rate": m["win_rate"],
                     "profit_factor": m["profit_factor"],
                     "max_drawdown": m["max_drawdown"],
                     "share_of_trades": m["n"] / total_n,
                     "share_of_total": (m["total"] / total_pnl
                                        if total_pnl else None)})
    return (pd.DataFrame(rows, columns=columns)
            .sort_values("total", ascending=False).reset_index(drop=True))
