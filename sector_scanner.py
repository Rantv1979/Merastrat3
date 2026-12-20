"""Sector-first stock scanner (v5) -- pure logic, no network, paper only.

Idea, stated plainly so it can be falsified by forward paper trades: at the
09:15 snapshot, first find which sectors are actually trending (index move
confirmed by breadth -- most stocks in the sector moving the same way), then
only look at stocks inside those sectors that have already moved >= 2% in
the sector's direction. A +2% stock in a falling sector is a lone wolf; a
+2% stock in a rising, broad sector has the wind behind it. The mirror image
applies on the short side. Everything else is ignored -- default is no pick.

This module is deliberately data-source agnostic: it accepts SectorRow /
MoverRow objects from nse_data.py, plain dicts, or its own StockRow. Sector
names are matched after normalisation ("NIFTY IT" == "IT" == "Information
Technology"), so a symbol->sector map from any source can be used.

Nothing here places orders or claims edge. Picks are candidates for the
paper book / Unified router, not recommendations.
"""
import math
import re
from dataclasses import dataclass, field

TREND_MIN_PCT = 0.30        # |sector %change| needed to call it trending
BREADTH_CONFIRM = 0.55      # breadth share confirming an up trend (<=0.45 down)
DEFAULT_THRESHOLD_PCT = 2.0

_SECTOR_ALIASES = {
    "INFORMATION TECHNOLOGY": "IT", "TECHNOLOGY": "IT",
    "BANKING": "BANK", "BANKS": "BANK",
    "FINANCIAL SERVICES": "FINANCIAL SERVICES", "FINANCE": "FINANCIAL SERVICES",
    "PHARMACEUTICALS": "PHARMA", "HEALTHCARE INDEX": "HEALTHCARE",
    "CONSUMER DURABLES": "CONSUMER DURABLES", "DURABLES": "CONSUMER DURABLES",
    "OIL AND GAS": "OIL & GAS", "OIL GAS": "OIL & GAS",
    "PSU BANKS": "PSU BANK", "PRIVATE BANKS": "PRIVATE BANK",
    "AUTOMOBILE": "AUTO", "AUTOMOBILES": "AUTO",
    "FAST MOVING CONSUMER GOODS": "FMCG", "CONSUMER GOODS": "FMCG",
    "METALS": "METAL", "REAL ESTATE": "REALTY",
}


def normalize_sector(name):
    """'NIFTY IT' / 'Information Technology' / 'IT' -> 'IT'. '' if unusable."""
    text = re.sub(r"[^A-Z0-9& ]", " ", str(name or "").upper())
    text = re.sub(r"\s+", " ", text).strip()
    for prefix in ("NIFTY ", "SENSEX ", "BSE ", "NSE "):
        if text.startswith(prefix):
            text = text[len(prefix):].strip()
            break
    return _SECTOR_ALIASES.get(text, text)


@dataclass
class StockRow:
    """One stock at the snapshot. Only symbol/sector/pct_change are essential."""
    symbol: str
    sector: str = None
    last: float = None
    pct_change: float = None
    volume: float = None
    rvol: float = None          # relative volume vs its own average; None = unknown
    open: float = None
    high: float = None
    low: float = None


@dataclass
class SectorRank:
    name: str                   # as supplied, e.g. "NIFTY IT"
    key: str                    # normalised, e.g. "IT"
    pct_change: float
    breadth_share: float = None  # 0..1 or None
    advances: int = None
    declines: int = None
    last: float = None
    score: float = 0.0          # pct_change + breadth tilt (see rank_sectors)
    direction: str = "FLAT"     # UP / DOWN / FLAT (trending or not)
    reason: str = ""


@dataclass
class SectorRanking:
    ranked: list = field(default_factory=list)        # all sectors, best score first
    trending_up: list = field(default_factory=list)   # SectorRank, strongest first
    trending_down: list = field(default_factory=list)  # SectorRank, weakest first


@dataclass
class ScannerPick:
    symbol: str
    sector: str                 # sector name as ranked, e.g. "NIFTY IT"
    direction: str              # LONG / SHORT
    last: float = None
    pct_change: float = None
    volume: float = None
    rvol: float = None
    score: float = 0.0
    sector_pct_change: float = None
    sector_breadth_share: float = None
    snapshot_time: str = "09:15"
    reason: str = ""
    stock: object = None        # the normalised StockRow this pick came from


