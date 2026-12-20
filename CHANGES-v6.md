# Changes in v6 (from v5)

Simple version: v6 fixes two real bugs, wires the OI desk to live labelled
data, and adds an institutional decision layer above the existing strategies.
Same 6 light-theme 3D tabs. Paper only. Unproven until forward validation.

## Bugs fixed first
1. **Missing IV treated as average** (`unified_strategy.py`): IV percentile
   defaulted to 50 for scoring/expression. Now unknown IV = 0 volatility
   evidence, no naked premium, no calendar; debit spread or NO-TRADE, with
   reasons and a data-quality flag on every decision.
2. **Paper-book close crash** (`option_chain.py`): `_num(x) is not None` is
   always True (bool), so records without `sl` raised KeyError. New
   `_risk_amount` handles sl / sl_now / missing / invalid gracefully;
   incomplete records close with P&L None, never invented numbers.
   `option_chain_validation_test.py` path hack removed; regressions added.
3. **OI desk live wiring** (`v5_panels.py`, bridge in `trading_app_updated.py`):
   live Kite chain published via session state with source/fetch-time/age
   labels (LIVE KITE / STALE / DEMO), 7-min stale gate blocks intents, DEMO
   intents not journalled. Limitations: first refresh after login may show
   labelled DEMO for one cycle; desk follows the chain tab's index/expiry
   selection; live rows lack IV/delta enrichment (target falls back to 1.5R);
   not live-tested against Kite from the build environment.

## Added modules
`market_data.py` (schema/freshness/fail-closed, wired into router veto via
`unified_adapter.attach_data_quality`), `auction_engine.py` (POC/VAH/VAL/IB/
VWAP/liquidity/acceptance + 4 RESEARCH signals), `orderflow_engine.py`
(OFI-lite snapshot imbalance — NOT institutional detection),
`futures_intelligence.py` (basis/quadrant/divergence),
`options_volatility.py` (IVP/IVR/skew/term/IV-RV/Greeks, fail-closed),
`execution_quality.py` (implementation shortfall, journalled on paper close),
`decision_engine.py` (7 layers PASS/FAIL/UNKNOWN, calibration buckets),
`validation.py` (walk-forward/ablation/cost-stress/regime breakdown).

## UI / CLI
- Tab 04 Unified Strategy upgraded to institutional dashboard: layer table,
  auction levels (labelled DEMO bars in manual tab), NO-TRADE reasons,
  execution-cost estimate, IV-unknown fail-closed toggle.
- `python trading_agent.py institutional-demo` — synthetic day, all layers.

## Tests
New `test_institutional_v6.py` (29 checks) + IV regressions in
`test_unified_strategy.py` + close-schema regressions in
`option_chain_validation_test.py`. Full suite results in the delivery report;
`test_hedge_ui.py` Jinja2 failure is pre-existing/environmental.

## Honest caveats
UI not screenshot-verified (Streamlit absent in build env). Auction panel in
tab 04 uses labelled demo bars until live 1-min bars are wired. OFI-lite is
snapshot imbalance only. Profitability unproven until 200+ forward paper
trades under frozen rules — see V6-INSTITUTIONAL.md validation protocol.
