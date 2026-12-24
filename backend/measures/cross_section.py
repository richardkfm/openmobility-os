"""The cross-section of one street, side by side and to scale.

Pure: tags in, a list of strips out. A strip whose width nobody recorded keeps
``width_m = None`` and is drawn hatched at a placeholder size. Two widths are
assumptions from the workspace's own catalogue (a motor-traffic lane, a parking
bay) and are marked ``modelled``; no other width is ever filled in.
"""

from __future__ import annotations

from math import atan2, cos, degrees, hypot, radians

from datasets.evidence import EXAMPLE, MEASURED, MODELLED, UNKNOWN

from . import street_space

LEFT, RIGHT = "left", "right"
PLACEHOLDER_M = {"footway": 2.0, "cycle": 1.5, "carriageway": 5.5}
VIEW_WIDTH = 340
MAX_SCALE = 16.0  # px per metre, so a narrow lane does not fill the drawing
MIN_DRIVING_M = 2.5

# Values of parking:<side> that put the cars on the carriageway itself. Bays
# beside it (street_side) and cars on the pavement take their room elsewhere.
_PARKING_ON_CARRIAGEWAY = {"lane", "yes", "marked", "parallel", "diagonal", "perpendicular"}
_PARKING_NONE = {"no", "none", "no_parking", "no_stopping", "separate"}
_ORIENTATIONS = {"parallel", "diagonal", "perpendicular"}


def side_tag(props: dict, key: str, side: str) -> str:
    """``key:left``, else ``key:both``, else ``key``. OpenStreetMap's own order."""
    for name in (f"{key}:{side}", f"{key}:both", key):
        value = props.get(name)
        if value:
            return str(value).lower()
    return ""


def _side_width(props: dict, key: str, side: str) -> float | None:
    for name in (f"{key}:{side}:width", f"{key}:both:width", f"{key}:width"):
        width = street_space._to_float(props.get(name))
        if width and width > 0:
            return width
    return None


def footway_on(props: dict, side: str) -> str:
    """``present`` | ``none`` | ``separate`` | ``unknown`` for one side."""
    value = side_tag(props, "sidewalk", side)
    if value in ("both", "yes"):
        return "present"
    if value in (LEFT, RIGHT):
        return "present" if value == side else "none"
    if value in ("no", "none"):
        return "none"
    if value == "separate":
        return "separate"
    return "unknown"


def cycle_on(props: dict, side: str) -> str:
    """``track`` | ``lane`` | ``separate`` | ``shared`` | ``none`` | ``unknown``."""
    value = side_tag(props, "cycleway", side).removeprefix("opposite_")
    if value in ("track", "lane", "separate"):
        return value
    if value in ("shared_lane", "share_busway"):
        return "shared"
    if value in ("no", "none", "opposite"):
        return "none"
    return "unknown"


def parking_on(parking: dict | None, side: str) -> dict | None:
    """Kerbside parking on one side as ``{type, orientation}``, or ``None``."""
    if not parking or not parking.get("parking_present"):
        return None
    if parking.get("side") not in (side, "both"):
        return None
    value = side_tag(parking, "parking", side) or side_tag(parking, "parking:lane", side)
    if value in _PARKING_NONE:
        return None
    orientation = str(
        parking.get(f"parking:{side}:orientation")
        or parking.get("parking:both:orientation")
        or parking.get("orientation")
        or "parallel"
    ).lower()
    return {
        "type": value or str(parking.get("parking_type") or "lane"),
        "orientation": orientation if orientation in _ORIENTATIONS else "parallel",
    }


def _strip(kind, side, width, basis, **extra) -> dict:
    return {"kind": kind, "side": side, "width_m": width, "basis": basis, **extra}


