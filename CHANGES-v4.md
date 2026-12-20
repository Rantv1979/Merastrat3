# Changes in v4 (2026-12-20)

One unified intraday + options strategy: **Unified Regime-Adaptive (URA) —
One Terminal, One Trade**. All existing setups combined as a regime router.
Paper/research only; profitability unproven until ≥200 forward paper trades
under frozen rules. Combining losing strategies does not create edge — the
value is regime discipline, conflict = NO-TRADE, volatility-chosen expression,
and capped risk. Default state is NO-TRADE.

## Added
- `unified_strategy.py` — pure, deterministic, unit-testable router:
  regime classifier (TREND_UP/DOWN, RANGE, VOLATILE, NO_TRADE), setup router
  (Momentum/Scalp/Opening Breakout in trend; Fib/Opening Reverse in range;
  debit-spread-only in volatile; Renko confirmation-only, never standalone),
  5 capped evidence groups (score ≥60/100), vetoes (spread, daily −2R stop,
  correlated-group cap, max 2 open, late entry, expected move < breakeven +
  2× friction, 0 lots), expression selector (naked ATM/ITM vs debit spread
  vs calendar by DTE/IV/regime), risk plan (0.75% capital/trade, lots from
  max loss, time stops, 15:10 IST square-off), plain-English reasons.
- `test_unified_strategy.py` — 24 checks: regimes, router, vetoes, expression,
  sizing, Renko-never-standalone.
- `UNIFIED-STRATEGY.md` — simple-terms explainer, rules table, constants,
  exclusions, validation protocol with kill criteria.
- Tab **12 · Unified Strategy** (manual inputs, decision card; renders without
  Kite login). Existing 11 tabs/order unchanged; light theme + 3D tabs kept,
  TAB_COLORS extended to 12.
- `python trading_agent.py unified-demo` — 4 synthetic days: trend (TRADE
  Momentum naked, 84/100), range (TRADE Fib calendar, 64/100), volatile/event
  (NO-TRADE, score veto), conflicting (NO-TRADE regime).

## Changed
- `trading_agent.py`: unified-demo subcommand + help text.
- `terminal_theme.py`: 12th tab colour only.
- `trading_app_updated.py`: tab 12 label + render function only.
- `README.md`: v4 section.

## Not changed
All v3 strategy/scanner/backtest logic, fills, risk budget, calendar fixes,
light 3D theme. URA is an additional decision layer, not a rewrite.
