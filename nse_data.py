"""NSE sector-heatmap + top gainers/losers data (v5). Paper/research only, no orders.

Two halves, kept apart on purpose:

* Pure parsers -- ``parse_sector_heatmap(payload)`` and ``parse_movers(payload)``
  turn already-downloaded NSE-shaped JSON into typed rows. No network, fully
  unit-testable with fixtures.
* Isolated network -- ``fetch_sector_heatmap()`` / ``fetch_movers(kind)`` are
  the ONLY functions here that touch the network. They do the normal browser
  session-cookie handshake (GET the NSE homepage first, then the JSON API the
  public website itself uses), send a browser-like User-Agent, use timeouts,
  cache for 5 minutes, and back off exponentially on HTTP 403/429 (max 2
  retries). No bypass tricks: if NSE refuses, we stop and fall back.

Fallback order on failure: (1) the last good cached result, flagged
``stale=True``; (2) clearly-labelled DEMO fixture data (``source="DEMO"``).
Demo data is synthetic and must never be presented as live market data --
the UI is expected to show the source label whenever it is not "NSE".

Endpoints (the same JSON the public nseindia.com pages load):
  * sector heatmap : /api/allIndices
  * gainers/losers : /api/live-analysis-variations?index=gainers|losers

``requests`` is used (it is in requirements.txt) and imported lazily inside
the fetch functions, so the parsers import fine without it.
"""
import math
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

try:  # IST without depending on pytz being importable at parse time
    from zoneinfo import ZoneInfo
    IST = ZoneInfo("Asia/Kolkata")
except Exception:  # pragma: no cover
    IST = timezone(timedelta(hours=5, minutes=30))

HOME_URL = "https://www.nseindia.com/"
ALL_INDICES_URL = "https://www.nseindia.com/api/allIndices"
MOVERS_URL = "https://www.nseindia.com/api/live-analysis-variations?index={kind}"
CACHE_TTL_S = 300.0          # 5 minutes
MAX_RETRIES = 2              # retries after the first attempt, 403/429 only
BACKOFF_BASE_S = 1.0         # sleep 1s, then 2s

HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": HOME_URL,
}

# Broad-market / strategy indices that appear in allIndices but are not sectors.
_BROAD_MARKERS = (
    "NIFTY 50", "NIFTY NEXT 50", "NIFTY 100", "NIFTY 200", "NIFTY 500",
    "MIDCAP", "SMALLCAP", "MICROCAP", "TOTAL MARKET", "INDIA VIX",
    "ALPHA", "LOW VOLATILITY", "HIGH BETA", "QUALITY", "VALUE 20",
    "MOMENTUM 30", "DIVIDEND", "GROWTH SECTORS", "EQUAL WEIGHT",
    "LARGEMIDCAP", "MULTICAP", "FOCUSED", "IPO", "SHARIAH", "ESG",
    "CPSE", "PSE", "MNC", "SERVICES SECTOR", "INDIA CONSUMPTION",
    "INDIA DIGITAL", "INDIA MANUFACTURING", "INDIA DEFENCE", "INDIA TOURISM",
    "CAPITAL MARKETS", "NEW AGE", "WAVES", "EV & NEW AGE", "HOUSING",
    "MOBILITY", "RAILWAYS", "TRANSPORTATION", "CORE SECTORS",
)


# --------------------------------------------------------------------------- rows
@dataclass
class SectorRow:
    """One sector index from the heatmap. Prices/% are as NSE reports them."""
    name: str
    last: float = None
    pct_change: float = None
    advances: int = None
    declines: int = None
    unchanged: int = None
    open: float = None
    high: float = None
    low: float = None
    prev_close: float = None

    @property
    def breadth_share(self):
        """Advances / (advances+declines), 0..1, or None if breadth is absent."""
        if self.advances is None or self.declines is None:
            return None
        total = self.advances + self.declines
        return self.advances / total if total > 0 else None


