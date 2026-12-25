"""GTFS static connector.

Reads a GTFS zip archive (routes, stops, trips, stop_times, calendar, shapes)
and normalizes it to one of three OpenMobility OS layer kinds:

- ``transit_stops``   — stops enriched with accessibility, average headway,
  night service flag, and the transit modes serving each stop
- ``transit_routes``  — LineString geometry per route (from ``shapes.txt`` when
  available; falls back to the stop sequence otherwise)
- ``transit_coverage`` — circular buffer polygons (default 400 m) around each
  stop; useful for population-coverage analysis on the map

Standard GTFS reference: https://gtfs.org/schedule/reference/

The connector is workspace-agnostic and has no external runtime dependencies
beyond ``requests``.

National feeds hold tens of millions of stop times, so nothing here may load a
whole feed into memory: the archive is kept on disk, stops are cut to the
workspace first, and the two large tables (``stop_times.txt``, ``shapes.txt``)
are read row by row, keeping only what the output needs.
"""

from __future__ import annotations

import csv
import io
import math
import tempfile
import zipfile
from array import array
from collections import defaultdict
from collections.abc import Collection, Iterable, Iterator
from datetime import date, datetime, timedelta
from typing import Any

import requests

from ._http import request_kwargs
from .base import BaseConnector, ConnectorTestResult, FetchResult

GTFS_LAYERS = ("transit_stops", "transit_routes", "transit_coverage")

DEFAULT_COVERAGE_BUFFER_M = 400
# How far a weekly pattern is unrolled when looking for the busiest weekday.
MAX_CALENDAR_DAYS = 400
DEFAULT_SERVICE_WINDOW_MIN = 16 * 60  # 06:00–22:00

# GTFS route_type integer → OMOS mode string
ROUTE_TYPE_TO_MODE = {
    0: "tram",
    1: "subway",
    2: "rail",
    3: "bus",
    4: "ferry",
    5: "cable_tram",
    6: "aerial_lift",
    7: "funicular",
    11: "trolleybus",
    12: "monorail",
}

DOWNLOAD_CHUNK_BYTES = 1024 * 1024

ROUTE_COLUMNS = (
    "route_id", "agency_id", "route_short_name", "route_long_name", "route_type", "route_color",
)
STOP_COLUMNS = (
    "stop_id", "stop_code", "stop_name", "stop_lat", "stop_lon", "zone_id",
    "location_type", "wheelchair_boarding",
)

# wheelchair_boarding integer → normalized accessibility string
ACCESSIBILITY_MAP = {"1": "yes", "2": "no", "0": "unknown", "": "unknown"}