def build(street: dict, *, parking=None, lanes=None, params=None, is_demo=False) -> dict:
    """All strips from left to right, as seen along the direction of the street.

    ``street`` is the street's own record, ``lanes`` the record of the same
    street in the motor-traffic layer, ``parking`` its kerbside-parking record.
    """
    p = params or street_space.DEFAULT_PARAMS
    measured = EXAMPLE if is_demo else MEASURED
    estimated = EXAMPLE if is_demo else MODELLED

    width, how = street_space.available_width({**street, **(lanes or {})}, params=p)
    sides: dict[str, list] = {LEFT: [], RIGHT: []}  # from the kerb outwards
    inside: dict[str, list] = {LEFT: [], RIGHT: []}  # within the carriageway
    for side in (LEFT, RIGHT):
        cycle = cycle_on(street, side)
        cycle_width = _side_width(street, "cycleway", side)
        cycle_strip = _strip(
            "cycle", side, cycle_width, measured if cycle_width else UNKNOWN, form=cycle
        )
        bay = parking_on(parking, side)
        if bay:
            bay_strip = _strip(
                "parking",
                side,
                street_space.parking_width(bay["orientation"], params=p),
                estimated,
                form=bay["type"],
                orientation=bay["orientation"],
            )
            home = inside if bay["type"] in _PARKING_ON_CARRIAGEWAY else sides
            home[side].append(bay_strip)
        if cycle == "lane":
            # Between the moving traffic and the parked cars, where it is painted.
            inside[side].insert(0, cycle_strip)
        elif cycle in ("track", "separate"):
            sides[side].append(cycle_strip)
        footway = footway_on(street, side)
        if footway != "none":
            foot_width = _side_width(street, "sidewalk", side)
            sides[side].append(
                _strip(
                    "footway", side, foot_width, measured if foot_width else UNKNOWN, form=footway
                )
            )

    taken = inside[LEFT] + inside[RIGHT]
    drive_width, drive_basis = width, {"tagged": measured, "estimated": estimated}.get(how, UNKNOWN)
    if how == "tagged" and taken:
        # The recorded width runs from kerb to kerb, so what is left for driving
        # is a remainder — and only known when everything inside it is.
        known = [s["width_m"] for s in taken]
        rest = width - sum(known) if all(known) else None
        if rest is not None and rest >= MIN_DRIVING_M:
            drive_width, drive_basis = round(rest, 1), estimated
        else:
            drive_width, drive_basis = None, UNKNOWN
    driving = _strip("carriageway", None, drive_width, drive_basis, form=how)

    strips = (
        sides[LEFT][::-1] + inside[LEFT][::-1] + [driving] + inside[RIGHT] + sides[RIGHT]
    )
    return {
        "strips": strips,
        "carriageway_width_m": width,
        "carriageway_width_basis": how,
        "lanes": street_space._to_float((lanes or {}).get("lanes") or street.get("lanes")),
        "oneway": (lanes or {}).get("oneway", street.get("oneway")) in (True, "yes", "1", "true"),
        "has_unknown_width": any(s["width_m"] is None for s in strips),
        "nothing_known": width is None and all(s["width_m"] is None for s in strips),
    }


def layout(section: dict) -> dict:
    """Pixel positions for the drawing, one common scale for every strip."""
    tagged_total = (
        section["carriageway_width_m"] if section["carriageway_width_basis"] == "tagged" else None
    )
    strips = section["strips"]
    inside = [s for s in strips if _is_inside(s)]
    drawn = []
    for strip in strips:
        metres = strip["width_m"] or PLACEHOLDER_M.get(strip["kind"], 2.0)
        if strip["kind"] == "carriageway" and strip["width_m"] is None and tagged_total:
            others = sum(
                s["width_m"] or PLACEHOLDER_M["cycle"] for s in inside if s is not strip
            )
            metres = max(tagged_total - others, MIN_DRIVING_M)
        drawn.append(metres)
    scale = min(VIEW_WIDTH / sum(drawn), MAX_SCALE)
    x = (VIEW_WIDTH - scale * sum(drawn)) / 2
    placed = []
    for strip, metres in zip(strips, drawn):
        w = metres * scale
        placed.append(
            {**strip, "x": round(x, 1), "w": round(w, 1), "mid": round(x + w / 2, 1)}
        )
        x += w
    bracket = None
    if tagged_total and len(inside) > 1:  # alone, the roadway shows the same number
        # Measured by position, not by summing: with a placeholder inside, the
        # strips may add up to slightly more than the recorded width.
        kerbs = [s for s in placed if _is_inside(s)]
        bracket = {
            "x1": kerbs[0]["x"],
            "x2": round(kerbs[-1]["x"] + kerbs[-1]["w"], 1),
            "mid": round((kerbs[0]["x"] + kerbs[-1]["x"] + kerbs[-1]["w"]) / 2, 1),
            "width_m": tagged_total,
        }
    return {"strips": placed, "bracket": bracket, "scale": round(scale, 2)}


def _is_inside(strip: dict) -> bool:
    return (
        strip["kind"] == "carriageway"
        or (strip["kind"] == "cycle" and strip["form"] == "lane")
        or (strip["kind"] == "parking" and strip["form"] in _PARKING_ON_CARRIAGEWAY)
    )


def compass_sides(geometry: dict) -> tuple[str, str] | None:
    """Compass points of the left and right side, or ``None`` for a winding street.

    "Left" means little to someone standing there, while "north side" can be
    checked. A street that turns has no single side of that kind.
    """
    if (geometry or {}).get("type") != "LineString":
        return None
    coords = geometry.get("coordinates") or []
    if len(coords) < 2:
        return None
    k = cos(radians(coords[0][1]))
    steps = [((b[0] - a[0]) * k, b[1] - a[1]) for a, b in zip(coords, coords[1:])]
    dx, dy = sum(s[0] for s in steps), sum(s[1] for s in steps)
    length = sum(hypot(*s) for s in steps)
    if not length or hypot(dx, dy) < 0.8 * length:
        return None
    bearing = degrees(atan2(dx, dy))
    points = ("n", "ne", "e", "se", "s", "sw", "w", "nw")

    def point(angle):
        return points[round((angle % 360) / 45) % 8]

    return point(bearing - 90), point(bearing + 90)