@dataclass
class MoverRow:
    """One top-gainer/loser stock row. NSE movers carry no sector -- the
    scanner needs a symbol->sector map (see sector_scanner.select_movers)."""
    symbol: str
    last: float = None
    pct_change: float = None
    volume: float = None
    turnover: float = None
    open: float = None
    high: float = None
    low: float = None
    prev_close: float = None
    series: str = None


@dataclass
class FetchResult:
    """What every fetch_* returns. ``source`` is 'NSE' or 'DEMO' -- display it."""
    data: list = field(default_factory=list)
    source: str = "DEMO"
    fetched_at: datetime = None
    stale: bool = True
    error: str = None

    @property
    def is_demo(self):
        return self.source != "NSE"


# --------------------------------------------------------------------------- parsing helpers
def _num(value):
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value) if math.isfinite(value) else None
    text = re.sub(r"[,\s%]", "", str(value))
    if text in ("", "-", "--", "NA", "nan", "None"):
        return None
    try:
        out = float(text)
    except ValueError:
        return None
    return out if math.isfinite(out) else None


def _int(value):
    out = _num(value)
    return int(out) if out is not None else None


def _first(row, *names):
    for name in names:
        if isinstance(row, dict) and name in row:
            out = _num(row.get(name))
            if out is not None:
                return out
    return None


def _is_sector_name(name):
    upper = str(name or "").strip().upper()
    if not upper:
        return False
    return not any(marker in upper for marker in _BROAD_MARKERS)


# --------------------------------------------------------------------------- pure parsers
def parse_sector_heatmap(payload, include_broad=False):
    """allIndices-style payload -> list[SectorRow], in payload order.

    Accepts ``{"data": [...]}`` or a bare list. Each row uses NSE field names
    (index/indexSymbol, last, percentChange, advances/declines/unchanged as
    strings, open/high/low/previousClose); common aliases are tolerated.
    Broad-market and strategy indices are dropped unless ``include_broad``;
    if that filter would empty the list (unfamiliar payload), all rows are
    kept rather than returning nothing. Rows without a name or %change drop.
    """
    rows_in = payload.get("data") if isinstance(payload, dict) else payload
    out = []
    for row in rows_in or []:
        if not isinstance(row, dict):
            continue
        name = str(row.get("index") or row.get("indexSymbol")
                   or row.get("name") or row.get("symbol") or "").strip()
        pct = _first(row, "percentChange", "perChange", "pChange", "pct_change")
        last = _first(row, "last", "lastPrice", "ltp")
        prev = _first(row, "previousClose", "prevClose", "prev_close")
        if pct is None and last is not None and prev:
            pct = (last / prev - 1.0) * 100.0
        if not name or pct is None:
            continue
        out.append(SectorRow(
            name=name, last=last, pct_change=pct,
            advances=_int(row.get("advances")), declines=_int(row.get("declines")),
            unchanged=_int(row.get("unchanged")),
            open=_first(row, "open", "openPrice"), high=_first(row, "high", "highPrice"),
            low=_first(row, "low", "lowPrice"), prev_close=prev))
    if include_broad:
        return out
    sectors = [r for r in out if _is_sector_name(r.name)]
    return sectors or out


def _mover_rows(rows_in):
    out, seen = [], set()
    for row in rows_in or []:
        if not isinstance(row, dict):
            continue
        symbol = str(row.get("symbol") or row.get("SYMBOL") or "").strip().upper()
        if not symbol or symbol in seen:
            continue
        last = _first(row, "ltp", "lastPrice", "last", "closePrice")
        prev = _first(row, "prev_price", "prevClose", "previousClose", "prev_close")
        pct = _first(row, "perChange", "percentChange", "pChange", "pct_change")
        if pct is None and last is not None and prev:
            pct = (last / prev - 1.0) * 100.0
        if pct is None:
            continue
        seen.add(symbol)
        out.append(MoverRow(
            symbol=symbol, last=last, pct_change=pct,
            volume=_first(row, "trade_quantity", "totalTradedVolume", "volume", "qty"),
            turnover=_first(row, "turnover", "totalTradedValue"),
            open=_first(row, "openPrice", "open"), high=_first(row, "highPrice", "high"),
            low=_first(row, "lowPrice", "low"), prev_close=prev,
            series=(str(row["series"]).strip() if row.get("series") else None)))
    return out