class GTFSConnector(BaseConnector):
    id = "gtfs"
    display_name_de = "GTFS static (Nahverkehrsfahrplan)"
    display_name_en = "GTFS static (public transit schedule)"
    description_de = (
        "Liest ein statisches GTFS-Zip (Haltestellen, Linien, Fahrten, "
        "Stop-Times, Kalender, Shapes). Produziert je nach ``layer`` einen "
        "der drei Layer ``transit_stops`` (angereichert um Barrierefreiheit, "
        "Takt, Nachtverkehr), ``transit_routes`` (Liniengeometrie) oder "
        "``transit_coverage`` (300–500 m Einzugsbereiche je Haltestelle)."
    )
    description_en = (
        "Reads a static GTFS zip (stops, routes, trips, stop_times, calendar, "
        "shapes). Depending on ``layer`` it emits one of three layers: "
        "``transit_stops`` (enriched with accessibility, headway, night "
        "service), ``transit_routes`` (route geometry), or "
        "``transit_coverage`` (300–500 m buffer polygons per stop)."
    )

    config_schema = {
        "url": {
            "type": "string",
            "required": True,
            "label": "GTFS zip URL",
        },
        "layer": {
            "type": "string",
            "required": True,
            "enum": list(GTFS_LAYERS),
            "label": (
                "Output layer (transit_stops | transit_routes | transit_coverage)"
            ),
        },
        "agency_filter": {
            "type": "string",
            "label": "Agency ID filter (optional)",
        },
        "route_type_filter": {
            "type": "array",
            "label": (
                "Restrict to route_type codes (optional, e.g. [0,1,3] for "
                "tram/subway/bus)"
            ),
        },
        "coverage_buffer_m": {
            "type": "integer",
            "default": DEFAULT_COVERAGE_BUFFER_M,
            "label": "Coverage buffer in metres (only for layer=transit_coverage)",
        },
        "service_window_hours": {
            "type": "number",
            "default": 16,
            "label": (
                "Daytime service window in hours used for headway calculation "
                "(default 16, i.e. 06:00–22:00)"
            ),
        },
    }

    # ------------------------------------------------------------------ API

    def validate_config(self, config: dict) -> list[str]:
        errors: list[str] = []
        if not config.get("url"):
            errors.append("GTFS zip URL is required.")
        layer = config.get("layer")
        if not layer:
            errors.append("`layer` is required.")
        elif layer not in GTFS_LAYERS:
            errors.append(
                f"`layer` must be one of {GTFS_LAYERS}, got {layer!r}."
            )
        buffer_m = config.get("coverage_buffer_m")
        if buffer_m is not None:
            try:
                if int(buffer_m) <= 0:
                    errors.append("coverage_buffer_m must be positive.")
            except (TypeError, ValueError):
                errors.append("coverage_buffer_m must be an integer.")
        return errors

    def test_connection(self, config: dict, workspace: Any = None) -> ConnectorTestResult:
        errors = self.validate_config(config)
        if errors:
            return ConnectorTestResult(False, "; ".join(errors))
        try:
            archive = self._fetch_archive(config)
        except Exception as exc:  # noqa: BLE001
            return ConnectorTestResult(False, f"Fetch failed: {exc}")
        try:
            missing = [t for t in ("stops.txt", "routes.txt") if not _member(archive, t)]
            if missing:
                return ConnectorTestResult(
                    False, f"GTFS archive is missing required files: {missing}"
                )
            counts = {
                name: sum(1 for _ in _rows(archive, f"{name}.txt", ()))
                for name in ("stops", "routes", "trips")
            }
            preview_features = self._build(archive, config, workspace)[:3]
        except Exception as exc:  # noqa: BLE001
            return ConnectorTestResult(False, f"Archive parse failed: {exc}")

        return ConnectorTestResult(
            True,
            (
                f"GTFS OK. {counts['stops']} stops, {counts['routes']} routes, "
                f"{counts['trips']} trips."
            ),
            preview_features,
        )

    def fetch(self, config: dict, workspace: Any = None) -> FetchResult:
        features = self._build(self._fetch_archive(config), config, workspace)
        return FetchResult(
            feature_collection={"type": "FeatureCollection", "features": features},
            record_count=len(features),
        )

    # --------------------------------------------------------------- helpers

    def _fetch_archive(self, config: dict) -> zipfile.ZipFile:
        # On disk rather than in memory: national feeds are hundreds of megabytes.
        # The file is anonymous and disappears together with the archive object.
        target = tempfile.TemporaryFile()  # noqa: SIM115
        with requests.get(
            config["url"], timeout=180, stream=True, **request_kwargs(config)
        ) as response:
            response.raise_for_status()
            for chunk in response.iter_content(DOWNLOAD_CHUNK_BYTES):
                target.write(chunk)
        return zipfile.ZipFile(target)

    def _build(
        self, archive: zipfile.ZipFile, config: dict, workspace: Any = None
    ) -> list[dict]:
        layer = config.get("layer")
        agency = (config.get("agency_filter") or "").strip() or None
        route_types = _coerce_int_list(config.get("route_type_filter"))

        routes = [
            r for r in _dict_rows(archive, "routes.txt", ROUTE_COLUMNS)
            if (agency is None or r["agency_id"] == agency)
            and (not route_types or _as_int(r["route_type"]) in route_types)
        ]

        if layer == "transit_stops":
            stops = _stops_near_workspace(archive, workspace)
            features = _build_stops_features(archive, stops, routes, config)
        elif layer == "transit_routes":
            features = _build_routes_features(archive, routes)
        elif layer == "transit_coverage":
            buffer_m = int(
                config.get("coverage_buffer_m") or DEFAULT_COVERAGE_BUFFER_M
            )
            stops = _stops_near_workspace(archive, workspace, margin_m=buffer_m)
            features = _build_coverage_features(
                stops, _active_stop_ids(archive, stops, routes), buffer_m
            )
        else:
            raise ValueError(f"Unknown GTFS layer: {layer!r}")
        return _clip_to_workspace(features, workspace)


