# Deep Research v5 — Indian Intraday / Options Paper-Trading Terminal

**Date:** 20 Dec 2026 · **Scope:** NSE website data, Kite Connect, sector heatmap,
>2% movers, OI support/resistance, 1st-OTM entry · **Status: paper only**

> **Bottom line first.** Nothing in this research overturns the prior verdict:
> Renko backtests were negative (PF ~0.82–0.895, gross expectancy ~zero) and
> profitability is unproven. SEBI found 93% of individual equity F&O traders
> lost money over FY22–FY24, with aggregate net losses over ₹1.8 lakh crore
> including costs ([Moneylife summary of SEBI](https://www.moneylife.in/article/93-percentage-of-individual-traders-lost-rs18-lakh-crore-in-equity-fo-in-past-3-years-sebi/75210.html)).
> So v5 should be built as a *measurement instrument*: honest fills, frozen
> rules, logged vetoes, and forward paper trades — not as a machine assumed
> to have an edge. The strongest findings below are mostly *negative*:
> gap continuation at the open is contradicted on NSE data, max-pain/OI-wall
> pinning is contradicted in direct tests, and intraday sector-rotation
> timing has no credible evidence base. What survives is narrower: use
> sector/mover/OI data as **context and vetoes**, require price confirmation
> after the opening noise, and prefer liquid ATM/near-ATM strikes unless a
> paired paper test proves 1st-OTM is better after spread and theta.

**Evidence grades used throughout:** **A** = strong (large sample / official
docs / replicated), **B** = moderate (credible but limited transfer),
**C** = weak/folklore (plausible story, no good test), **D** = contradicted
by direct tests. Every threshold in §5 is a *starting hypothesis to freeze
and test*, not a proven optimum.

---

## 1. NSE website data: what actually exists

### 1.1 There is no public NSE developer API

NSE does not offer a documented retail REST API with keys; the
`nseindia.com/api/*` JSON endpoints are the internal endpoints the website
frontend calls, while real-time feeds are sold through NSE Data & Analytics
and authorised vendors ([MarketNetra](https://marketnetra.in/blog/nse-api-market-data-access-free-paid-sources-india);
[Vaaya comparison](https://vaaya.ai/blog/nse-api)). That single fact drives
the whole architecture: endpoints can change or die without notice, there
is no SLA, no published rate limit, and no support channel. **Grade A**
(official-docs absence + multiple independent reports).

### 1.2 Endpoint map (verified from public sources, Dec 2026)

| Purpose | Endpoint | Status / notes |
|---|---|---|
| All indices (heatmap/sector tiles, VIX, advances/declines) | `GET /api/allIndices` | **Working, most reliable.** ~139 indices with `percentChange`, `last`, `previousClose` ([charan1922 nse-module](https://github.com/charan1922/ai-oi-trade-finder/blob/HEAD/tracking/nse-module.md)); also used for India VIX and per-index advances/declines ([jainarham32 nse-market-data](https://github.com/jainarham32-creator/trading/blob/HEAD/.claude/skills/nse-market-data/SKILL.md)) |
| Index constituents (per-stock heatmap) | `GET /api/equity-stockIndices?index=NIFTY%2050` | **Inconsistent.** Documented in tutorials with fields `symbol,lastPrice,pChange,open,dayHigh,dayLow,previousClose,totalTradedVolume` ([TutLogic](https://tutlogic.com/how-to-fetch-indices-data-from-nse-india-using-python/)), but reported **403/blocked from a server** in the 2026-06-20 probe ([charan1922](https://github.com/charan1922/ai-oi-trade-finder/blob/HEAD/tracking/nse-module.md)). Do not depend on it. |
| Gainers / losers | `GET /api/live-analysis-variations?index=gainers` and `?index=loosers` | **Working.** Note NSE's own spelling **`loosers`** in the probed module; some code uses `losers`/`high52` ([taracodlabs nse-scanner](https://github.com/taracodlabs/aiden/blob/HEAD/skills/nse-scanner/SKILL.md)). Returns top ~20 per group (`allSec`, `FOSec`, `NIFTY`…) with `ltp`, `perChange`, `turnover` ([charan1922](https://github.com/charan1922/ai-oi-trade-finder/blob/HEAD/tracking/nse-module.md)). Verify the losers spelling live before shipping; handle both. |
| Most active | `GET /api/live-analysis-most-active-securities?index=value\|volume` | Working, top 20 with `pChange`, traded value, OHLC ([charan1922](https://github.com/charan1922/ai-oi-trade-finder/blob/HEAD/tracking/nse-module.md)) |
| OI spurts (all F&O underlyings) | `GET /api/live-analysis-oi-spurts-underlyings` | Working; ~216 underlyings, OI change %, futures/options value, underlying price. **Caution:** live OI here is futures+options combined, not futures-only ([charan1922](https://github.com/charan1922/ai-oi-trade-finder/blob/HEAD/tracking/nse-module.md)) |
| Most-active stock futures | `GET /api/liveEquity-derivatives?index=stock_fut` | Reported working (~20 rows: underlying, pChange, OI, lastPrice, underlyingValue, expiry) ([aakash-jain-1 nse-market-pulse](https://github.com/aakash-jain-1/nse-market-pulse/blob/HEAD/AGENTS.md)). Single-source; treat as unverified until probed. |
| Option chain (index) — **legacy** | `GET /api/option-chain-indices?symbol=NIFTY` | **Dead.** Was the standard endpoint in 2024 code with cookie handshake ([dev.to Shah Stavan](https://dev.to/shahstavan/nse-option-chain-data-using-python-part-ii-shah-stavan-25p1)); by 2025+ it returns **404 / empty `{}`** from both cloud and residential IPs ([TradeEntry OI docs](https://docs.tradeentry.in/docs/developer/packages/nseieod/nseieod-oi-analysis); [hedgeboi2 nse-api-quirks](https://github.com/golem-guy/hedgeboi2/blob/HEAD/.claude/skills/nse-api-quirks/SKILL.md)). **Do not build on it.** |
| Option chain — current | `GET /api/option-chain-contract-info?symbol=NIFTY` then `GET /api/option-chain-v3?type=Indices&symbol=NIFTY&expiry=DD-Mon-YYYY` | **Working (2025+).** Contract-info gives expiry list; v3 gives one expiry's chain: OI in **contracts**, change in OI, LTP, change, IV, volume, `records.timestamp` ([TradeEntry](https://docs.tradeentry.in/docs/developer/packages/nseieod/nseieod-oi-analysis)). Omitting `expiry` returns HTTP 200 with empty records ([hedgeboi2](https://github.com/golem-guy/hedgeboi2/blob/HEAD/.claude/skills/nse-api-quirks/SKILL.md)) — a silent-failure trap: always validate non-empty strikes + timestamp. |
| Option chain (stock) | `GET /api/option-chain-equities?symbol=RELIANCE` | Historically documented ([MarketNetra](https://marketnetra.in/blog/nse-api-market-data-access-free-paid-sources-india)); reported empty when market closed ([charan1922](https://github.com/charan1922/ai-oi-trade-finder/blob/HEAD/tracking/nse-module.md)). Probe live before relying; a v3 equities equivalent may be required. |
| Market status | `GET /api/marketStatus` | Working; open/closed, NIFTY 50, GIFT Nifty ([charan1922](https://github.com/charan1922/ai-oi-trade-finder/blob/HEAD/tracking/nse-module.md)) |

Two unit traps recur across sources: NSE chain OI is in **contracts**,
while Kite/bhavcopy-style OI is often in **shares/units** — mixing them
inflates/deflates OI by the lot size ([TradeEntry](https://docs.tradeentry.in/docs/developer/packages/nseieod/nseieod-oi-analysis);
[slash.markets](https://slash.markets/guides/chatgpt-live-stock-prices)).
And live mover % uses **LTP**, while EOD bhavcopy % uses the official
close, so live vs EOD rankings legitimately differ slightly
([charan1922](https://github.com/charan1922/ai-oi-trade-finder/blob/HEAD/tracking/nse-module.md)).

### 1.3 Session handshake, headers, anti-bot behaviour

The consistent pattern in working code: a persistent `requests.Session()`,
browser-like `User-Agent`/`Accept-Language`/`Accept` headers, a warm-up GET
to `https://www.nseindia.com/option-chain` (or homepage) to collect
cookies, then API calls on the same session; on 401/403, re-warm once and
retry ([dev.to](https://dev.to/shahstavan/nse-option-chain-data-using-python-part-ii-shah-stavan-25p1);
[TradeEntry](https://docs.tradeentry.in/docs/developer/packages/nseieod/nseieod-oi-analysis);
[MarketNetra](https://marketnetra.in/blog/nse-api-market-data-access-free-paid-sources-india)).
Behaviour is **endpoint-specific and inconsistent**: one 2026 probe found
the homepage 403'd while JSON endpoints returned 200 with the same headers
([jainarham32](https://github.com/jainarham32-creator/trading/blob/HEAD/.claude/skills/nse-market-data/SKILL.md)),
while another found `equity-stockIndices`/`quote-equity`/`option-chain-indices`
blocked from its server even though `allIndices` worked
([charan1922](https://github.com/charan1922/ai-oi-trade-finder/blob/HEAD/tracking/nse-module.md)).
Failure modes to handle explicitly: 401/403, 404 (dead endpoint), HTTP 200
with empty body/records, and HTML block pages instead of JSON. There is
**no published rate limit**; throttling shows up as empty bodies under
rapid bursts ([charan1922](https://github.com/charan1922/ai-oi-trade-finder/blob/HEAD/tracking/nse-module.md)),
and practitioner reports put trouble at roughly >3–4 requests/minute
without proper session handling for the chain, or a few requests/second
generally ([MarketNetra option-chain guide](https://marketnetra.in/blog/nse-option-chain-data-python-automation);
[MarketNetra API guide](https://marketnetra.in/blog/nse-api-market-data-access-free-paid-sources-india)).
These are anecdotal ceilings, not entitlements — v5's 5-minute polling sits
far below all of them, which is exactly where it should stay.

**Terms-of-use caution (Grade A).** NSE's terms prohibit "systematic or
automated data collection activities (including scraping, data mining,
data extraction and data harvesting)" without express written consent, and
restrict copying/redistribution of site data
([NSE Market Lens terms](https://marketlens.nseindia.in/terms-of-use);
[DalalOS summary](https://dalalos.in/guides/nse-api-python)). This report
therefore recommends **no** aggressive scraping, no bot-bypass, no IP/UA
rotation, no CAPTCHA evasion. The respectful pattern is: personal,
non-commercial, low-frequency (5-min) cached reads for display context,
honest identification in headers where feasible, immediate backoff on
403, and a design that works fully without NSE data. If v5 is ever
distributed or commercialised, NSE data must come via a licensed feed,
not the website. This is not legal advice; read the current terms.

### 1.4 OI refresh latency

Intraday OI on exchange websites updates roughly **every 3 minutes**, and
broker staff confirm NSE officially updates OI every 3 minutes for most
strikes ([PSI Markets](https://psimarkets.in/learn/change-in-oi);
[Fyers community](https://fyers.in/community/t/option-chain-update-frequqency/21050)).
Change-in-OI is measured versus **previous day's closing OI**, so an
11:00 snapshot is cumulative positioning, not "last 3 minutes of flow"
([PSI Markets](https://psimarkets.in/learn/change-in-oi);
[TradeEntry definitions](https://docs.tradeentry.in/docs/developer/packages/nseieod/nseieod-oi-analysis)).
Consequence: polling NSE OI faster than ~3 minutes buys nothing, and any
OI "signal" is at best 0–3 minutes stale plus fetch latency. Price, by
contrast, moves tick by tick — so OI can never be the trigger, only
context. **Grade B** (consistent practitioner + broker reports; NSE does
not publish a formal OI latency spec).

### 1.5 Kite Connect as primary, NSE as context

Kite is the opposite profile: documented, authenticated, entitled.
WebSocket streaming supports up to **3,000 instruments per connection, 3
connections per API key**, in `ltp`/`quote`/`full` modes; `full` packets
include OI, OI day high/low, exchange timestamp and 5-level depth
([Kite WebSocket docs](https://kite.trade/docs/connect/v3/websocket/)).
The REST `/quote` endpoint returns full snapshots including
`open_interest` and depth for hundreds of instruments per call
([Kite market-quotes docs](https://kite.trade/docs/connect/v3/market-quotes/)).
Documented rate limits: quotes 1/sec, historical 3/sec, orders/other
10/sec, with HTTP 429 on breach ([ai-trading.in Kite checklist](https://www.ai-trading.in/blog/kite-connect-api-for-algo-trading-what-to-check)).
Live/historical data requires the paid Connect plan (₹500/month per app
as reported Dec 2026) ([Vaaya](https://vaaya.ai/blog/nse-api)).

| Dimension | Kite Connect (primary) | NSE website (fallback/display) |
|---|---|---|
| Legitimacy | Licensed via broker account | Terms prohibit automated collection; personal low-frequency only |
| Latency | Tick WebSocket; OI in `full` mode (still bounded by exchange OI cadence) | Seconds–minutes; OI ~3-min cadence |
| Coverage | Any tradable instrument incl. all option strikes you subscribe; depth, circuit limits | Pre-aggregated: 139 indices, top-20 movers, one chain per call |
| Reliability | Documented limits, typed errors | Undocumented; endpoints die (legacy chain 404), 403/empty-body failure modes |
| What it's best for | Tradable quotes, spread/depth checks, paper fills, OI per subscribed strike, candles | Sector heatmap tiles, official index %/breadth, gainers/losers context, cross-check |

**Key insight:** for the strikes v5 actually trades, Kite `full`-mode OI
makes NSE chain polling largely redundant. NSE's unique value is
*aggregation* — sector indices, breadth, movers — that would cost many
Kite subscriptions to reconstruct. So: **Kite = tradable truth; NSE =
5-minute context layer that can fail without stopping the terminal.**

---

## 2. Evidence review

### 2.1 Sector rotation / trending-sector selection — mostly folklore intraday

The respectable evidence for sector/industry momentum is at **monthly**
horizons: Moskowitz & Grinblatt (1999) documented industry return
persistence at one-month intervals, and sector-momentum strategies inherit
momentum-crash risk in volatile, post-decline rebounds
([Gayed et al., NAAIM](https://www.naaim.org/wp-content/uploads/2020/10/2020-00F_Actively-Using-Passive-Sectors-to-Generate-Alpha-Using-the-VIX-Gayed.pdf)).
Even there, a 27-year test of S&P 500 sector rotation found 12-month
sector momentum returned only +0.19%/yr over SPY with a 95% band of
−2.6% to +3.7%, negative after 2008, and short-horizon rotation signals
vanished once overlapping windows were removed
([Sector Flow, 1999–2026](https://stockanalyzer.letaibuildit.com/sectorflow/)).
No credible study shows that "today's greenest NSE sector at 10:00"
predicts the next hours' stock returns after costs. **Grade: monthly
industry momentum B; intraday sector-timing D/C (untested-to-contradicted).**

What a heatmap *can* legitimately do: (a) tell a market-wide move apart
from money rotating between sectors; (b) provide a **breadth/regime
veto** — e.g. don't take long breakouts when the stock's sector is red
and falling while the index is flat; (c) rank *where to look first* so
the scanner's limited attention goes to names with a tailwind. That is
triage, not alpha. The related index-level result that *does* have
support is intraday momentum: the first half-hour return (from prior
close) predicts the last half-hour return in S&P 500 ETF data 1993–2013,
stronger on high-volume/volatile days ([Gao et al., JFE 2018](https://econpapers.repec.org/article/eeejfinec/v_3a129_3ay_3a2018_3ai_3a2_3ap_3a394-414.htm)).
Transfer to NIFTY is plausible but unproven in this research, and it is a
*market-direction* effect, not a sector-picking effect. **Grade B for
index intraday momentum (US), C for NSE transfer.**

### 2.2 Gap / >2% movers at the open — continuation is the wrong default

This is the most decision-relevant evidence in the report. On **547,951
overnight gaps in NSE equities (2015–2026)**, 78.8% filled same-session —
but split by size, small gaps fill ~88% while **large gaps fill only
34–38%**, and a >3% gap fills 38% same-day and is still unfilled 37% a
week later. More importantly, open→close returns are **monotonic against
the gap**: the bigger the gap up, the more negative the session;
continuation hit-rates are **below 50% in every bucket**. A −3% gap
bounces +1.50% above the average session; an up-gap *extending* an
existing 20-day uptrend fades hardest (−1.41%). The whole cash session
also has a −0.13% average drift (equity drift happens overnight), which
inflates naive "gaps fade" readings. Results are gross of costs, with
survivorship and no earnings conditioning — so they argue *against*
chasing, not *for* a mechanical fade strategy
([alphabench NSE gap study](https://www.alphabench.in/blog/do-gaps-fill-nse)).
**Grade A− for "don't chase gap-ups at open"; C for trading the fade.**

US evidence points the same way: positive overnight returns tend to
reverse intraday, linked to attention-driven retail buying at the open
(Berkman et al., summarised in [tradestocksandforex](https://www.tradestocksandforex.com/stock-gaps-up-then-falls/)),
and a 2026 backtest of US small-cap "gap and go" (≥10% gaps, new-high
entry 09:30–10:30 ET, after costs) lost money (PF 0.87, 1,049 trades);
**relative-volume filters did not save it** (PF 0.91–0.93 at best), while
price/liquidity and a calm prior day mattered more
([trade-4 gap-and-go backtest](https://trade-4.com/blog/gap-and-go-strategy-backtest)).
Different market and gap size, same lesson: **RVOL is a liquidity/attention
filter, not proof of continuation.** **Grade B.**

Practical reading for ">2% at open" selection:
- A >2% print at 09:15 is mostly *information already in the price* plus
  opening-auction noise. Buying it immediately pays the worst spread/
  slippage of the day for a <50% continuation base rate.
- Continuation, when it happens, must be *earned after the open*: hold
  above opening range/VWAP, make a higher high after 09:30–09:45, sector
  confirming, volume sustained (not just first-5-minutes spike).
- The symmetric opportunity the data actually supports testing is
  **fade/mean-reversion of extended up-gaps** and **bounce of down-gaps
  against an uptrend** — but only as paper hypotheses with costs, since
  the NSE study is gross and open-execution slippage is severe.
- Time-of-day: first 15 minutes = noise/auction; 09:30–11:00 = cleanest
  confirmation window; midday = drift/decay; last hour has the Gao et al.
  index-momentum tailwind but option theta is brutal then.

### 2.3 OI support/resistance, walls, PCR, max pain — positioning, not prophecy

The popular reading — highest CE OI above spot = resistance (writers
expect price below it), highest PE OI below = support — has a mechanism
story (large writers hedge/defend) but the public chain cannot show
*who* holds which side. If market makers are long options at a strike,
their hedging dampens moves (pin-like); if short, hedging amplifies
moves — **the same heavy OI can calm or accelerate price**, and writers
rushing to buy back turn "resistance" into fuel
([finance-is-easy option-chain lesson](https://finance-is-easy.vercel.app/lesson/technical-analysis/06-reading-the-option-chain)).
That writer-vs-buyer ambiguity is fatal to any deterministic wall rule.
**Grade C (folklore with a mechanism, no directional test passed).**

Direct tests of the strongest version — expiry pinning to max pain/max
OI — **fail**:
- NIFTY weekly expiries 2021–2025 (215 expiries, 1-min OI): price moved
  toward the max-OI pin only 47.5% (2021–23) and 45.6% (2024–25) of the
  time — *less* than on non-expiry control days (51–53%); buying the ATM
  option toward the pin lost ~10 option points/trade, mostly theta
  ([SthiraQuant](https://sthiraquant.in/graveyard/max-oi-expiry-pin)).
- US names 2017–2026 (8,241 symbol-expiries): max pain beat a same-distance
  placebo level only 49.6%/44.1% (discovery/holdout); spot itself was a
  better close predictor ([FlashAlpha max-pain study](https://flashalpha.com/articles/max-pain-options-explained-complete-guide)).
- Morning max pain on Indian expiries missed the close by more (median
  0.29%) than assuming no move (0.20%); end-of-day agreement is mechanical
  because max pain is recomputed from live OI near spot
  ([marketseasy.dev](https://medium.com/@marketseasy.dev/every-expiry-morning-someone-posts-the-max-pain-level-and-calls-it-the-target-7ddc86e19c98)).

**Grade D: max-pain pinning as a trade trigger is contradicted.** OI
walls may still be logged as *where positioning sits* (e.g. "spot is
0.4% below max-CE strike; a breakout through it may accelerate via
short-covering") — a risk/context note, never an entry reason.

**PCR:** the credible evidence is at multi-day horizons, not intraday.
On NIFTY, OI-PCR showed predictive causality at ~12-day scale and
volume-PCR at ~2.5 days in a frequency-domain study
([Jena 2019, Economies](https://www.researchgate.net/publication/344962171_Put-Call_Ratio_Volume_vs_Open_Interest_in_Predicting_Market_Return_A_Frequency_Domain_Rolling_Causality_Analysis/fulltext/60952379299bf1ad8d81f44a/Put-Call_Ratio_Volume-vs-Open_Interest_in_Predicting_Market_Return_A_Frequency_Domain_Rolling_Causality_Analysis.pdf));
US CBOE PCR quintiles had no next-day signal (t=0.38) and only a modest
21-day contrarian spread ([iPresage](https://www.ipresage.com/research/put-call-ratio-predictive)).
Intraday PCR thresholds ("PCR > 1.2 = bullish, buy calls") are **Grade C
folklore**. Use PCR only as a slow sentiment gauge / extreme veto, and
always state which PCR (OI vs volume, which expiry) — they are different
numbers. **Change in OI** is more informative than level *when combined
with price* (price↑+OI↑ = fresh longs vs price↑+OI↓ = short covering),
but it is cumulative-vs-yesterday, 3-min stale, and still side-ambiguous
for options. **Grade C+ as confirmation, D as standalone trigger.**

### 2.4 1st OTM vs ATM economics

Textbook Greeks, no controversy: ATM delta ≈ 0.50, 1st-OTM typically
~0.30–0.40 depending on strike spacing, DTE and IV; OTM premium is 100%
extrinsic, breakeven needs a larger underlying move (strike + premium),
and ATM strikes are usually most liquid with tightest spreads while far
OTM spreads widen ([Alice Blue ITM/ATM/OTM](https://aliceblueonline.com/blog/difference-between-itm-otm-atm-in-call-and-put-options);
[TradingWithHak options guide](https://www.tradingwithhak.com/options-guide)).
Three costs compound against 1st-OTM for intraday buying:
1. **Delta:** each underlying point pays ~20–40% less than ATM, so the
   move must be bigger/faster to clear the same rupee target.
2. **Theta as % of premium:** absolute theta peaks near ATM, but as a
   *percentage of the cheaper OTM premium* decay is faster, and gamma
   means delta collapses if spot drifts away — the position can lose
   half its value on a small adverse move plus an hour of decay.
3. **Spread as % of premium:** a ₹1 spread is 1% of a ₹100 ATM premium
   but 2.5% of a ₹40 OTM premium, paid twice (entry+exit) before
   brokerage/STT. On stock options with wide books this alone can exceed
   any plausible edge — recall prior gross expectancy was ~zero *before*
   these costs.

1st-OTM's only real advantages: lower capital per lot (more lots / defined
max loss per lot) and higher % payoff *if* a large fast move occurs.
That is a lottery-shaped payoff, attractive exactly when base rates are
<50%. **Grade A for the arithmetic; the burden of proof is on 1st-OTM.**
v5 should paper-trade ATM and 1st-OTM as a *paired* comparison on the
same signals, with spread/theta logged, and let ≥200 trades decide.

---

## 3. Folklore vs evidence — summary table

| Claim | Grade | Verdict |
|---|---|---|
| Kite WebSocket/`full` OI is the tradable primary feed | A | Build on it |
| NSE `allIndices`/variations are useful 5-min context | B | Cache, label stale, fail soft |
| Legacy `option-chain-indices` still works | D | Dead (404/empty); use v3+expiry or Kite |
| Sector heatmap picks intraday winners | C/D | Triage/veto only |
| First-half-hour index direction persists to close | B (US) / C (NSE) | Test on NIFTY, don't assume |
| >2% gap-up at open continues ("gap and go") | D | NSE continuation <50% every bucket |
| High RVOL confirms continuation | C | Liquidity filter; didn't rescue PF |
| Max CE/PE OI = resistance/support walls | C | Positioning note, side-ambiguous |
| Expiry pinning to max pain | D | Failed NIFTY + US placebo tests |
| Intraday PCR threshold triggers trades | C | Evidence is multi-day, contrarian |
| 1st-OTM is "cheaper/better leverage" intraday | D as stated | Cheaper premium, worse delta/theta%/spread% |

---

## 4. Data architecture recommendation

```
Kite Connect (primary, entitled)
  WebSocket full mode: index, sector proxies/stocks, candidate option strikes
    -> LTP, depth/spread, volume, OI + OI day hi/lo, exchange timestamp
  REST /quote (≤1/sec): snapshot repair, circuit limits
  Historical (≤3/sec): candles, RVOL baselines, prior-day OI/close
        |
        v
Signal engine (price-triggered only) ----> paper fills at bid/ask + costs
        ^                                        (never LTP/mid fills)
        | context + vetoes only
NSE website (secondary, respectful, optional)
  5-min poll, single session, cache, serve-stale:
    /api/allIndices                       -> sector heatmap, breadth, VIX
    /api/live-analysis-variations?index=gainers|loosers -> movers context
    /api/live-analysis-oi-spurts-underlyings            -> OI-buildup context
    /api/option-chain-v3 (+contract-info, expiry)       -> chain cross-check
  10s timeout · 1 retry after re-warm on 401/403 · exponential backoff
  (5m -> 15m -> 30m) · circuit-breaker: 3 failures = NSE layer OFF for day
  Every tile labelled: source + as-of time + age; STALE badge if >10 min
```

Rules: (1) No signal may *require* NSE data; if NSE is down, heatmap shows
last cached with STALE label or "unavailable", trading logic unchanged.
(2) Validate every NSE payload (non-empty, timestamp moved, sane ranges);
empty-200 is a failure, not zeros. (3) Normalise OI units at ingest
(contracts vs shares) with the lot size stored beside the value.
(4) Log raw NSE snapshots + Kite ticks around every paper trade so rules
can be audited without lookahead. (5) Respectful polling only — 5-min
cadence is ~75 requests/day for three endpoints, far below any reported
throttle; no rotation, no bypass, stop on persistent 403.

---

## 5. Concrete rule recommendations for v5 (freeze, then paper-test)

### 5.1 Sector ranking (context/veto, not signal)
- Rank ~11–17 sector indices from cached `allIndices` by % change, but
  display **relative strength vs NIFTY 50** (sector% − NIFTY%) and
  advances/declines breadth; a sector up only because the market is up
  is not "trending".
- **Tailwind filter:** long candidates only from sectors with RS > 0 and
  breadth ≥ 60% advancing; short/PE candidates only from RS < 0 sectors.
  Opposite-sector names are vetoed, not traded against the heatmap.
- **Persistence check:** sector must be top-5 (or bottom-5) at two
  consecutive 5-min snapshots ≥15 min apart; one-snapshot spikes are noise.
- Log sector rank/RS at entry for every trade; after 200 trades, test
  whether the filter added anything. If not, drop it — do not tune it.

### 5.2 >2% mover selection (confirmation, never chase)
- Universe: F&O stocks only, price ≥ ₹100, prior-day turnover in top
  ~100; exclude circuit-locked, results/news-day (if flagged), and
  spread > 0.15% in equity.
- **No entries 09:15–09:30.** A >2% open is a watchlist event only.
- Entry window 09:30–11:30, requiring *all* of: price holds above
  opening-range high (15-min) **and** VWAP; higher high after 09:30;
  RVOL ≥ 1.5× same-time-of-day 20-day baseline *sustained* (not just
  first 5 min); sector tailwind per §5.1; index not against the trade.
- **Extension veto:** if already >4% from prior close or >2.5× ATR(14)
  intraday range consumed, skip — extended up-gaps fade hardest.
- Cap 2–3 names/day, ranked by (RS vs sector + RVOL + proximity to
  opening-range breakout), not by raw % gain. Raw-% ranking selects the
  most extended, most fade-prone names.
- Separately paper-test the **fade hypothesis** (short/PE on extended
  up-gap failing VWAP) as its own frozen strategy; do not blend the two.

### 5.3 OI S/R + 1st-OTM paper entry
- Compute max-CE / max-PE strikes, PCR (state expiry + OI-based), and
  ΔOI from Kite `full`-mode OI (NSE v3 chain as cross-check only).
  Display as context bands with as-of time; **never as entry triggers.**
- **Vetoes:** no long CE into max-CE wall within 0.3% above spot unless
  spot has already closed a 5-min candle through it (then it's a
  breakout/short-covering setup, sized smaller); mirror for PE/support.
  Extreme PCR (<0.6 or >1.4, nearest expiry) = reduce size / require
  stronger price confirmation, not a contrarian entry by itself.
- **Strike choice:** default **ATM** (delta ~0.45–0.55). 1st-OTM allowed
  only in the paired-test arm, and only if: premium ≥ ₹20 (index) /
  spread ≤ 2% of premium and ≤ ₹2, depth ≥ 5 lots both sides, DTE ≥ 1
  (no expiry-day OTM buying — theta evidence is damning), IV not in top
  decile vs 20-day (avoid buying inflated vol after the gap).
- Paper fills: buy at ask, sell at bid, plus brokerage/STT/fees and
  0.5–1 tick slippage; time-stop 60–90 min or 14:30, whichever first;
  premium stop −30%, target +50% (test, don't assume). Risk ≤0.75% of
  paper capital/trade, max 3 trades/day, daily loss halt −2%.
- **Decision rule:** after ≥200 frozen-rule paper trades, keep 1st-OTM
  only if it beats ATM on net PF *and* expectancy after all costs in the
  paired arm; otherwise ATM-only. Same 200-trade bar for sector filter,
  RVOL threshold, and OI vetoes — each must earn its place or be removed.

### 5.4 What would change these conclusions
Licensed tick/OI history enabling a proper NSE intraday backtest with
spread-aware fills; a pre-registered forward paper sample ≥200 trades
per arm; or published NSE-specific replication of intraday momentum /
OI-wall effects with placebo controls. Until then: **paper only, small,
honest fills, and no claim of edge.**

---

## Sources

- NSE endpoints/status: [TradeEntry OI docs](https://docs.tradeentry.in/docs/developer/packages/nseieod/nseieod-oi-analysis) · [charan1922 nse-module](https://github.com/charan1922/ai-oi-trade-finder/blob/HEAD/tracking/nse-module.md) · [hedgeboi2 nse-api-quirks](https://github.com/golem-guy/hedgeboi2/blob/HEAD/.claude/skills/nse-api-quirks/SKILL.md) · [jainarham32 nse-market-data](https://github.com/jainarham32-creator/trading/blob/HEAD/.claude/skills/nse-market-data/SKILL.md) · [aakash-jain-1 market-pulse](https://github.com/aakash-jain-1/nse-market-pulse/blob/HEAD/AGENTS.md) · [TutLogic](https://tutlogic.com/how-to-fetch-indices-data-from-nse-india-using-python/) · [MarketNetra API guide](https://marketnetra.in/blog/nse-api-market-data-access-free-paid-sources-india)
- Terms/latency: [NSE terms](https://marketlens.nseindia.in/terms-of-use) · [DalalOS](https://dalalos.in/guides/nse-api-python) · [PSI change-in-OI](https://psimarkets.in/learn/change-in-oi) · [Fyers OI frequency](https://fyers.in/community/t/option-chain-update-frequqency/21050)
- Kite: [WebSocket docs](https://kite.trade/docs/connect/v3/websocket/) · [Market quotes docs](https://kite.trade/docs/connect/v3/market-quotes/) · [Rate-limit checklist](https://www.ai-trading.in/blog/kite-connect-api-for-algo-trading-what-to-check) · [Vaaya API comparison](https://vaaya.ai/blog/nse-api)
- Evidence: [alphabench NSE gaps](https://www.alphabench.in/blog/do-gaps-fill-nse) · [trade-4 gap-and-go](https://trade-4.com/blog/gap-and-go-strategy-backtest) · [Gao et al. 2018](https://econpapers.repec.org/article/eeejfinec/v_3a129_3ay_3a2018_3ai_3a2_3ap_3a394-414.htm) · [Sector Flow 27y](https://stockanalyzer.letaibuildit.com/sectorflow/) · [SthiraQuant max-OI pin](https://sthiraquant.in/graveyard/max-oi-expiry-pin) · [FlashAlpha max pain](https://flashalpha.com/articles/max-pain-options-explained-complete-guide) · [iPresage PCR](https://www.ipresage.com/research/put-call-ratio-predictive) · [Alice Blue ATM/OTM](https://aliceblueonline.com/blog/difference-between-itm-otm-atm-in-call-and-put-options) · [SEBI via Moneylife](https://www.moneylife.in/article/93-percentage-of-individual-traders-lost-rs18-lakh-crore-in-equity-fo-in-past-3-years-sebi/75210.html)

*Research only, not investment advice. Paper trading only; profitability unproven.*
