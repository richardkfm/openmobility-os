"""Rule: propose protected bike lanes on main streets lacking one."""

from ..geo import SegmentGrid, iter_linestrings, make_projector, share_within
from ._common import MeasureCandidate, score, select_by_layer

# A street counts as covered when mapped bike infrastructure runs this close along
# at least this share of its length. Both are planning assumptions, not standards;
# they are stored in the evidence of the measure.
NEARBY_M = 20.0
COVERED_SHARE = 0.5


def _uncovered(streets, bike_ways, center_lonlat) -> int:
    """How many streets have no bike infrastructure along most of their length."""
    transform = make_projector(center_lonlat)
    grid = SegmentGrid(NEARBY_M)
    for way in bike_ways:
        for line in iter_linestrings(way.get("geometry")):
            grid.add_line(True, [transform(c[0], c[1]) for c in line if len(c) >= 2])

    uncovered = 0
    for street in streets:
        lines = [
            [transform(c[0], c[1]) for c in line if len(c) >= 2]
            for line in iter_linestrings(street.get("geometry"))
        ]
        uncovered += share_within(lines, grid, NEARBY_M) < COVERED_SHARE
    return uncovered


def rule_missing_protected_bike_lane(workspace, feature_sets):
    streets_fs = select_by_layer(feature_sets, "streets_with_speed") or select_by_layer(
        feature_sets, "streets"
    )
    # Prefer the strict dedicated-infrastructure layer (separated/protected
    # cycleways, tracks, bicycle roads, painted lanes) over the loose
    # bike_network layer, so "is there real bike infrastructure here?" is not
    # satisfied by roads merely tagged cycleway=no / shared_lane.
    bike_fs = select_by_layer(feature_sets, "dedicated_bike_network") or select_by_layer(
        feature_sets, "bike_network"
    )

    if not streets_fs:
        return []

    streets = streets_fs.feature_collection.get("features", [])
    bike_ways = bike_fs.feature_collection.get("features", []) if bike_fs else []

    # Main streets with high speed and no bike infrastructure nearby are candidates.
    main_streets = []
    for s in streets:
        tags = s.get("properties") or {}
        maxspeed = _parse_speed(tags.get("maxspeed"))
        highway = tags.get("highway", "")
        if highway in {"primary", "secondary", "tertiary"} and (maxspeed is None or maxspeed >= 40):
            main_streets.append(s)

    main_count = len(main_streets)
    # Any point works as the projection origin at city scale; fall back to the
    # network itself for a workspace that has no centre set.
    center = getattr(workspace, "center", None)
    if center is not None:
        origin = (center.x, center.y)
    else:
        first = next(
            (line[0] for s in main_streets for line in iter_linestrings(s.get("geometry"))), (0, 0)
        )
        origin = (first[0], first[1])
    gap_count = _uncovered(main_streets, bike_ways, origin)
    if gap_count == 0:
        return []

    gap_score = gap_count / main_count

    candidate = MeasureCandidate(
        slug="protected-bike-lanes-main-corridors",
        category="bike_infra",
        title_de="Geschützte Radwege auf Hauptkorridoren",
        title_en="Protected bike lanes on main corridors",
        summary_de=(
            f"{gap_count} von {main_count} Hauptstraßen-Abschnitten ohne kartierte "
            "Radinfrastruktur im Umfeld. Prüfung auf geschützte Radstreifen empfohlen."
        ),
        summary_en=(
            f"{gap_count} of {main_count} main-street segments have no mapped bike "
            "infrastructure alongside. Protected bike lanes recommended."
        ),
        description_de_md=(
            "## Befund\n"
            f"Im Workspace {workspace.name} wurden {main_count} Hauptstraßen-Segmente "
            f"mit Tempo 40+ (oder ohne erfasstes Tempolimit) gefunden. Bei {gap_count} davon "
            f"liegt auf dem größten Teil der Länge kein Radweg im Umkreis von {NEARBY_M:.0f} m "
            f"({len(bike_ways)} kartierte Radwege geprüft). Fehlende Einträge können auch "
            "Lücken in der Kartierung sein.\n\n"
            "## Vorschlag\n"
            "Geschützte Radstreifen auf Hauptkorridoren prüfen, beginnend mit "
            "Strecken ohne jegliche Radinfrastruktur im Umfeld von 20 Metern.\n\n"
            "## Erwartete Wirkung\n"
            "- Höhere Verkehrssicherheit für Radfahrende\n"
            "- Modal-Shift zum Umweltverbund\n"
            "- Beitrag zu kommunalen Klimazielen"
        ),
        description_en_md=(
            "## Finding\n"
            f"In workspace {workspace.name}, {main_count} main-street segments with "
            f"40+ km/h (or no recorded limit) were found. For {gap_count} of them, no bike "
            f"way runs within {NEARBY_M:.0f} m along most of their length "
            f"({len(bike_ways)} mapped bike ways checked). A missing entry can also be a "
            "gap in the mapping.\n\n"
            "## Proposal\n"
            "Assess protected bike lanes on main corridors, starting with segments "
            "lacking any bike infrastructure within 20 meters.\n\n"
            "## Expected impact\n"
            "- Improved safety for cyclists\n"
            "- Modal shift toward sustainable transport\n"
            "- Contribution to municipal climate targets"
        ),
        effort_level="medium",
        evidence={
            "main_street_count": main_count,
            "bike_way_count": len(bike_ways),
            "uncovered_main_street_count": gap_count,
            "uncovered_share": round(gap_score, 3),
            "assumed_nearby_m": NEARBY_M,
            "assumed_covered_share": COVERED_SHARE,
        },
        scores={
            "climate": score(
                0.6 + 0.3 * gap_score,
                "medium",
                "Höherer Radverkehrsanteil reduziert MIV-Emissionen.",
                "Higher cycling share reduces car-based emissions.",
                [{"name": "OSM Overpass", "url": "https://overpass-api.de/"}],
            ),
            "safety": score(
                0.7 + 0.2 * gap_score,
                "medium",
                "Getrennte Radinfrastruktur senkt Konfliktpotenzial.",
                "Separated cycling infrastructure reduces conflict potential.",
            ),
            "quality_of_life": score(0.6, "medium"),
            "social": score(0.55, "medium"),
            "feasibility": score(0.55, "medium"),
            "cost": score(0.45, "medium"),
            "visibility": score(0.7, "medium"),
            "political": score(0.55, "low"),
            "goal_alignment": score(0.65, "medium"),
        },
    )
    return [candidate]


def _parse_speed(value):
    if value is None:
        return None
    try:
        return int(str(value).split()[0])
    except (ValueError, IndexError):
        return None