# ---------------------------------------------------------------- parsing


def _member(archive: zipfile.ZipFile, name: str) -> str | None:
    """The archive's own spelling of a GTFS file name, or ``None`` if absent."""
    return next((n for n in archive.namelist() if n.lower() == name), None)


def _rows(
    archive: zipfile.ZipFile,
    name: str,
    columns: tuple[str, ...],
    only: tuple[str, Collection[str]] | None = None,
) -> Iterator[tuple[str, ...]]:
    """Yield the given columns of one table, row by row.

    ``only=(column, values)`` skips every row whose column is not in ``values``.
    A missing file yields nothing and a missing column yields empty strings.
    """
    member = _member(archive, name)
    if member is None:
        return
    with archive.open(member) as handle:
        reader = csv.reader(io.TextIOWrapper(handle, encoding="utf-8-sig", newline=""))
        header = {h.strip(): i for i, h in enumerate(next(reader, []))}
        # An index past the end of every row stands for "column not there".
        indexes = [header.get(c, len(header)) for c in columns]
        filter_index = header.get(only[0], len(header)) if only else None
        wanted = only[1] if only else ()
        for row in reader:
            if not row:
                continue
            size = len(row)
            if filter_index is not None and (
                filter_index >= size or row[filter_index].strip() not in wanted
            ):
                continue
            yield tuple(
                row[i].strip() if i < size and i < len(header) else "" for i in indexes
            )


def _dict_rows(
    archive: zipfile.ZipFile, name: str, columns: tuple[str, ...]
) -> Iterator[dict[str, str]]:
    """Like :func:`_rows`, as dicts. For the small tables only."""
    for values in _rows(archive, name, columns):
        yield dict(zip(columns, values, strict=True))


def _stops_near_workspace(
    archive: zipfile.ZipFile, workspace: Any, margin_m: float = 0
) -> list[dict]:
    """Stops inside the workspace bounds, or within ``margin_m`` of them."""
    stops = _dict_rows(archive, "stops.txt", STOP_COLUMNS)
    bounds = getattr(workspace, "bounds", None)
    if bounds is None:
        return list(stops)
    west, south, east, north = bounds.extent
    kept = []
    for stop in stops:
        lon, lat = _safe_float(stop["stop_lon"]), _safe_float(stop["stop_lat"])
        if lon is None or lat is None:
            continue
        lon_per_m, lat_per_m = _degrees_per_metre(lat)
        dx, dy = margin_m * lon_per_m, margin_m * lat_per_m
        if west - dx <= lon <= east + dx and south - dy <= lat <= north + dy:
            kept.append(stop)
    return kept


def _parse_date(value: str | None) -> date | None:
    try:
        return datetime.strptime((value or "").strip(), "%Y%m%d").date()
    except ValueError:
        return None


_WEEKDAYS = (
    "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"
)


def _busiest_weekday_services(
    trips_per_service: dict[str, int],
    calendar: Iterable[dict],
    calendar_dates: Iterable[dict],
) -> set[str] | None:
    """Services running on the Monday-to-Friday date with the most trips.

    Reads both ways GTFS states validity: weekly patterns (``calendar.txt``) and
    single dates (``calendar_dates.txt``). ``None`` when the feed states neither.
    """
    services_on: dict[date, set[str]] = defaultdict(set)
    for row in calendar:
        start, end = _parse_date(row.get("start_date")), _parse_date(row.get("end_date"))
        if start is None or end is None:
            continue
        for offset in range(min((end - start).days, MAX_CALENDAR_DAYS) + 1):
            day = start + timedelta(days=offset)
            if row.get(_WEEKDAYS[day.weekday()]) == "1":
                services_on[day].add(row.get("service_id"))
    for row in calendar_dates:
        day = _parse_date(row.get("date"))
        if day is None:
            continue
        if row.get("exception_type") == "1":
            services_on[day].add(row.get("service_id"))
        elif row.get("exception_type") == "2":
            services_on[day].discard(row.get("service_id"))
    weekdays = {day: s for day, s in services_on.items() if day.weekday() < 5 and s}
    if not weekdays:
        return None
    busiest = max(
        sorted(weekdays),
        key=lambda day: sum(trips_per_service.get(s, 0) for s in weekdays[day]),
    )
    return weekdays[busiest]


