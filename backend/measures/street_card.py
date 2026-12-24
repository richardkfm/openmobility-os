"""Everything stored about one section of a street, on one card.

A card describes exactly the section that was tapped — one OpenStreetMap way —
not the whole street of that name. It reuses the calculations behind the map
layers rather than repeating them, so the card and the map cannot disagree, and
every row carries an :class:`~datasets.evidence.Evidence` saying what stands
behind it. A row nobody has data for says so; it is never left out.
"""

from __future__ import annotations

import json
from math import cos, radians

from django.contrib.gis.geos import Polygon
from django.urls import reverse
from django.utils.translation import get_language, ngettext
from django.utils.translation import gettext as _

from datasets import evidence
from datasets.evidence import Evidence
from workspaces.street_contacts import contact_for_street

from . import accident_density, cross_section, parking_estimate, street_space, walkability
from .geo import SegmentGrid, iter_linestrings, line_length_m, make_projector, share_within
from .inputs import find_by_osm_id, nearby_inputs

# The same order the walking and parking layers use to pick a street network.
STREET_KINDS = ("streets_with_speed", "streets", "car_lanes")
CONTEXT_KINDS = (
    "car_lanes",
    "street_parking",
    "footways",
    "pedestrian_crossings",
    "obstacles",
    "dedicated_bike_network",
    "accidents",
)
# How far around the street its neighbours are loaded. Crossings and crashes go
# to the *nearest* street, so the streets competing for them have to be there.
CONTEXT_M = 400.0
BIKE_NEAR_M = 15.0
MEASURE_NEAR_M = 20.0
MIN_SHARE_ALONGSIDE = 0.6