def parse_movers(payload):
    """live-analysis-variations-style payload -> list[MoverRow].

    Real shape is grouped: ``{"allSec": {"data": [...]}, "NIFTY": {"data":
    [...]}, ...}`` -- ``allSec`` (all securities) is preferred, then NIFTY,
    then every group merged and de-duplicated by symbol. A flat
    ``{"data": [...]}`` or a bare list is also accepted.
    """
    if isinstance(payload, list):
        return _mover_rows(payload)
    if not isinstance(payload, dict):
        return []
    if isinstance(payload.get("data"), list):
        return _mover_rows(payload["data"])
    for key in ("allSec", "NIFTY", "all"):
        group = payload.get(key)
        if isinstance(group, dict) and isinstance(group.get("data"), list):
            rows = _mover_rows(group["data"])
            if rows:
                return rows
    merged = []
    for group in payload.values():
        if isinstance(group, dict) and isinstance(group.get("data"), list):
            merged.extend(group["data"])
    return _mover_rows(merged)


# --------------------------------------------------------------------------- demo fixtures
def demo_sector_rows():
    """Synthetic heatmap for offline/demo use. NOT live data -- label it DEMO."""
    raw = [
        ("NIFTY IT", 41250.0, 1.42, 8, 2), ("NIFTY BANK", 51280.0, 0.86, 9, 3),
        ("NIFTY AUTO", 23840.0, 0.64, 11, 4), ("NIFTY PHARMA", 22110.0, 0.31, 12, 8),
        ("NIFTY FMCG", 58920.0, 0.08, 9, 6), ("NIFTY ENERGY", 38450.0, -0.22, 4, 6),
        ("NIFTY METAL", 9310.0, -0.78, 3, 12), ("NIFTY REALTY", 968.0, -1.15, 1, 9),
        ("NIFTY MEDIA", 1742.0, -1.58, 2, 8),
    ]
    return [SectorRow(name=n, last=last, pct_change=pct, advances=a, declines=d,
                      unchanged=0, prev_close=round(last / (1 + pct / 100.0), 2))
            for n, last, pct, a, d in raw]


def demo_mover_rows(kind="gainers"):
    """Synthetic movers for offline/demo use. NOT live data -- label it DEMO."""
    if str(kind).lower().startswith("los"):
        raw = [("DEMOALPHA", 412.5, -3.84, 1820000), ("DEMOBETA", 96.2, -3.10, 5400000),
               ("DEMOGAMMA", 1284.0, -2.47, 310000)]
    else:
        raw = [("DEMODELT", 1542.0, 4.26, 2210000), ("DEMOEPS", 688.4, 3.12, 1350000),
               ("DEMOFIN", 291.7, 2.38, 4800000)]
    return [MoverRow(symbol=s, last=last, pct_change=pct, volume=vol,
                     prev_close=round(last / (1 + pct / 100.0), 2), series="EQ")
            for s, last, pct, vol in raw]


# --------------------------------------------------------------------------- network (isolated)
_cache = {}   # key -> (monotonic_ts, FetchResult with source NSE)


def clear_cache():
    _cache.clear()


def _now_ist():
    return datetime.now(IST)


