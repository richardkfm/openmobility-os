"""Accident-density aggregation: snap accident points onto a street network.

This is the engine behind the map's "Density lines" view and the cycling
infrastructure gap analysis. It takes raw accident point features and a street
network (both GeoJSON) and accumulates a severity-weighted score per street so
the map can colour whole streets blue→red by accident density — the same idea
as the German Unfallatlas, but city-agnostic: the metric projection is derived
from the workspace centre, so it works for any municipality on Earth.

No shapely/numpy/rtree are available in the runtime; only ``pyproj`` (for a
local metric CRS) and the Python standard library. Snapping is a hand-rolled
point-to-segment nearest search accelerated by a uniform grid index, so the
cost stays manageable even for the thousands of points a real Unfallatlas
import produces.

Severity weighting reuses the project-wide convention (fatal×3, serious×2,
minor×1) so the score means the same thing here as in the measures engine.
"""

from __future__ import annotations

from measures.geo import SegmentGrid, iter_linestrings, make_projector, seg_dist2

# Same weights the rest of the codebase uses (measures.rules.safety,
# the map heatmap). Kept local to avoid a hard cross-module import, but
# intentionally identical so the score is comparable across features.
# "injury" is what registers report that do not grade injuries (e.g. the Dutch one).
# It weighs like a minor injury, the lowest it can be, so it never overstates.
SEVERITY_WEIGHT = {"fatal": 3, "serious": 2, "minor": 1, "injury": 1}

DEFAULT_SNAP_M = 25.0
DEFAULT_GAP_M = 20.0
DEFAULT_MIN_SCORE = 3


# --------------------------------------------------------------------------- #
# Geometry helpers
# --------------------------------------------------------------------------- #
# The projection, the segment index and the point-to-segment primitive all live
# in measures.geo, which several modules share. Kept under the old private names
# so existing callers here read unchanged.
_make_projector = make_projector
_iter_linestrings = iter_linestrings
_seg_dist2 = seg_dist2
_SegmentGrid = SegmentGrid


def _point_coords(geometry):
    if not geometry or geometry.get("type") != "Point":
        return None
    coords = geometry.get("coordinates") or []
    if len(coords) < 2:
        return None
    return coords[0], coords[1]


# --------------------------------------------------------------------------- #
# Street indexing
# --------------------------------------------------------------------------- #
def _street_name(props):
    for key in ("name", "street_name", "ref"):
        val = props.get(key)
        if val:
            return str(val)
    return ""


def _index_streets(streets, transform, snap_m):
    """Project street features and build a grid index keyed by street index.

    Returns (grid, street_meta) where street_meta[i] holds the original
    geometry + display name for the i-th street feature.
    """
    grid = _SegmentGrid(snap_m)
    meta = []
    for idx, feat in enumerate(streets):
        geom = feat.get("geometry") or {}
        props = feat.get("properties") or {}
        projected_lines = []
        has_segment = False
        for line in _iter_linestrings(geom):
            pts = [transform(c[0], c[1]) for c in line if len(c) >= 2]
            projected_lines.append(pts)
            for a, b in zip(pts, pts[1:]):
                grid.add_segment(idx, a[0], a[1], b[0], b[1])
                has_segment = True
        if not has_segment:
            meta.append(None)
            continue
        meta.append(
            {
                "geometry": geom,
                "name": _street_name(props),
                "osm_id": props.get("osm_id"),
                "projected_lines": projected_lines,
            }
        )
    return grid, meta


# --------------------------------------------------------------------------- #
# Accident filtering
# --------------------------------------------------------------------------- #
def _accident_modes(props):
    modes = props.get("involved_modes") or []
    if isinstance(modes, str):
        modes = [modes]
    return modes


def _filter_accidents(accidents, *, years, severities, modes):
    """Pre-filter accident features by year / severity / involved mode."""
    years = {int(y) for y in years} if years else None
    severities = set(severities) if severities else None
    modes = set(modes) if modes else None

    out = []
    for feat in accidents:
        props = feat.get("properties") or {}
        sev = props.get("severity", "minor")
        if severities is not None and sev not in severities:
            continue
        if years is not None:
            y = props.get("year")
            try:
                if y is None or int(y) not in years:
                    continue
            except (TypeError, ValueError):
                continue
        if modes is not None:
            if not (modes & set(_accident_modes(props))):
                continue
        out.append(feat)
    return out


# --------------------------------------------------------------------------- #
# Public API
# --------------------------------------------------------------------------- #
def aggregate_by_street(accidents, streets, *, center_lonlat, snap_m=DEFAULT_SNAP_M):
    """Snap accidents to nearest street and accumulate weighted scores.

    Returns (per_street, contributing, unsnapped) where per_street maps a
    street index → aggregate dict. Pure function; no Django dependency.
    """
    transform = _make_projector(center_lonlat)
    grid, meta = _index_streets(streets, transform, snap_m)

    per_street: dict[int, dict] = {}
    contributing = 0
    unsnapped = 0

    for feat in accidents:
        coords = _point_coords(feat.get("geometry"))
        if coords is None:
            unsnapped += 1
            continue
        px, py = transform(coords[0], coords[1])
        idx, dist = grid.nearest(px, py)
        if idx is None or dist > snap_m:
            unsnapped += 1
            continue

        props = feat.get("properties") or {}
        sev = props.get("severity", "minor")
        weight = SEVERITY_WEIGHT.get(sev, 1)

        agg = per_street.get(idx)
        if agg is None:
            agg = {
                "accident_count": 0,
                "severity_score": 0,
                "fatal": 0,
                "serious": 0,
                "minor": 0,
                "injury": 0,
                "by_mode": {},
            }
            per_street[idx] = agg
        agg["accident_count"] += 1
        agg["severity_score"] += weight
        if sev in ("fatal", "serious", "minor", "injury"):
            agg[sev] += 1
        for mode in _accident_modes(props):
            agg["by_mode"][mode] = agg["by_mode"].get(mode, 0) + 1
        contributing += 1

    return per_street, meta, contributing, unsnapped