def _clip_to_workspace(features: Iterable[dict], workspace: Any) -> list[dict]:
    """Drop features outside the workspace bounds; feeds are often nationwide."""
    bounds = getattr(workspace, "bounds", None)
    if bounds is None:
        return list(features)
    west, south, east, north = bounds.extent
    kept = []
    for feature in features:
        points = list(_walk_points((feature.get("geometry") or {}).get("coordinates")))
        if not points:
            continue
        lons = [p[0] for p in points]
        lats = [p[1] for p in points]
        if min(lons) <= east and max(lons) >= west and min(lats) <= north and max(lats) >= south:
            kept.append(feature)
    return kept


def _walk_points(coordinates):
    if not coordinates:
        return
    if isinstance(coordinates[0], (int, float)):
        yield coordinates
        return
    for part in coordinates:
        yield from _walk_points(part)


# ---------------------------------------------------------------- stops


def _build_stops_features(
    archive: zipfile.ZipFile, stops: list[dict], routes: list[dict], config: dict
) -> list[dict]:
    route_mode = {
        r["route_id"]: ROUTE_TYPE_TO_MODE.get(_as_int(r["route_type"]), "other")
        for r in routes
    }
    # A national feed has over a million trips but only a few thousand
    # combinations of route and service, so every trip shares one of those tuples.
    trips: dict[str, tuple[str, str]] = {}
    combinations: dict[tuple[str, str], tuple[str, str]] = {}
    trips_per_service: dict[str, int] = defaultdict(int)
    for trip_id, *rest in _rows(
        archive, "trips.txt", ("trip_id", "route_id", "service_id"),
        only=("route_id", route_mode),
    ):
        pair = tuple(rest)
        trips[trip_id] = combinations.setdefault(pair, pair)
        trips_per_service[pair[1]] += 1

    # Only trips that run on one and the same weekday count towards the headway.
    # A feed lists weekday, Saturday, Sunday and holiday trips side by side;
    # adding them all up would make every stop look several times better served.
    day_services = _busiest_weekday_services(
        trips_per_service,
        _dict_rows(
            archive, "calendar.txt", ("service_id", "start_date", "end_date", *_WEEKDAYS)
        ),
        _dict_rows(
            archive, "calendar_dates.txt", ("service_id", "date", "exception_type")
        ),
    )

    service_hours = float(config.get("service_window_hours") or 16)
    service_window_min = max(service_hours, 0.1) * 60

    stop_trip_count: dict[str, int] = defaultdict(int)
    stop_modes: dict[str, set[str]] = defaultdict(set)
    stop_night: dict[str, bool] = defaultdict(bool)

    stop_ids = {s["stop_id"] for s in stops if s["stop_id"]}
    for trip_id, stop_id, arrival, departure in _rows(
        archive,
        "stop_times.txt",
        ("trip_id", "stop_id", "arrival_time", "departure_time"),
        only=("stop_id", stop_ids),
    ):
        trip = trips.get(trip_id)
        if trip is None:
            continue
        route_id, service_id = trip
        if day_services is None or service_id in day_services:
            stop_trip_count[stop_id] += 1
        stop_modes[stop_id].add(route_mode[route_id])
        if _is_night_time(arrival or departure):
            stop_night[stop_id] = True

    features: list[dict] = []
    for row in stops:
        lat = _safe_float(row.get("stop_lat"))
        lon = _safe_float(row.get("stop_lon"))
        if lat is None or lon is None:
            continue
        # GTFS location_type 1 = station (parent), 2 = entrance, 3 = generic,
        # 4 = boarding area. Only emit actual stops (0 or empty).
        location_type = (row.get("location_type") or "").strip()
        if location_type not in ("", "0"):
            continue

        stop_id = row.get("stop_id")
        daily_trips = stop_trip_count.get(stop_id, 0)
        avg_headway_min = (
            round(service_window_min / daily_trips, 1)
            if daily_trips > 0
            else None
        )
        accessibility = ACCESSIBILITY_MAP.get(
            (row.get("wheelchair_boarding") or "").strip(), "unknown"
        )
        modes = sorted(stop_modes.get(stop_id, set()))

        features.append(
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [lon, lat]},
                "properties": {
                    "stop_id": stop_id,
                    "name": row.get("stop_name") or "",
                    "code": row.get("stop_code") or "",
                    "wheelchair_boarding": accessibility,
                    "modes": modes,
                    "daily_trips": daily_trips,
                    "avg_headway_min": avg_headway_min,
                    "night_service": stop_night.get(stop_id, False),
                    "zone_id": row.get("zone_id") or "",
                },
            }
        )
    return features