def _fetch_json(url, timeout, session=None, sleep=time.sleep):
    """GET homepage (session cookies) then `url`. Returns parsed JSON.

    Raises RuntimeError with a plain reason. Retries only on 403/429, at most
    MAX_RETRIES times, sleeping BACKOFF_BASE_S * 2**attempt between tries and
    re-doing the homepage handshake each time. No other evasion is attempted.
    """
    import requests  # lazy: parsers must import without the network stack

    sess = session or requests.Session()
    sess.headers.update(HEADERS)
    last_error = "no attempt made"
    for attempt in range(MAX_RETRIES + 1):
        try:
            sess.get(HOME_URL, timeout=timeout)
            resp = sess.get(url, timeout=timeout)
        except Exception as exc:  # offline / DNS / timeout: fall back, don't hammer
            raise RuntimeError(f"network error: {type(exc).__name__}: {str(exc)[:120]}")
        if resp.status_code == 200:
            try:
                return resp.json()
            except Exception as exc:
                raise RuntimeError(f"NSE returned non-JSON: {type(exc).__name__}")
        last_error = f"HTTP {resp.status_code} from NSE"
        if resp.status_code in (403, 429) and attempt < MAX_RETRIES:
            sleep(BACKOFF_BASE_S * (2 ** attempt))
            continue
        break
    raise RuntimeError(last_error + " (NSE is refusing this network; showing fallback)")


def _cached_or_fetch(key, url, parser, demo_rows, force_refresh, timeout,
                     session, allow_demo, sleep):
    now_mono = time.monotonic()
    hit = _cache.get(key)
    if hit and not force_refresh and now_mono - hit[0] < CACHE_TTL_S:
        cached = hit[1]
        return FetchResult(data=list(cached.data), source=cached.source,
                           fetched_at=cached.fetched_at, stale=False, error=None)
    try:
        payload = _fetch_json(url, timeout=timeout, session=session, sleep=sleep)
        rows = parser(payload)
        if not rows:
            raise RuntimeError("NSE answered but the list was empty")
    except RuntimeError as exc:
        if hit:  # last good data beats demo data, but say it is stale
            cached = hit[1]
            return FetchResult(data=list(cached.data), source=cached.source,
                               fetched_at=cached.fetched_at, stale=True,
                               error=str(exc))
        if not allow_demo:
            return FetchResult(data=[], source="DEMO", fetched_at=_now_ist(),
                               stale=True, error=str(exc))
        return FetchResult(data=demo_rows, source="DEMO", fetched_at=_now_ist(),
                           stale=True, error=str(exc))
    result = FetchResult(data=rows, source="NSE", fetched_at=_now_ist(),
                         stale=False, error=None)
    _cache[key] = (now_mono, result)
    return FetchResult(data=list(rows), source="NSE", fetched_at=result.fetched_at,
                       stale=False, error=None)


def fetch_sector_heatmap(force_refresh=False, timeout=10, session=None,
                         allow_demo=True, _sleep=time.sleep):
    """Sector heatmap rows, cached 5 min. -> FetchResult(list[SectorRow]).

    Never raises for network/blocking problems: check ``result.source``
    ('NSE' live, 'DEMO' synthetic fallback) and ``result.stale``/``error``.
    """
    return _cached_or_fetch("sectors", ALL_INDICES_URL, parse_sector_heatmap,
                            demo_sector_rows(), force_refresh, timeout,
                            session, allow_demo, _sleep)


def fetch_movers(kind="gainers", force_refresh=False, timeout=10, session=None,
                 allow_demo=True, _sleep=time.sleep):
    """Top gainers or losers, cached 5 min per kind. -> FetchResult(list[MoverRow]).

    ``kind`` is 'gainers' or 'losers'. Same fallback contract as
    fetch_sector_heatmap. Note: mover rows have no sector attached.
    """
    kind = "losers" if str(kind).lower().startswith("los") else "gainers"
    return _cached_or_fetch(f"movers:{kind}", MOVERS_URL.format(kind=kind),
                            parse_movers, demo_mover_rows(kind),
                            force_refresh, timeout, session, allow_demo, _sleep)