# --------------------------------------------------------------------------- coercion
def _num(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def _get(row, *names):
    for name in names:
        value = row.get(name) if isinstance(row, dict) else getattr(row, name, None)
        if value is not None:
            return value
    return None


def _as_stock(row, sector_map=None):
    symbol = str(_get(row, "symbol", "name") or "").strip().upper()
    if not symbol:
        return None
    sector = _get(row, "sector", "sector_name", "industry")
    if not sector and sector_map:
        sector = sector_map.get(symbol) or sector_map.get(symbol.title())
    return StockRow(
        symbol=symbol, sector=str(sector).strip() if sector else None,
        last=_num(_get(row, "last", "ltp", "lastPrice", "close")),
        pct_change=_num(_get(row, "pct_change", "perChange", "percentChange", "pChange")),
        volume=_num(_get(row, "volume", "trade_quantity", "qty")),
        rvol=_num(_get(row, "rvol", "relative_volume", "rel_volume")),
        open=_num(_get(row, "open", "openPrice")), high=_num(_get(row, "high", "highPrice")),
        low=_num(_get(row, "low", "lowPrice")))


# --------------------------------------------------------------------------- ranking
def rank_sectors(rows):
    """Rank sector rows -> SectorRanking(ranked, trending_up, trending_down).

    Score = pct_change + breadth tilt, where the tilt is
    (breadth_share - 0.5) * 2, i.e. at most +/-1 percentage point: a sector
    up 0.8% with 9 of 10 stocks advancing outranks one up 0.8% on a single
    heavyweight. Missing breadth means no tilt (score = pct_change).

    A sector is trending UP when pct_change >= +0.30% and breadth does not
    contradict it (share >= 0.55, or unknown); trending DOWN is the mirror
    (<= -0.30% and share <= 0.45 or unknown). A positive index with most
    stocks falling is FLAT/conflicting, not a trend to ride.
    Accepts SectorRow objects or dicts with name/pct_change/advances/declines.
    """
    ranked = []
    for row in rows or []:
        name = str(_get(row, "name", "index", "symbol") or "").strip()
        pct = _num(_get(row, "pct_change", "perChange", "percentChange", "pChange"))
        if not name or pct is None:
            continue
        advances, declines = _get(row, "advances"), _get(row, "declines")
        advances = int(advances) if _num(advances) is not None else None
        declines = int(declines) if _num(declines) is not None else None
        share = _num(_get(row, "breadth_share"))
        if share is None and advances is not None and declines is not None \
                and (advances + declines) > 0:
            share = advances / (advances + declines)
        tilt = (share - 0.5) * 2.0 if share is not None else 0.0
        score = pct + tilt
        if pct >= TREND_MIN_PCT and (share is None or share >= BREADTH_CONFIRM):
            direction = "UP"
        elif pct <= -TREND_MIN_PCT and (share is None or share <= 1.0 - BREADTH_CONFIRM):
            direction = "DOWN"
        else:
            direction = "FLAT"
        breadth_txt = (f"{advances} up / {declines} down" if advances is not None
                       and declines is not None else "breadth unknown")
        if direction == "UP":
            reason = f"{name} trending up {pct:+.2f}% with breadth confirming ({breadth_txt})"
        elif direction == "DOWN":
            reason = f"{name} trending down {pct:+.2f}% with breadth confirming ({breadth_txt})"
        elif abs(pct) >= TREND_MIN_PCT:
            reason = f"{name} {pct:+.2f}% but breadth disagrees ({breadth_txt}) -- not a clean trend"
        else:
            reason = f"{name} flat ({pct:+.2f}%, {breadth_txt})"
        ranked.append(SectorRank(
            name=name, key=normalize_sector(name), pct_change=pct,
            breadth_share=share, advances=advances, declines=declines,
            last=_num(_get(row, "last", "ltp")), score=score,
            direction=direction, reason=reason))
    ranked.sort(key=lambda s: (-s.score, s.name))
    return SectorRanking(
        ranked=ranked,
        trending_up=[s for s in ranked if s.direction == "UP"],
        trending_down=sorted((s for s in ranked if s.direction == "DOWN"),
                             key=lambda s: (s.score, s.name)))


def sector_breadth_pct(ranking_or_rows):
    """Overall % of sector constituents advancing (advances-weighted), or None."""
    ranking = ranking_or_rows if isinstance(ranking_or_rows, SectorRanking) \
        else rank_sectors(ranking_or_rows)
    adv = sum(s.advances for s in ranking.ranked if s.advances is not None)
    dec = sum(s.declines for s in ranking.ranked if s.declines is not None)
    if adv + dec <= 0:
        return None
    return adv / (adv + dec) * 100.0


# --------------------------------------------------------------------------- selection
def select_movers(sectors, stocks, threshold_pct=DEFAULT_THRESHOLD_PCT,
                  snapshot_time="09:15", top_n=10, min_price=None,
                  min_volume=None, min_rvol=None, sector_map=None):
    """Aligned >threshold movers inside trending sectors -> list[ScannerPick].

    ``sectors``: a SectorRanking, or raw sector rows (ranked here).
    ``stocks``: StockRow / MoverRow / dicts. A stock's sector comes from its
    own ``sector`` field or from ``sector_map`` {symbol: sector}; stocks with
    no known sector, or in a non-trending sector, are never picked.

    LONG pick: sector trending UP and stock pct_change >= +threshold_pct.
    SHORT pick: sector trending DOWN and stock pct_change <= -threshold_pct.
    Optional gates (min_price / min_volume / min_rvol) exclude stocks whose
    value is below the gate OR unknown -- an unverifiable gate is not passed.

    Score = |stock %| + 0.75*|sector score| + 0.5*min(rvol, 3) (rvol term is
    0 when rvol is unknown). Picks are returned best-first, capped at
    ``top_n`` overall (both directions combined; None = no cap).
    """
    ranking = sectors if isinstance(sectors, SectorRanking) else rank_sectors(sectors)
    trending = {s.key: s for s in ranking.trending_up + ranking.trending_down}
    picks = []
    for raw in stocks or []:
        stock = _as_stock(raw, sector_map=sector_map)
        if stock is None or stock.pct_change is None or not stock.sector:
            continue
        sector = trending.get(normalize_sector(stock.sector))
        if sector is None:
            continue
        if sector.direction == "UP" and stock.pct_change >= threshold_pct:
            direction = "LONG"
        elif sector.direction == "DOWN" and stock.pct_change <= -threshold_pct:
            direction = "SHORT"
        else:
            continue  # right sector, wrong/insufficient move: not aligned
        if min_price is not None and (stock.last is None or stock.last < min_price):
            continue
        if min_volume is not None and (stock.volume is None or stock.volume < min_volume):
            continue
        if min_rvol is not None and (stock.rvol is None or stock.rvol < min_rvol):
            continue
        rvol_term = 0.5 * min(stock.rvol, 3.0) if stock.rvol is not None else 0.0
        score = abs(stock.pct_change) + 0.75 * abs(sector.score) + rvol_term
        breadth_txt = (f", {sector.advances} of {sector.advances + sector.declines} "
                       f"stocks advancing" if sector.advances is not None
                       and sector.declines is not None else "")
        rvol_txt = f", volume {stock.rvol:.1f}x its average" if stock.rvol is not None else ""
        verb = "rising" if direction == "LONG" else "falling"
        reason = (f"{stock.symbol} {stock.pct_change:+.2f}% at {snapshot_time} inside "
                  f"{sector.name} ({sector.pct_change:+.2f}%{breadth_txt}) -- stock and "
                  f"sector {verb} together{rvol_txt}; {direction} candidate (paper only)")
        picks.append(ScannerPick(
            symbol=stock.symbol, sector=sector.name, direction=direction,
            last=stock.last, pct_change=stock.pct_change, volume=stock.volume,
            rvol=stock.rvol, score=round(score, 4),
            sector_pct_change=sector.pct_change,
            sector_breadth_share=sector.breadth_share,
            snapshot_time=str(snapshot_time), reason=reason, stock=stock))
    picks.sort(key=lambda p: (-p.score, p.symbol))
    return picks if top_n is None else picks[:max(0, int(top_n))]
