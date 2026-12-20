"""Adapter: sector-scanner + OI outputs -> unified_strategy.UnifiedInputs fields.

v5 adds a sector scanner (sector_scanner.py) and OI levels (oi_levels.py).
The Unified Regime-Adaptive router already has inputs for exactly this
evidence -- ``sector_agreement``, ``oi_bias``, ``distance_to_wall_pct`` and
``breadth_pct_long`` -- so this module only translates; it does not change
any router rule (unified_strategy.py is untouched).

Mapping (all values market-signed, as UnifiedInputs expects: positive =
bullish-leaning market, whatever trade is being considered):

  breadth_pct_long  % of sector constituents advancing, advances-weighted
                    across sectors. Caller-supplied value wins; 50.0
                    (neutral) when no breadth is available anywhere.
  sector_agreement  -1..1. 70% from the breadth-weighted mean sector
                    %change (scaled by 1.0%: a +1% average sector move
                    saturates) + 30% from overall breadth tilt
                    ((breadth% - 50) / 50). Clamped to -1..1. The router
                    treats >= +0.2 as an up vote and <= -0.2 as a down vote.
  oi_bias           -1..1. 60% OI-change bias (fresh PE build vs CE build,
                    from oi_levels) + 40% PCR tilt ((PCR - 1) / 0.5 clamped;
                    PCR >= 1.1 already reads bullish in option_chain.analyze,
                    so the sign convention matches the existing codebase).
                    Whichever component is missing drops out; both missing
                    -> 0.0 (neutral, no evidence claimed).
  distance_to_wall_pct  Distance from spot to the NEAREST OI wall (support
                    or resistance), % of spot. The router caps the OI score
                    group when a wall is < 0.15% away (no room to move).
                    No wall known -> 1.0, the UnifiedInputs default.

Usage:
    fields = to_unified_fields(ranking, snapshot)          # exactly 4 keys
    inp = UnifiedInputs(..., **fields)
    # or, starting from an existing inputs object:
    inp = build_unified_inputs(base_inp, ranking, snapshot, spread_pct=0.4)
"""
from dataclasses import replace

from oi_levels import OILevels, OISnapshot
from sector_scanner import SectorRanking, rank_sectors, sector_breadth_pct
from unified_strategy import UnifiedInputs


def _clamp(x, lo, hi):
    return max(lo, min(hi, x))


def _ranking_of(sectors):
    if sectors is None:
        return SectorRanking()
    if isinstance(sectors, SectorRanking):
        return sectors
    return rank_sectors(sectors)


def _levels_of(oi):
    if oi is None:
        return None
    if isinstance(oi, OISnapshot):
        return oi.levels
    if isinstance(oi, OILevels):
        return oi
    if isinstance(oi, dict):
        return OILevels.from_dict(oi.get("levels", oi))
    return None


def to_unified_fields(sectors=None, oi=None, spot=None, breadth_pct_long=None):
    """Scanner/OI outputs -> dict with exactly the 4 UnifiedInputs fields.

    ``sectors``: SectorRanking or raw sector rows (SectorRow/dicts) or None.
    ``oi``: OISnapshot, OILevels, their dict form, or None.
    ``spot``: overrides levels.spot for the wall-distance calculation.
    ``breadth_pct_long``: overrides the sector-derived breadth when the
    caller has a better market-wide figure (e.g. NSE advances/declines).
    """
    ranking = _ranking_of(sectors)
    levels = _levels_of(oi)

    # ---- breadth
    breadth = breadth_pct_long
    if breadth is None:
        breadth = sector_breadth_pct(ranking)
    if breadth is None:
        breadth = 50.0
    breadth = _clamp(float(breadth), 0.0, 100.0)

    # ---- sector agreement
    if ranking.ranked:
        weights, weighted = [], 0.0
        for sector in ranking.ranked:
            constituents = (sector.advances or 0) + (sector.declines or 0)
            weight = constituents if constituents > 0 else 1
            weights.append(weight)
            weighted += weight * sector.pct_change
        mean_pct = weighted / sum(weights)
        agreement = 0.7 * _clamp(mean_pct / 1.0, -1.0, 1.0) \
            + 0.3 * _clamp((breadth - 50.0) / 50.0, -1.0, 1.0)
    else:
        agreement = 0.0
    sector_agreement = round(_clamp(agreement, -1.0, 1.0), 4)

    # ---- OI bias
    components = []
    if levels is not None and levels.oi_change_bias is not None:
        components.append((0.6, _clamp(levels.oi_change_bias, -1.0, 1.0)))
    if levels is not None and levels.pcr is not None:
        components.append((0.4, _clamp((levels.pcr - 1.0) / 0.5, -1.0, 1.0)))
    if components:
        oi_bias = sum(w * v for w, v in components) / sum(w for w, _ in components)
    else:
        oi_bias = 0.0
    oi_bias = round(_clamp(oi_bias, -1.0, 1.0), 4)

    # ---- distance to nearest wall
    distance = 1.0
    ref_spot = spot if spot else (levels.spot if levels is not None else None)
    if levels is not None and ref_spot:
        walls = [w for w in (levels.support, levels.resistance) if w]
        if walls:
            distance = min(abs(w - ref_spot) / ref_spot * 100.0 for w in walls)
    return {
        "sector_agreement": sector_agreement,
        "oi_bias": oi_bias,
        "distance_to_wall_pct": round(float(distance), 4),
        "breadth_pct_long": round(breadth, 2),
    }


def build_unified_inputs(base=None, sectors=None, oi=None, spot=None,
                         breadth_pct_long=None, **overrides):
    """UnifiedInputs with the 4 adapter fields applied (plus any overrides).

    ``base`` is an existing UnifiedInputs to start from (not mutated);
    overrides are UnifiedInputs field names, e.g. spread_pct=0.4. Adapter
    fields win over base but lose to explicit overrides.
    """
    fields = to_unified_fields(sectors=sectors, oi=oi, spot=spot,
                               breadth_pct_long=breadth_pct_long)
    fields.update(overrides)
    return replace(base or UnifiedInputs(), **fields)


def attach_data_quality(inp, measurements, required_types=None, now=None):
    """Attach market_data fail-closed quality to UnifiedInputs (v6).

    ``measurements``: iterable of market_data.Measurement. Returns a NEW
    UnifiedInputs with data_quality_status PASS/FAIL/UNKNOWN; decide()
    vetoes FAIL/UNKNOWN. Stale critical input therefore blocks trades
    instead of silently trading on old snapshots."""
    from market_data import fail_closed
    gate = fail_closed(list(measurements or ()), now=now,
                       required_types=required_types)
    return replace(inp, data_quality_status=gate.status,
                   data_quality_reasons=tuple(gate.reasons))