def build_street_card(workspace, osm_id: int) -> dict | None:
    """The card for one section, or ``None`` when the workspace has no such street."""
    street_layer = find_by_osm_id(workspace, STREET_KINDS, osm_id)
    if street_layer is None:
        return None
    street = street_layer.features[0]
    geometry = street.get("geometry") or {}
    props = street.get("properties") or {}
    points = list(_positions(geometry.get("coordinates")))
    if not points:
        return None

    bbox = _padded_bbox(points, CONTEXT_M)
    layers = nearby_inputs(workspace, (street_layer.layer_kind, *CONTEXT_KINDS), bbox)
    streets = layers[street_layer.layer_kind].features
    index = next(
        (i for i, f in enumerate(streets) if _same_id(f, osm_id)),
        None,
    )
    if index is None:  # pragma: no cover — the street lies inside its own box
        streets, index = [street, *streets], 0

    ctx = _Context(
        workspace=workspace,
        osm_id=osm_id,
        center=points[len(points) // 2],
        geometry=geometry,
        props=props,
        street_layer=street_layer,
        layers=layers,
        streets=streets,
        index=index,
        length_m=props.get("length_m") or line_length_m(geometry),
    )
    section = _cross_section(ctx)
    return {
        "osm_id": osm_id,
        "osm_type": props.get("osm_type") or "",
        "name": str(props.get("name") or props.get("ref") or ""),
        "ref": props.get("ref") or "",
        "highway": props.get("highway") or "",
        "road_type": road_type_label(props.get("highway")),
        "length_m": round(ctx.length_m) if ctx.length_m else None,
        "geometry": geometry,
        "cross_section": section,
        "rows": [
            _speed_row(ctx),
            _crash_row(ctx),
            _walking_row(ctx),
            _parking_row(ctx),
            _cycling_row(ctx),
        ],
        "measures": _measures(ctx),
        "contact": _contact(ctx),
        "links": _osm_links(props, osm_id),
    }


def nearest_section(workspace, lon: float, lat: float, radius_m: float) -> int | None:
    """The id of the street section closest to a point, within ``radius_m``."""
    bbox = _padded_bbox([(lon, lat)], CONTEXT_M)
    layers = nearby_inputs(workspace, STREET_KINDS, bbox)
    layer = next((layers[k] for k in STREET_KINDS if k in layers and layers[k].total), None)
    if layer is None:
        return None
    transform = make_projector((lon, lat))
    ids, grid = [], SegmentGrid(radius_m)
    for feature in layer.features:
        osm_id = str((feature.get("properties") or {}).get("osm_id") or "")
        if osm_id.isdigit():
            for pts in _projected(feature.get("geometry") or {}, transform):
                grid.add_line(len(ids), pts)
            ids.append(int(osm_id))
    ref, dist = grid.nearest(*transform(lon, lat))
    return ids[ref] if ref is not None and dist <= radius_m else None


def as_json(card: dict) -> dict:
    """The card as the API returns it: the same figures, evidence spelled out."""
    section = dict(card["cross_section"])
    section.pop("drawing")
    section["evidence"] = section["evidence"].as_dict()
    contact = card["contact"]
    if contact:
        contact = {**contact, "evidence": contact["evidence"].as_dict()}
    return {
        **card,
        "cross_section": section,
        "rows": [{**row, "evidence": row["evidence"].as_dict()} for row in card["rows"]],
        "contact": contact,
    }


class _Context:
    """What every row needs: the street, its neighbours and the layers around it."""

    def __init__(self, **values):
        self.__dict__.update(values)

    def features(self, kind):
        layer = self.layers.get(kind)
        return layer.features if layer else None

    def own(self, kind):
        """This section's own record in another layer of the same network."""
        for feature in self.features(kind) or []:
            if _same_id(feature, self.osm_id):
                return feature.get("properties") or {}
        return None

    def evidence(self, *kinds, street=True, **kwargs) -> Evidence:
        inputs = [self.street_layer] if street else []
        inputs += [self.layers[k] for k in kinds if k in self.layers]
        return evidence.from_inputs(inputs, workspace_slug=self.workspace.slug, **kwargs)


# ─── Rows ────────────────────────────────────────────────────────────────────


def _row(key, label, value, evidence_, detail="", **data) -> dict:
    return {
        "key": key,
        "label": label,
        "value": value,
        "detail": detail,
        "evidence": evidence_,
        "data": data,
    }


def _speed_row(ctx) -> dict:
    label = _("Speed limit")
    props = ctx.props
    source = props.get("maxspeed_source")
    kmh = _number(props.get("maxspeed_kmh"))
    if source == "unlimited":
        return _row("speed", label, _("No speed limit"), ctx.evidence(), unlimited=True)
    if kmh is not None:
        return _row(
            "speed",
            label,
            _("%(kmh)s km/h") % {"kmh": round(kmh)},
            ctx.evidence(),
            maxspeed_kmh=kmh,
        )
    if source == "implicit":
        zone = str(props.get("maxspeed_zone") or "")
        table = walkability.params_for(ctx.workspace).get("implicit_maxspeed_kmh") or {}
        assumed = _number(table.get(zone.lower()))
        if assumed is not None:
            return _row(
                "speed",
                label,
                _("%(kmh)s km/h") % {"kmh": round(assumed)},
                ctx.evidence(
                    modelled=True,
                    assumptions=[
                        _("Only the zone “%(zone)s” is recorded; the limit is the general rule for it.")
                        % {"zone": zone}
                    ],
                ),
                maxspeed_kmh=assumed,
            )
        return _row(
            "speed",
            label,
            _("Not recorded"),
            Evidence(level=evidence.UNKNOWN),
            _("Only the zone “%(zone)s” is recorded.") % {"zone": zone},
        )
    return _row("speed", label, _("Not recorded"), Evidence(level=evidence.UNKNOWN))


def _crash_row(ctx) -> dict:
    label = _("Crashes")
    layer = ctx.layers.get("accidents")
    if layer is None or not layer.features:
        return _row(
            "crashes",
            label,
            _("No crash data stored"),
            Evidence(level=evidence.UNKNOWN),
            _("This does not mean that nothing happened here."),
        )
    per_street, _meta, _snapped, _missed = accident_density.aggregate_by_street(
        layer.features, ctx.streets, center_lonlat=ctx.center
    )
    found = per_street.get(ctx.index) or {}
    count = found.get("accident_count", 0)
    years = sorted(
        {
            int(year)
            for f in layer.features
            if (year := _number((f.get("properties") or {}).get("year"))) is not None
        }
    )
    period = "" if not years else str(years[0]) if len(years) == 1 else f"{years[0]}–{years[-1]}"

    if count:
        value = ngettext("%(n)s crash", "%(n)s crashes", count) % {"n": count}
    elif layer.is_demo:
        value, period = _("No real crash data yet"), ""
    else:
        value = _("None recorded")
    if period:
        value = f"{value}, {period}"

    details = []
    severities = [
        ("fatal", _("fatal")),
        ("serious", _("serious")),
        ("minor", _("minor")),
        ("injury", _("with injuries, seriousness not published")),
    ]
    parts = [f"{found[key]} {word}" for key, word in severities if found.get(key)]
    if parts:
        details.append(", ".join(parts))
    modes = found.get("by_mode") or {}
    if modes.get("pedestrian"):
        details.append(
            _("%(n)s with someone on foot") % {"n": modes["pedestrian"]}
        )
    if modes.get("cyclist"):
        details.append(
            _("%(n)s with someone cycling") % {"n": modes["cyclist"]}
        )
    return _row(
        "crashes",
        label,
        value,
        ctx.evidence(
            "accidents",
            street=False,
            method=_(
                "Each crash counts for the nearest street within %(m)s m. "
                "A crash at a junction therefore counts for one of its streets only."
            )
            % {"m": round(accident_density.DEFAULT_SNAP_M)},
        ),
        " · ".join(details),
        count=count,
        years=[years[0], years[-1]] if years else None,
        **{k: found.get(k, 0) for k in ("fatal", "serious", "minor", "injury")},
        by_mode=modes,
    )


def _walking_row(ctx) -> dict:
    label = _("On foot")
    params = walkability.params_for(ctx.workspace)
    scored = walkability.build_walkability(
        center_lonlat=ctx.center,
        street_features=ctx.streets,
        footway_features=ctx.features("footways"),
        crossing_features=ctx.features("pedestrian_crossings"),
        obstacle_features=ctx.features("obstacles"),
        parking_features=ctx.features("street_parking"),
        params=params,
        street_params=street_space.params_for(ctx.workspace),
    )
    result = scored["features"][ctx.index]["properties"]
    walk_class, factors = result["walk_class"], result["factors"]
    weights = _factor_weights(params)
    weak = sorted(
        (name for name, f in factors.items() if f["value"] is not None and f["value"] < 0.7),
        key=lambda name: weights.get(name, 0) * (1 - factors[name]["value"]),
        reverse=True,
    )[:2]
    data = {
        "walk_class": walk_class,
        "score": result["score"],
        "coverage": result["coverage"],
        "pulled_down_by": weak,
        "unknowns": result["unknowns"],
    }
    reasons = "; ".join(_factor_text(name, factors[name]) for name in weak)
    if walk_class == walkability.UNKNOWN_CLASS:
        details = []
        if weak:
            details.append(_("Weak points known so far: %(reasons)s") % {"reasons": reasons})
        if ctx.features("footways") is None:
            details.append(_("no pavement data stored for this city yet"))
        return _row(
            "walking",
            label,
            _("Not enough data"),
            Evidence(level=evidence.UNKNOWN),
            " · ".join(details),
            **data,
        )
    limits = []
    if result["unknowns"]:
        names = ", ".join(factor_label(name) for name in result["unknowns"])
        limits.append(_("Not enough data on: %(list)s") % {"list": names})
    return _row(
        "walking",
        label,
        walk_class_label(walk_class),
        ctx.evidence(
            "footways",
            "pedestrian_crossings",
            "obstacles",
            "street_parking",
            modelled=True,
            method=_(
                "Up to ten properties of the street are scored and weighted. "
                "The formula is on the methodology page."
            ),
            limits=limits,
        ),
        _("Pulled down by: %(reasons)s") % {"reasons": reasons} if weak else "",
        **data,
    )


def _parking_row(ctx) -> dict:
    label = _("Parking at the kerb")
    params = parking_estimate.params_for(ctx.workspace)
    street_params = street_space.params_for(ctx.workspace)
    record = ctx.own("street_parking")
    raw = record or ctx.props
    separate = any(
        str(v).lower() == "separate" for k, v in raw.items() if k.startswith("parking:")
    )
    if separate:
        return _row(
            "parking",
            label,
            _("Mapped separately"),
            Evidence(level=evidence.UNKNOWN),
            _("Parking exists beside this section but is not counted here."),
            separate=True,
        )
    if record is None:
        guess = parking_estimate.estimate_modelled_kerb(
            {**ctx.props, "length_m": ctx.length_m}, params=params, street_params=street_params
        )
        if not guess.count:
            return _row("parking", label, _("Not recorded"), Evidence(level=evidence.UNKNOWN))
        return _row(
            "parking",
            label,
            _("Not recorded, about %(n)s spaces assumed") % {"n": guess.count},
            ctx.evidence(
                modelled=True,
                method=_("Length of the section divided by the length of a parking space."),
                assumptions=[
                    _("Cars are assumed to park here because they usually do on this type of street.")
                ],
            ),
            spaces=guess.count,
            basis=guess.basis,
        )
    known = parking_estimate.estimate_kerb(record, params=params, street_params=street_params)
    if known.count == 0 and known.method == "tagged_absence":
        return _row(
            "parking",
            label,
            _("No parking"),
            ctx.evidence("street_parking", street=False),
            spaces=0,
            basis=known.basis,
        )
    if known.count is None:
        return _row(
            "parking",
            label,
            _("Allowed, number unknown"),
            ctx.evidence("street_parking", street=False),
            basis=known.basis,
        )
    details = [
        {
            "both": _("both sides"),
            "left": _("one side"),
            "right": _("one side"),
        }.get(record.get("side"), _("one side (side not recorded)")),
        {
            "diagonal": _("at an angle to the kerb"),
            "perpendicular": _("nose-in to the kerb"),
        }.get(record.get("orientation"), _("parallel to the kerb")),
    ]
    if record.get("parking_type") in ("on_kerb", "half_on_kerb"):
        details.append(_("cars stand on the pavement"))
    return _row(
        "parking",
        label,
        _("About %(n)s spaces") % {"n": known.count},
        ctx.evidence(
            "street_parking",
            street=False,
            modelled=True,
            method=_("Length of the section divided by the length of a parking space."),
            assumptions=[
                _("Side and layout are recorded; the number of spaces is calculated from them.")
            ],
        ),
        " · ".join(details),
        spaces=known.count,
        basis=known.basis,
        side=record.get("side"),
        orientation=record.get("orientation"),
    )


def _cycling_row(ctx) -> dict:
    label = _("Cycling")
    if ctx.props.get("bicycle_road") == "yes" or ctx.props.get("cyclestreet") == "yes":
        return _row("cycling", label, _("Cycle street"), ctx.evidence(), kind="cycle_street")
    sides = {
        side: cross_section.cycle_on(ctx.props, side)
        for side in (cross_section.LEFT, cross_section.RIGHT)
    }
    words = {
        "track": _("Separated cycle track"),
        "lane": _("Painted cycle lane"),
        "separate": _("Separate cycle path beside the road"),
        "shared": _("Shares a lane with cars or buses"),
        "none": _("No cycle lane"),
        "unknown": _("Not recorded"),
    }
    kinds = set(sides.values())
    if kinds == {"unknown"}:
        # Cycle paths are often mapped as ways of their own. Seeing one run
        # alongside is a good hint, but nearness is not a record.
        if _runs_alongside(ctx, "dedicated_bike_network", BIKE_NEAR_M):
            return _row(
                "cycling",
                label,
                words["separate"],
                ctx.evidence(
                    "dedicated_bike_network",
                    modelled=True,
                    assumptions=[
                        _("Found by nearness: a cycle path runs within %(m)s m of this section.")
                        % {"m": round(BIKE_NEAR_M)}
                    ],
                ),
                kind="separate",
                sides=sides,
            )
        return _row(
            "cycling",
            label,
            words["unknown"],
            Evidence(level=evidence.UNKNOWN),
            _("A separate cycle path may still run alongside."),
            kind="unknown",
            sides=sides,
        )
    if len(kinds) == 1:
        kind = kinds.pop()
        value, detail = words[kind], "" if kind == "none" else _("both sides")
        if kind != "none" and _is_oneway(ctx.props):
            detail = ""
    else:
        order = ("track", "separate", "lane", "shared", "none", "unknown")
        kind = min(kinds, key=order.index)
        other = next(k for k in kinds if k != kind)
        value = words[kind]
        detail = _("On one side. Other side: %(other)s") % {"other": words[other]}
    return _row("cycling", label, value, ctx.evidence(), detail, kind=kind, sides=sides)


# ─── Cross-section, measures, office, links ──────────────────────────────────


def _cross_section(ctx) -> dict:
    parking = ctx.own("street_parking")
    lanes = ctx.own("car_lanes")
    demo = any(
        ctx.layers[k].is_demo
        for k, used in (("street_parking", parking), ("car_lanes", lanes))
        if used and k in ctx.layers
    )
    is_example = demo or ctx.street_layer.is_demo
    section = cross_section.build(
        ctx.props,
        parking=parking,
        lanes=lanes,
        params=street_space.params_for(ctx.workspace),
        is_demo=is_example,
    )
    compass = cross_section.compass_sides(ctx.geometry)
    names = {
        "n": _("north side"),
        "ne": _("north-east side"),
        "e": _("east side"),
        "se": _("south-east side"),
        "s": _("south side"),
        "sw": _("south-west side"),
        "w": _("west side"),
        "nw": _("north-west side"),
    }
    left, right = (names[p] for p in compass) if compass else (_("left side"), _("right side"))
    for strip in section["strips"]:
        strip["label"] = _strip_label(strip)
        strip["side_label"] = {"left": left, "right": right}.get(strip["side"], "")
        strip["level_label"] = evidence.level_label(strip["basis"])

    levels = [s["basis"] for s in section["strips"]]
    kerb_level = evidence.UNKNOWN
    if section["carriageway_width_basis"] == "tagged":
        # A recorded kerb-to-kerb width counts even where its split is unknown.
        kerb_level = evidence.EXAMPLE if is_example else evidence.MEASURED
    section["kerb_level"] = kerb_level
    level = evidence.combine(kerb_level, *levels)
    assumed = []
    if section["carriageway_width_basis"] == "estimated":
        assumed.append(_("Width of the roadway: number of lanes times an assumed lane width."))
    if any(s["kind"] == "parking" for s in section["strips"]):
        assumed.append(_("Width of parking spaces: a planning standard, not measured here."))
    info = ctx.evidence(
        *(k for k, used in (("street_parking", parking), ("car_lanes", lanes)) if used),
        method=_("Drawn to scale from the widths stored in the map data."),
        assumptions=assumed,
        limits=[_("Hatched strips marked “?”: nobody has recorded the width. Drawn at a placeholder size.")]
        if section["has_unknown_width"]
        else [],
    )
    info.level = level
    if section["has_unknown_width"] and level != evidence.UNKNOWN:
        info.note = _("some widths unknown")
    section.update(
        left_label=left,
        right_label=right,
        evidence=info,
        drawing=cross_section.layout(section),
    )
    return section


def _strip_label(strip: dict) -> str:
    kind, form = strip["kind"], strip.get("form")
    if kind == "carriageway":
        return _("Roadway")
    if kind == "parking":
        return _("Parked cars on the pavement") if form == "on_kerb" else _("Parked cars")
    if kind == "cycle":
        return {
            "track": _("Separated cycle track"),
            "lane": _("Painted cycle lane"),
        }.get(form, _("Separate cycle path beside the road"))
    return {
        "unknown": _("Pavement not recorded"),
        "separate": _("Pavement, mapped separately"),
    }.get(form, _("Pavement"))


def _measures(ctx) -> list[dict]:
    """Measures drawn along this section. A merely crossing one does not count."""
    points = list(_positions(ctx.geometry.get("coordinates")))
    west, south, east, north = _padded_bbox(points, MEASURE_NEAR_M)
    candidates = (
        ctx.workspace.measures.filter(
            geometry__bboverlaps=_box_geometry(west, south, east, north)
        ).order_by("slug")
    )
    transform = make_projector(ctx.center)
    street = _projected(ctx.geometry, transform)
    lang = (get_language() or "de").split("-")[0]
    out = []
    for measure in candidates:
        geom = json.loads(measure.geometry.geojson)
        if geom["type"] in ("Point", "MultiPoint"):
            grid = _grid(street, MEASURE_NEAR_M)
            hits = [
                grid.nearest(*transform(p[0], p[1]))[1] <= MEASURE_NEAR_M
                for p in _positions(geom["coordinates"])
            ]
            on_street = any(hits)
        elif geom["type"] in ("LineString", "MultiLineString"):
            grid = _grid(_projected(geom, transform), MEASURE_NEAR_M)
            on_street = share_within(street, grid, MEASURE_NEAR_M) >= MIN_SHARE_ALONGSIDE
        else:
            on_street = measure.geometry.intersects(_box_geometry(west, south, east, north))
        if on_street:
            out.append(
                {
                    "slug": measure.slug,
                    "title": measure.title_localized(lang),
                    "status": measure.status,
                    "status_label": measure.get_status_display(),
                    "url": reverse("measure_detail", args=[ctx.workspace.slug, measure.slug]),
                }
            )
    return out


def _contact(ctx) -> dict | None:
    entry = contact_for_street(
        ctx.workspace, highway=ctx.props.get("highway"), ref=ctx.props.get("ref")
    )
    if entry is None:
        return None
    lang = (get_language() or "de").split("-")[0]
    note = entry.get(f"note_{lang}") or entry.get("note_en") or entry.get("note_de") or ""
    return {
        "office": entry["office"],
        "url": entry.get("url") or "",
        "report_url": entry.get("report_url") or "",
        "note": note,
        "checked_on": entry.get("checked_on") or "",
        "evidence": Evidence(
            level=evidence.MODELLED,
            method=_(
                "Looked up by type of road and road number in the list the city keeps here. "
                "For a single section, another office can be responsible."
            ),
        ),
    }


def _osm_links(props: dict, osm_id: int) -> dict | None:
    """Where to look at and correct the record, if it comes from OpenStreetMap."""
    kind = props.get("osm_type")
    if kind not in ("way", "relation"):
        return None
    return {
        "view": f"https://www.openstreetmap.org/{kind}/{osm_id}",
        "edit": f"https://www.openstreetmap.org/edit?{kind}={osm_id}",
    }


# ─── Words ───────────────────────────────────────────────────────────────────


def road_type_label(highway) -> str:
    kind = str(highway or "").lower().removesuffix("_link")
    return {
        "motorway": _("Motorway"),
        "trunk": _("Expressway"),
        "primary": _("Main road"),
        "secondary": _("Main road"),
        "tertiary": _("Connecting road"),
        "unclassified": _("Minor road"),
        "residential": _("Residential street"),
        "living_street": _("Traffic-calmed street"),
        "pedestrian": _("Pedestrian street"),
        "service": _("Access road"),
        "track": _("Track"),
        "cycleway": _("Cycle path"),
        "footway": _("Footpath"),
        "path": _("Path"),
    }.get(kind, _("Road"))


def walk_class_label(walk_class: str) -> str:
    return {
        "comfortable": _("Comfortable on foot"),
        "usable": _("Usable on foot"),
        "tight": _("Tight on foot"),
        "hostile": _("Hostile on foot"),
    }.get(walk_class, _("Not enough data"))


def factor_label(name: str) -> str:
    return {
        "footway_separation": _("pavement"),
        "traffic_speed": _("traffic speed"),
        "lane_count": _("traffic lanes"),
        "crossings": _("crossings"),
        "obstacles": _("obstacles"),
        "footway_width": _("footway width"),
        "kerb_parking": _("kerbside parking"),
        "step_free": _("step-free access"),
        "surface": _("surface"),
        "lit": _("lighting"),
    }.get(name, name)


def _factor_text(name: str, factor: dict) -> str:
    """The factor and, where it can be said in a few words, what was found."""
    given = factor["inputs"]
    found = ""
    if name == "traffic_speed" and given.get("maxspeed_kmh"):
        found = _("%(kmh)s km/h") % {"kmh": round(given["maxspeed_kmh"])}
    elif name == "lane_count" and given.get("lanes"):
        found = str(given["lanes"])
    elif name == "crossings" and factor["method"] == "no_crossing_found":
        found = _("none on %(m)s m") % {"m": round(given["length_m"])}
    elif name == "crossings" and given.get("count"):
        found = _("%(n)s on %(m)s m") % {"n": given["count"], "m": round(given["length_m"])}
    elif name == "footway_separation" and factor["method"] == "surveyed_no_footway":
        found = _("none")
    elif name == "footway_width" and given.get("width_m"):
        found = f"{given['width_m']:g} m"
    elif name == "obstacles" and given.get("count"):
        found = str(given["count"])
    elif name == "lit":
        found = _("none")
    label = factor_label(name)
    return f"{label} ({found})" if found else label


# ─── Small helpers ───────────────────────────────────────────────────────────


def _factor_weights(params: dict) -> dict:
    headline = params.get("headline_weights") or {}
    out = {}
    for part, share in (("safety", 0.6), ("comfort", 0.4)):
        for name, weight in (params.get(f"weights_{part}") or {}).items():
            out[name] = float(weight) * float(headline.get(part, share))
    return out


def _runs_alongside(ctx, kind, radius_m) -> bool:
    features = [f for f in ctx.features(kind) or [] if not _same_id(f, ctx.osm_id)]
    if not features:
        return False
    transform = make_projector(ctx.center)
    lines = [line for f in features for line in _projected(f.get("geometry") or {}, transform)]
    street = _projected(ctx.geometry, transform)
    return share_within(street, _grid(lines, radius_m), radius_m) >= MIN_SHARE_ALONGSIDE


def _grid(lines_xy, radius_m) -> SegmentGrid:
    grid = SegmentGrid(radius_m)
    for i, pts in enumerate(lines_xy):
        grid.add_line(i, pts)
    return grid


def _projected(geometry, transform) -> list:
    return [
        [transform(c[0], c[1]) for c in line if len(c) >= 2] for line in iter_linestrings(geometry)
    ]


def _positions(coords):
    """Every ``[lon, lat]`` in a coordinate array of any depth."""
    if not isinstance(coords, (list, tuple)) or not coords:
        return
    if isinstance(coords[0], (int, float)):
        if len(coords) >= 2:
            yield coords[0], coords[1]
        return
    for part in coords:
        yield from _positions(part)


def _padded_bbox(points, metres):
    lons, lats = [p[0] for p in points], [p[1] for p in points]
    dlat = metres / 111_132.0
    dlon = metres / (111_320.0 * max(cos(radians(sum(lats) / len(lats))), 0.01))
    return min(lons) - dlon, min(lats) - dlat, max(lons) + dlon, max(lats) + dlat


def _box_geometry(west, south, east, north):
    box = Polygon.from_bbox((west, south, east, north))
    box.srid = 4326
    return box


def _same_id(feature, osm_id) -> bool:
    return str((feature.get("properties") or {}).get("osm_id")) == str(osm_id)


def _is_oneway(props) -> bool:
    return props.get("oneway") in (True, "yes", "1", "true")


def _number(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None