def compute_density_lines(
    accidents,
    streets,
    *,
    center_lonlat,
    years=None,
    severities=None,
    modes=None,
    snap_m=DEFAULT_SNAP_M,
):
    """Build a coloured-LineString FeatureCollection for the density view.

    Each output feature is an original street geometry that received at least
    one matching accident, carrying the aggregate score and breakdown in its
    properties. A ``metadata`` block exposes the method and filter inputs so
    the result is transparent (CLAUDE.md principle 3).
    """
    filtered = _filter_accidents(
        accidents, years=years, severities=severities, modes=modes
    )

    if not streets:
        return {
            "type": "FeatureCollection",
            "features": [],
            "metadata": {
                "method": "none",
                "reason": "no_streets",
                "max_score": 0,
                "contributing_accidents": 0,
                "unsnapped_accidents": len(filtered),
                "snap_radius_m": snap_m,
                "filters": {"years": years, "severities": severities, "modes": modes},
            },
        }

    per_street, meta, contributing, unsnapped = aggregate_by_street(
        filtered, streets, center_lonlat=center_lonlat, snap_m=snap_m
    )

    features = []
    max_score = 0
    for idx, agg in per_street.items():
        info = meta[idx]
        if info is None:
            continue
        max_score = max(max_score, agg["severity_score"])
        features.append(
            {
                "type": "Feature",
                "geometry": info["geometry"],
                "properties": {
                    "street_name": info["name"],
                    "osm_id": info["osm_id"],
                    "accident_count": agg["accident_count"],
                    "severity_score": agg["severity_score"],
                    "fatal": agg["fatal"],
                    "serious": agg["serious"],
                    "minor": agg["minor"],
                    "injury": agg["injury"],
                    "by_mode": agg["by_mode"],
                    "snap_radius_m": snap_m,
                },
            }
        )

    return {
        "type": "FeatureCollection",
        "features": features,
        "metadata": {
            "method": "snapped",
            "max_score": max_score,
            "contributing_accidents": contributing,
            "unsnapped_accidents": unsnapped,
            "snap_radius_m": snap_m,
            "filters": {"years": years, "severities": severities, "modes": modes},
        },
    }


def find_cycling_gaps(
    accidents,
    streets,
    bike_ways,
    *,
    center_lonlat,
    snap_m=DEFAULT_SNAP_M,
    gap_m=DEFAULT_GAP_M,
    min_score=DEFAULT_MIN_SCORE,
):
    """Identify streets with many cyclist accidents and no nearby bike infra.

    Returns a list of dicts (sorted by score desc): one per "gap" street —
    a street whose cyclist-accident score is ≥ ``min_score`` and whose nearest
    bike way is farther than ``gap_m`` metres away. These are the segments
    worth prioritising for protected cycling infrastructure.
    """
    cyclist_accidents = _filter_accidents(
        accidents, years=None, severities=None, modes=["cyclist"]
    )
    if not cyclist_accidents or not streets:
        return []

    per_street, meta, _contrib, _unsnapped = aggregate_by_street(
        cyclist_accidents, streets, center_lonlat=center_lonlat, snap_m=snap_m
    )

    transform = _make_projector(center_lonlat)

    # Project bike-way segments once for the distance check.
    bike_segments = []
    for feat in bike_ways or []:
        for line in _iter_linestrings(feat.get("geometry") or {}):
            pts = [transform(c[0], c[1]) for c in line if len(c) >= 2]
            for a, b in zip(pts, pts[1:]):
                bike_segments.append((a[0], a[1], b[0], b[1]))

    def _nearest_bike_dist(projected_lines):
        if not bike_segments:
            return float("inf")
        best2 = float("inf")
        for pts in projected_lines:
            for px, py in pts:
                for x1, y1, x2, y2 in bike_segments:
                    d2 = _seg_dist2(px, py, x1, y1, x2, y2)
                    if d2 < best2:
                        best2 = d2
        return best2 ** 0.5

    gaps = []
    for idx, agg in per_street.items():
        if agg["severity_score"] < min_score:
            continue
        info = meta[idx]
        if info is None:
            continue
        bike_dist = _nearest_bike_dist(info["projected_lines"])
        if bike_dist <= gap_m:
            continue
        gaps.append(
            {
                "street_index": idx,
                "street_name": info["name"],
                "geometry": info["geometry"],
                "cyclist_accident_count": agg["accident_count"],
                "severity_score": agg["severity_score"],
                "nearest_bike_m": None if bike_dist == float("inf") else round(bike_dist, 1),
            }
        )

    gaps.sort(key=lambda g: g["severity_score"], reverse=True)
    return gaps
