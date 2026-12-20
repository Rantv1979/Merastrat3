# Unified Regime-Adaptive (URA) — One Terminal, One Trade

Paper/research only. No broker orders. Not financial advice.
**Profitability is UNPROVEN until ≥200 forward paper trades under frozen rules.**

## Simple terms first

Think of a cricket team: you don't send every player to do every job. The opener
faces the new ball, the spinner bowls on a turning pitch, and some days the right
decision is to not play a shot at all. URA works the same way. First it asks
*"what kind of day is this?"* — then it allows only the one setup suited to that
day, in the safest structure for that day's volatility, sized so one bad trade
costs 0.75% of capital. If the evidence conflicts, it does nothing.

**Honest principle:** combining losing strategies does not create edge. The
combination only helps if each setup trades ONLY in its regime, conflicts
resolve to NO-TRADE, and expression/risk are chosen by volatility and cost.
The default state is NO-TRADE. This is discipline, not a guarantee.

| Regime | How recognised | Setup allowed | Expression | Exit |
|---|---|---|---|---|
| Trend up/down | First-15m range ≥0.45× expected day range, VWAP + breadth/sectors agree | Momentum (Scalp pullback, Opening Breakout secondary) | Naked ATM/ITM if IV fair; debit spread if IV rich/expiry | 60m time stop (Scalp 25m), 15:10 square-off |
| Range | Small range, flat VWAP, balanced breadth | Fib 0.50, Opening Reverse | Calendar (2–7 DTE, IV ≤60) else debit spread | 90m / 45m time stop |
| Volatile/event | VIX ≥22, IV percentile ≥85, event/expiry big gap | Strong Momentum only | Debit spread only — no naked, no scalp | 60m time stop |
| Conflict/unclear | Evidence disagrees | **NO TRADE** | — | — |

## Rules that apply to every trade
- Evidence score ≥60/100 across five **independent** groups (price structure,
  volatility, breadth/sector, options OI/IV, liquidity), each capped at 20 so
  correlated indicators count once.
- Vetoes (any one blocks): spread >1.5% (scalp >1.0%), daily loss stop −2R hit,
  2 positions already open, correlated index already open (NIFTY≈SENSEX,
  BANKNIFTY≈BANKEX — same bet), entry after 14:30, expected move < breakeven +
  2× friction, risk budget buys 0 lots.
- Risk 0.75% of capital per trade; lots = floor(risk ₹ ÷ max loss per lot).
  On ₹1L capital that is ₹750 — many structures will correctly size to 0 lots.
- Renko is **confirmation-only** (+2 inside the price group), never a trigger:
  standalone Renko ORB evidence is negative (indices PF 0.895; stocks PF 0.82,
  gross ~zero; top-5 range selection still below costs).

## Deliberately excluded
- Renko as a standalone entry.
- Naked option buying on volatile, event, or expiry days.
- Calendar spreads as a directional bet (they are a range/time-decay trade).
- Averaging down, martingale sizing, trading through the daily stop.

## Constants (unified_strategy.py, tunable — freeze before forward testing)
Trend expansion 0.45×, range ≤0.30×, VWAP trend ±0.05%, breadth 58/42,
VIX volatile 22, IV percentile volatile 85 / debit-spread 70, score threshold 60,
risk 0.75%/trade, daily stop −2R, max 2 open, 1 per correlated group,
no entries after 14:30, square-off 15:10 IST, time stops Momentum 60m /
Fib 90m / Scalp 25m / Opening 45m.

## Try it
```
python trading_agent.py unified-demo   # 4 synthetic days, no login
```
Or open tab **12 · Unified Strategy** in the terminal and move the sliders.

## Validation protocol
1. Freeze every constant above. Write them down with the start date.
2. Forward paper trade only; journal every decision including NO-TRADE vetoes.
3. Judge after ≥200 trades (and ≥30 per regime): expectancy in R after costs,
   profit factor, max drawdown, % of profit from top-5 days.
4. Ablation: disable one setup/regime at a time in analysis — each must earn
   its place or be removed.
5. Kill criteria: expectancy ≤0 after 200 trades, or edge vanishes at 2×
   friction, or one regime accounts for all losses with no offset — stop and
   redesign; do not tune constants on the same data and re-claim success.