def _is_night_time(hhmmss: str | None) -> bool:
    if not hhmmss:
        return False
    try:
        hours = int(hhmmss.split(":")[0])
    except (ValueError, AttributeError):
        return False
    # GTFS allows hours >= 24 to represent service that continues past midnight.
    # Fold those into the 0–23 range.
    hours = hours % 24
    return hours >= 22 or hours < 5


# ---------------------------------------------------------------- routes


def _build_routes_features(
    archive: zipfile.ZipFile, routes: list[dict]
) -> Iterator[dict]:
    # Pick a representative trip per route: the first one, preferring trips that
    # reference a shape so the geometry is richer.
    route_ids = {r["route_id"] for r in routes}
    trip_count: dict[str, int] = defaultdict(int)
    representative: dict[str, tuple[str, str]] = {}
    for route_id, trip_id, shape_id in _rows(
        archive, "trips.txt", ("route_id", "trip_id", "shape_id"), only=("route_id", route_ids)
    ):
        trip_count[route_id] += 1
        current = representative.get(route_id)
        if current is None or (shape_id and not current[1]):
            representative[route_id] = (trip_id, shape_id)

    shape_lines = _read_shapes(archive, {shape for _, shape in representative.values() if shape})
    # Trips whose shape is missing are drawn from stop to stop instead.
    stop_lines = _read_stop_lines(
        archive, {trip for trip, shape in representative.values() if shape not in shape_lines}
    )

    for route in routes:
        route_id = route["route_id"]
        if route_id not in representative:
            continue
        trip_id, shape_id = representative[route_id]
        coords = shape_lines.get(shape_id) or stop_lines.get(trip_id, [])
        if len(coords) < 2:
            continue

        mode = ROUTE_TYPE_TO_MODE.get(_as_int(route.get("route_type")), "other")
        yield {
            "type": "Feature",
            "geometry": {
                "type": "LineString",
                "coordinates": [list(c) for c in coords],
            },
            "properties": {
                "route_id": route_id,
                "short_name": route.get("route_short_name") or "",
                "long_name": route.get("route_long_name") or "",
                "mode": mode,
                "route_type": _as_int(route.get("route_type")),
                "agency_id": route.get("agency_id") or "",
                "color": _hash_color(route.get("route_color") or ""),
                "trip_count": trip_count[route_id],
            },
        }


class _ShapeLines:
    """Shape geometries, stored as packed numbers until one is asked for."""

    def __init__(self):
        self._points: dict[str, array] = {}

    def add(self, shape_id: str, seq: float, lon: float, lat: float) -> None:
        self._points.setdefault(shape_id, array("d")).extend((seq, lon, lat))

    def __contains__(self, shape_id: str) -> bool:
        return shape_id in self._points

    def get(self, shape_id: str) -> list[tuple[float, float]]:
        values = self._points.get(shape_id, ())
        points = zip(values[::3], values[1::3], values[2::3], strict=True)
        return [(lon, lat) for _, lon, lat in sorted(points, key=lambda p: p[0])]


def _read_shapes(archive: zipfile.ZipFile, shape_ids: set[str]) -> _ShapeLines:
    lines = _ShapeLines()
    if not shape_ids:
        return lines
    for shape_id, raw_lon, raw_lat, seq in _rows(
        archive,
        "shapes.txt",
        ("shape_id", "shape_pt_lon", "shape_pt_lat", "shape_pt_sequence"),
        only=("shape_id", shape_ids),
    ):
        lon, lat = _safe_float(raw_lon), _safe_float(raw_lat)
        if lon is not None and lat is not None:
            lines.add(shape_id, _safe_float(seq) or 0, lon, lat)
    return lines


def _read_stop_lines(
    archive: zipfile.ZipFile, trip_ids: set[str]
) -> dict[str, list[tuple[float, float]]]:
    """Lines from stop to stop for the given trips."""
    if not trip_ids:
        return {}
    coordinates = {}
    for stop_id, raw_lon, raw_lat in _rows(
        archive, "stops.txt", ("stop_id", "stop_lon", "stop_lat")
    ):
        lon, lat = _safe_float(raw_lon), _safe_float(raw_lat)
        if stop_id and lon is not None and lat is not None:
            coordinates[stop_id] = (lon, lat)
    sequences: dict[str, list[tuple[int, str]]] = defaultdict(list)
    for trip_id, raw_seq, stop_id in _rows(
        archive,
        "stop_times.txt",
        ("trip_id", "stop_sequence", "stop_id"),
        only=("trip_id", trip_ids),
    ):
        seq = _as_int(raw_seq)
        if seq is not None:
            sequences[trip_id].append((seq, stop_id))
    return {
        trip_id: [coordinates[stop] for _, stop in sorted(sequence) if stop in coordinates]
        for trip_id, sequence in sequences.items()
    }


def _hash_color(hex_code: str) -> str:
    hex_code = (hex_code or "").strip().lstrip("#")
    if len(hex_code) == 6 and all(c in "0123456789abcdefABCDEF" for c in hex_code):
        return f"#{hex_code.lower()}"
    return ""


# --------------------------------------------------------------- coverage


def _active_stop_ids(
    archive: zipfile.ZipFile, stops: list[dict], routes: list[dict]
) -> set[str] | None:
    """Which of ``stops`` are served. ``None`` when the feed has no usable trips."""
    route_ids = {r["route_id"] for r in routes}
    trip_ids = {
        trip_id
        for (trip_id,) in _rows(
            archive, "trips.txt", ("trip_id",), only=("route_id", route_ids)
        )
    }
    stop_ids = {s["stop_id"] for s in stops}
    active = {
        stop_id
        for stop_id, trip_id in _rows(
            archive, "stop_times.txt", ("stop_id", "trip_id"), only=("stop_id", stop_ids)
        )
        if trip_id in trip_ids
    }
    if active:
        return active
    served_elsewhere = any(
        True for _ in _rows(archive, "stop_times.txt", (), only=("trip_id", trip_ids))
    )
    return active if served_elsewhere else None


def _build_coverage_features(
    stops: list[dict],
    active_stop_ids: set[str] | None,
    buffer_m: int,
) -> list[dict]:
    features: list[dict] = []
    for row in stops:
        stop_id = row.get("stop_id")
        if active_stop_ids is not None and stop_id not in active_stop_ids:
            continue
        lat = _safe_float(row.get("stop_lat"))
        lon = _safe_float(row.get("stop_lon"))
        if lat is None or lon is None:
            continue
        ring = _circle_ring(lon, lat, buffer_m, steps=36)
        features.append(
            {
                "type": "Feature",
                "geometry": {"type": "Polygon", "coordinates": [ring]},
                "properties": {
                    "stop_id": stop_id,
                    "name": row.get("stop_name") or "",
                    "buffer_m": buffer_m,
                },
            }
        )
    return features


def _degrees_per_metre(lat: float) -> tuple[float, float]:
    """Longitude and latitude degrees per metre at the given latitude."""
    return 1 / max(111_320 * math.cos(math.radians(lat)), 1e-6), 1 / 110_574


def _circle_ring(
    lon: float, lat: float, radius_m: float, steps: int = 36
) -> list[list[float]]:
    """Approximate circle as a polygon ring in WGS84.

    Uses the flat-earth ``metres per degree`` approximation — accurate to well
    under a percent for radii up to a few kilometres at typical mid-latitudes,
    which is appropriate for transit stop coverage visualization.
    """
    lon_per_m, lat_per_m = _degrees_per_metre(lat)
    ring: list[list[float]] = []
    for i in range(steps):
        angle = (2 * math.pi * i) / steps
        dx = math.cos(angle) * radius_m * lon_per_m
        dy = math.sin(angle) * radius_m * lat_per_m
        ring.append([lon + dx, lat + dy])
    ring.append(ring[0])
    return ring


# ----------------------------------------------------------------- utils


def _as_int(value: Any) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def _safe_float(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(str(value).strip())
    except (TypeError, ValueError):
        return None


def _coerce_int_list(value: Any) -> list[int]:
    if not value:
        return []
    if isinstance(value, str):
        parts: Iterable[str] = (p for p in value.split(",") if p.strip())
    else:
        parts = (str(p) for p in value)
    out: list[int] = []
    for p in parts:
        n = _as_int(p)
        if n is not None:
            out.append(n)
    return out
