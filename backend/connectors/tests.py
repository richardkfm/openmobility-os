"""Unit tests for connectors.

Includes the GTFS static connector (in-memory zip fixture), the BikeMaps.org
crowdsourced cycling-incident connector (mocked HTTP), and bbox-clipping
behaviour for the Unfallatlas connector.
"""

import io
import json
import tracemalloc
import zipfile
from dataclasses import dataclass
from unittest import TestCase, mock

from connectors.bikemaps_connector import BikeMapsConnector, _record_to_feature
from connectors.gtfs_connector import GTFSConnector, _circle_ring, _is_night_time
from connectors.unfallat_connector import UnfallatlasConnector, _parse_bbox, _row_to_feature


STOPS_TXT = """stop_id,stop_name,stop_lat,stop_lon,wheelchair_boarding,location_type
A,Central Station,50.0000,10.0000,1,0
B,City Hall,50.0100,10.0100,2,0
C,Parent Station,50.0200,10.0200,0,1
D,West Depot,50.0050,9.9900,,0
"""

ROUTES_TXT = """route_id,agency_id,route_short_name,route_long_name,route_type,route_color
R1,AG1,1,Central–City Hall,3,ff0000
R2,AG1,2,East Tram,0,
"""

TRIPS_TXT = """route_id,service_id,trip_id,shape_id
R1,WEEKDAY,T1,S1
R1,WEEKDAY,T2,S1
R2,WEEKDAY,T3,
"""

# T1/T2 travel A→B twice (morning + late-night); T3 travels D→A.
STOP_TIMES_TXT = """trip_id,arrival_time,departure_time,stop_id,stop_sequence
T1,06:10:00,06:10:00,A,1
T1,06:20:00,06:20:00,B,2
T2,23:10:00,23:10:00,A,1
T2,23:20:00,23:20:00,B,2
T3,08:00:00,08:00:00,D,1
T3,08:15:00,08:15:00,A,2
"""

SHAPES_TXT = """shape_id,shape_pt_lat,shape_pt_lon,shape_pt_sequence
S1,50.0000,10.0000,1
S1,50.0050,10.0050,2
S1,50.0100,10.0100,3
"""

CALENDAR_TXT = """service_id,monday,tuesday,wednesday,thursday,friday,saturday,sunday,start_date,end_date
WEEKDAY,1,1,1,1,1,0,0,20260101,20261231
"""


def _build_archive(
    stops: str = STOPS_TXT,
    routes: str = ROUTES_TXT,
    trips: str = TRIPS_TXT,
    stop_times: str = STOP_TIMES_TXT,
    shapes: str = SHAPES_TXT,
    calendar: str = CALENDAR_TXT,
) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("stops.txt", stops)
        zf.writestr("routes.txt", routes)
        zf.writestr("trips.txt", trips)
        zf.writestr("stop_times.txt", stop_times)
        if shapes:
            zf.writestr("shapes.txt", shapes)
        if calendar:
            zf.writestr("calendar.txt", calendar)
    return buf.getvalue()


class _StreamMixin:
    """The parts of a streamed ``requests`` response the GTFS connector uses."""

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return None

    def iter_content(self, chunk_size):
        for start in range(0, len(self.content), chunk_size):
            yield self.content[start : start + chunk_size]


@dataclass
class _FakeResponse(_StreamMixin):
    content: bytes

    def raise_for_status(self):
        return None


class GTFSStopsTests(TestCase):
    def setUp(self):
        self.patcher = mock.patch(
            "connectors.gtfs_connector.requests.get",
            return_value=_FakeResponse(_build_archive()),
        )
        self.patcher.start()
        self.addCleanup(self.patcher.stop)

    def test_stops_layer_enriches_properties(self):
        result = GTFSConnector().fetch(
            {"url": "http://example/gtfs.zip", "layer": "transit_stops"}
        )
        stops = {f["properties"]["stop_id"]: f for f in result.feature_collection["features"]}

        # Parent station (location_type=1) is filtered out.
        self.assertIn("A", stops)
        self.assertIn("B", stops)
        self.assertIn("D", stops)
        self.assertNotIn("C", stops)

        a = stops["A"]["properties"]
        self.assertEqual(a["wheelchair_boarding"], "yes")
        self.assertEqual(a["daily_trips"], 3)  # T1, T2, T3 all stop at A
        self.assertIn("bus", a["modes"])  # R1 (route_type=3)
        self.assertTrue(a["night_service"])  # T2 at 23:10
        self.assertIsNotNone(a["avg_headway_min"])

        b = stops["B"]["properties"]
        self.assertEqual(b["wheelchair_boarding"], "no")
        self.assertEqual(b["daily_trips"], 2)
        self.assertTrue(b["night_service"])

        d = stops["D"]["properties"]
        self.assertEqual(d["wheelchair_boarding"], "unknown")
        self.assertFalse(d["night_service"])

    def test_routes_layer_uses_shape_when_available(self):
        result = GTFSConnector().fetch(
            {"url": "http://example/gtfs.zip", "layer": "transit_routes"}
        )
        routes = {f["properties"]["route_id"]: f for f in result.feature_collection["features"]}

        # R1 has a shape (S1) with 3 points.
        self.assertIn("R1", routes)
        self.assertEqual(len(routes["R1"]["geometry"]["coordinates"]), 3)
        self.assertEqual(routes["R1"]["properties"]["mode"], "bus")
        self.assertEqual(routes["R1"]["properties"]["color"], "#ff0000")

        # R2 has no shape — falls back to stop sequence (D, A).
        self.assertIn("R2", routes)
        self.assertEqual(len(routes["R2"]["geometry"]["coordinates"]), 2)
        self.assertEqual(routes["R2"]["properties"]["mode"], "tram")

    def test_coverage_layer_emits_buffers_around_active_stops(self):
        result = GTFSConnector().fetch(
            {
                "url": "http://example/gtfs.zip",
                "layer": "transit_coverage",
                "coverage_buffer_m": 500,
            }
        )
        features = result.feature_collection["features"]
        # Parent station C is filtered (location_type=1 has no stop_times rows).
        stop_ids = {f["properties"]["stop_id"] for f in features}
        self.assertEqual(stop_ids, {"A", "B", "D"})
        first = features[0]
        self.assertEqual(first["geometry"]["type"], "Polygon")
        self.assertEqual(first["properties"]["buffer_m"], 500)
        # Polygon rings close on themselves.
        ring = first["geometry"]["coordinates"][0]
        self.assertEqual(ring[0], ring[-1])

    def test_route_type_filter_restricts_output(self):
        result = GTFSConnector().fetch(
            {
                "url": "http://example/gtfs.zip",
                "layer": "transit_routes",
                "route_type_filter": [3],  # only bus
            }
        )
        route_ids = {f["properties"]["route_id"] for f in result.feature_collection["features"]}
        self.assertEqual(route_ids, {"R1"})

    def test_validate_config_flags_missing_fields(self):
        errors = GTFSConnector().validate_config({"url": ""})
        self.assertTrue(any("URL" in e for e in errors))
        self.assertTrue(any("layer" in e.lower() for e in errors))

    def test_validate_config_rejects_unknown_layer(self):
        errors = GTFSConnector().validate_config(
            {"url": "http://x", "layer": "bogus"}
        )
        self.assertTrue(any("bogus" in e for e in errors))


class GTFSWorkspaceTests(TestCase):
    """National feeds are cut to the workspace while reading, not afterwards."""

    def fetch(self, layer, extent=None, **archive):
        workspace = _Workspace(_Bounds(extent)) if extent else None
        with mock.patch(
            "connectors.gtfs_connector.requests.get",
            return_value=_FakeResponse(_build_archive(**archive)),
        ):
            result = GTFSConnector().fetch(
                {"url": "http://example/gtfs.zip", "layer": layer, "coverage_buffer_m": 400},
                workspace=workspace,
            )
        return {
            f["properties"].get("stop_id") or f["properties"]["route_id"]: f
            for f in result.feature_collection["features"]
        }

    def test_local_stop_has_the_same_values_as_in_the_whole_feed(self):
        everywhere = self.fetch("transit_stops")
        local = self.fetch("transit_stops", (9.999, 49.999, 10.001, 50.001))
        self.assertEqual(local, {"A": everywhere["A"]})

    def test_coverage_keeps_a_stop_just_outside_the_bounds(self):
        # B lies about 220 m north of the bounds, so its 400 m circle reaches in.
        extent = (10.005, 50.004, 10.015, 50.008)
        self.assertEqual(set(self.fetch("transit_coverage", extent)), {"B"})
        self.assertEqual(self.fetch("transit_stops", extent), {})

    def test_coverage_shows_unserved_stops_only_if_the_feed_has_no_trips(self):
        header = STOP_TIMES_TXT.splitlines()[0] + "\n"
        self.assertEqual(
            set(self.fetch("transit_coverage", stop_times=header)), {"A", "B", "C", "D"}
        )
        only_station = (10.019, 50.019, 10.021, 50.021)
        self.assertEqual(self.fetch("transit_coverage", only_station), {})

    def test_route_with_a_missing_shape_is_drawn_from_stop_to_stop(self):
        routes = self.fetch("transit_routes", shapes="")
        self.assertEqual(
            routes["R1"]["geometry"]["coordinates"], [[10.0, 50.0], [10.01, 50.01]]
        )

    def test_connection_test_reports_counts(self):
        with mock.patch(
            "connectors.gtfs_connector.requests.get",
            return_value=_FakeResponse(_build_archive()),
        ):
            result = GTFSConnector().test_connection(
                {"url": "http://example/gtfs.zip", "layer": "transit_stops"}
            )
        self.assertTrue(result.success)
        self.assertIn("4 stops, 2 routes, 3 trips", result.message)

    def test_memory_does_not_grow_with_the_stop_times(self):
        rows = "".join(f"T1,08:00:00,08:00:00,FAR{i % 50},{i}\n" for i in range(100_000))
        with zipfile.ZipFile(
            io.BytesIO(_build_archive(stop_times=STOP_TIMES_TXT + rows))
        ) as archive:
            workspace = _Workspace(_Bounds((9.9, 49.9, 10.1, 50.1)))
            tracemalloc.start()
            try:
                GTFSConnector()._build(archive, {"layer": "transit_stops"}, workspace)
                peak = tracemalloc.get_traced_memory()[1]
            finally:
                tracemalloc.stop()
        # Holding the table as rows takes more than 50 MB.
        self.assertLess(peak, 2_000_000)


class GTFSHelpersTests(TestCase):
    def test_night_time_detection_handles_overnight_trips(self):
        self.assertTrue(_is_night_time("22:30:00"))
        self.assertTrue(_is_night_time("03:00:00"))
        self.assertTrue(_is_night_time("25:30:00"))  # 25:30 → 01:30
        self.assertFalse(_is_night_time("08:00:00"))
        self.assertFalse(_is_night_time("21:59:00"))
        self.assertFalse(_is_night_time(""))
        self.assertFalse(_is_night_time(None))

    def test_circle_ring_is_closed_and_has_expected_step_count(self):
        ring = _circle_ring(10.0, 50.0, radius_m=400, steps=24)
        self.assertEqual(len(ring), 25)  # 24 steps + closing point
        self.assertEqual(ring[0], ring[-1])
        # Radius in degrees should be roughly ~0.0036 lat and a bit more lon.
        max_lat = max(p[1] for p in ring)
        min_lat = min(p[1] for p in ring)
        self.assertAlmostEqual((max_lat - min_lat) / 2, 400 / 110_574, places=5)


# --------------------------------------------------------------------------- #
# BikeMaps.org connector
# --------------------------------------------------------------------------- #

# Sample GeoJSON-style payload — what the BikeMaps incidents.json endpoint
# typically returns (a FeatureCollection of incident points).
BIKEMAPS_GEOJSON = {
    "type": "FeatureCollection",
    "features": [
        {
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [12.40, 51.34]},
            "properties": {
                "incident_type": "Collision",
                "injury": "Injury, hospital visit requiring an overnight stay",
                "incident_with": "Vehicle, side",
                "incident_date": "2024-05-12",
            },
        },
        {
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [12.38, 51.33]},
            "properties": {
                "incident_type": "Near miss",
                "injury": "No injury",
                "incident_with": "Vehicle door",
                "incident_date": "2025-06-01",
            },
        },
        {
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [12.36, 51.35]},
            "properties": {
                "incident_type": "Hazard",
                "injury": "No injury",
                "incident_with": "",
                "incident_date": "2025-03-22",
            },
        },
        {
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [12.41, 51.34]},
            "properties": {
                "incident_type": "Collision",
                "injury": "Fatal",
                "incident_with": "Pedestrian",
                "incident_date": "2023-11-08",
            },
        },
    ],
}


# Sample paginated DRF-style payload (used to verify pagination handling).
BIKEMAPS_PAGINATED_PAGE_1 = {
    "count": 3,
    "next": "https://bikemaps.org/api/v1/incidents/?page=2",
    "results": [
        {
            "geometry": {"type": "Point", "coordinates": [12.40, 51.34]},
            "properties": {
                "incident_type": "collision",
                "injury": "Fatal",
                "incident_date": "2024-01-01",
            },
        },
        {
            "geometry": {"type": "Point", "coordinates": [12.41, 51.35]},
            "properties": {
                "incident_type": "nearmiss",
                "injury": "No injury",
                "incident_date": "2024-02-02",
            },
        },
    ],
}
BIKEMAPS_PAGINATED_PAGE_2 = {
    "count": 3,
    "next": None,
    "results": [
        {
            "geometry": {"type": "Point", "coordinates": [12.42, 51.36]},
            "properties": {
                "incident_type": "collision",
                "injury": "Injury, hospital visit not requiring an overnight stay",
                "incident_date": "2024-03-03",
            },
        },
    ],
}


@dataclass
class _Bounds:
    """Stand-in for a GeoDjango Polygon — only `extent` is consulted."""

    extent: tuple

    def __iter__(self):
        return iter(self.extent)


@dataclass
class _Workspace:
    bounds: object


class _MockJSONResponse:
    def __init__(self, payload):
        self._payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self._payload


class BikeMapsLiveShapeTests(TestCase):
    """The live endpoint returns a bare list of ``{"incident": Feature}``."""

    def test_wrapped_incidents_are_imported(self):
        def incident(p_type, i_type, injury):
            return {
                "incident": {
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [4.3066, 52.0768]},
                    "properties": {
                        "p_type": p_type,
                        "i_type": i_type,
                        "incident_with": "Vehicle, side",
                        "date": "2015-04-06T08:10:00",
                        "injury": injury,
                    },
                }
            }

        payload = [
            incident("collision", "Fall", "Injury, hospitalized"),
            incident("nearmiss", "Near collision with moving object or vehicle", "No injury"),
            incident("hazard", "Pothole", None),
        ]
        with mock.patch(
            "connectors.bikemaps_connector.requests.get",
            return_value=_MockJSONResponse(payload),
        ):
            result = BikeMapsConnector().fetch({"bbox": "4,52,5,53"})
        props = [f["properties"] for f in result.feature_collection["features"]]
        self.assertEqual([p["incident_type"] for p in props], ["collision", "near_miss"])
        self.assertEqual([p["severity"] for p in props], ["serious", "minor"])
        self.assertEqual(props[0]["year"], 2015)


class BikeMapsTests(TestCase):
    def setUp(self):
        self.workspace = _Workspace(bounds=_Bounds(extent=(12.30, 51.24, 12.55, 51.45)))

    def _patched_get(self, payload):
        return mock.patch(
            "connectors.bikemaps_connector.requests.get",
            return_value=_MockJSONResponse(payload),
        )

    def test_geojson_payload_normalizes_to_accident_schema(self):
        with self._patched_get(BIKEMAPS_GEOJSON):
            result = BikeMapsConnector().fetch({}, workspace=self.workspace)

        # Default config drops "Hazard" but keeps the two collisions and the near miss.
        features = result.feature_collection["features"]
        self.assertEqual(len(features), 3)
        types = sorted(f["properties"]["incident_type"] for f in features)
        self.assertEqual(types, ["collision", "collision", "near_miss"])

        # All features carry crowdsource provenance and VRU flag.
        for f in features:
            self.assertEqual(f["properties"]["data_origin"], "crowdsourced")
            self.assertEqual(f["properties"]["source_platform"], "bikemaps.org")
            self.assertTrue(f["properties"]["vulnerable_road_user"])
            self.assertIn("cyclist", f["properties"]["involved_modes"])

        # Severity mapping: hospital-overnight → serious, near miss → minor (forced),
        # fatal → fatal.
        sev = {f["properties"]["date"]: f["properties"]["severity"] for f in features}
        self.assertEqual(sev["2024-05-12"], "serious")
        self.assertEqual(sev["2025-06-01"], "minor")
        self.assertEqual(sev["2023-11-08"], "fatal")

    def test_include_hazards_opt_in(self):
        with self._patched_get(BIKEMAPS_GEOJSON):
            result = BikeMapsConnector().fetch(
                {"include_hazards": True}, workspace=self.workspace
            )
        types = {f["properties"]["incident_type"] for f in result.feature_collection["features"]}
        self.assertIn("hazard", types)

    def test_year_filter(self):
        with self._patched_get(BIKEMAPS_GEOJSON):
            result = BikeMapsConnector().fetch(
                {"start_year": 2024, "end_year": 2025}, workspace=self.workspace
            )
        years = {f["properties"]["year"] for f in result.feature_collection["features"]}
        # The 2023 fatal collision is filtered out.
        self.assertEqual(years, {2024, 2025})

    def test_disabling_near_misses(self):
        with self._patched_get(BIKEMAPS_GEOJSON):
            result = BikeMapsConnector().fetch(
                {"include_near_misses": False}, workspace=self.workspace
            )
        types = {f["properties"]["incident_type"] for f in result.feature_collection["features"]}
        self.assertEqual(types, {"collision"})

    def test_paginated_drf_envelope(self):
        responses = [
            _MockJSONResponse(BIKEMAPS_PAGINATED_PAGE_1),
            _MockJSONResponse(BIKEMAPS_PAGINATED_PAGE_2),
        ]
        with mock.patch(
            "connectors.bikemaps_connector.requests.get", side_effect=responses
        ) as m:
            result = BikeMapsConnector().fetch({}, workspace=self.workspace)
        self.assertEqual(result.record_count, 3)
        # Pagination chains: page 1 then page 2.
        self.assertEqual(m.call_count, 2)
        self.assertIn("page=2", m.call_args_list[1][0][0])

    def test_fetch_without_bbox_or_workspace_raises(self):
        with self.assertRaises(ValueError):
            BikeMapsConnector().fetch({}, workspace=None)

    def test_explicit_bbox_overrides_workspace(self):
        with self._patched_get(BIKEMAPS_GEOJSON) as m:
            BikeMapsConnector().fetch(
                {"bbox": "12.0,51.0,13.0,52.0"}, workspace=self.workspace
            )
        params = m.call_args.kwargs.get("params") or m.call_args[1].get("params")
        self.assertEqual(params["bbox"], "12.0,51.0,13.0,52.0")

    def test_validate_config_rejects_bad_bbox(self):
        errors = BikeMapsConnector().validate_config({"bbox": "1,2,3"})
        self.assertTrue(any("bbox" in e for e in errors))

    def test_record_to_feature_handles_flat_record(self):
        feature = _record_to_feature(
            {
                "p_x": 12.4,
                "p_y": 51.3,
                "p_type": "collision",
                "p_injury": "Fatal",
                "p_incident_with": "Truck",
                "p_date": "2024-08-15",
            },
            filters={"collision": True, "near_miss": True, "hazard": False, "theft": False,
                     "start_year": None, "end_year": None},
        )
        self.assertIsNotNone(feature)
        self.assertEqual(feature["properties"]["severity"], "fatal")
        self.assertIn("truck", feature["properties"]["involved_modes"])

    def test_test_connection_without_bounds_returns_helpful_error(self):
        result = BikeMapsConnector().test_connection({}, workspace=None)
        self.assertFalse(result.success)
        self.assertIn("bbox", result.message.lower())


# --------------------------------------------------------------------------- #
# Unfallatlas connector — bbox-clipping
# --------------------------------------------------------------------------- #

UNFALLATLAS_CSV = (
    # Header — Destatis uses German semicolon-delimited CSV with a fixed
    # set of UPPERCASE column names.
    "OBJECTID;UJAHR;UMONAT;USTUNDE;UWOCHENTAG;UKATEGORIE;UART;UTYP1;ULICHTVERH;"
    "IstRad;IstPKW;IstFuss;IstKrad;IstGkfz;IstSonstige;USTRZUSTAND;LINREFX;LINREFY;"
    "XGCSWGS84;YGCSWGS84\n"
    # Inside Leipzig bbox (12.295/51.236 .. 12.549/51.443).
    "1;2024;5;14;3;2;5;1;0;1;1;0;0;0;0;0;0;0;12,3731;51,3397\n"
    "2;2024;7;22;5;3;1;2;0;0;1;1;0;0;0;0;0;0;12,4000;51,3500\n"
    # Outside the bbox — Berlin coordinates, must be dropped when clipping.
    "3;2024;9;9;1;1;5;3;0;0;1;0;0;0;0;0;0;0;13,4050;52,5200\n"
)


class UnfallatlasBboxTests(TestCase):
    def setUp(self):
        self.workspace = _Workspace(
            bounds=_Bounds(extent=(12.295, 51.236, 12.549, 51.443))
        )
        self.patcher = mock.patch(
            "requests.get",
            return_value=_FakeResponse(UNFALLATLAS_CSV.encode("utf-8")),
        )
        self.patcher.start()
        self.addCleanup(self.patcher.stop)

    def test_no_bbox_keeps_all_rows(self):
        result = UnfallatlasConnector().fetch(
            {"url": "http://x/x.csv", "clip_to_workspace": False}, workspace=None
        )
        self.assertEqual(result.record_count, 3)

    def test_workspace_bounds_clip_when_no_explicit_bbox(self):
        result = UnfallatlasConnector().fetch(
            {"url": "http://x/x.csv"}, workspace=self.workspace
        )
        self.assertEqual(result.record_count, 2)
        coords = [f["geometry"]["coordinates"] for f in result.feature_collection["features"]]
        # Berlin row dropped — all kept points sit inside the Leipzig bbox.
        for lon, lat in coords:
            self.assertTrue(12.295 <= lon <= 12.549)
            self.assertTrue(51.236 <= lat <= 51.443)

    def test_explicit_bbox_overrides_workspace(self):
        # Tight box around the first feature only.
        result = UnfallatlasConnector().fetch(
            {"url": "http://x/x.csv", "bbox": "12.36,51.33,12.39,51.35"},
            workspace=self.workspace,
        )
        self.assertEqual(result.record_count, 1)

    def test_validate_rejects_malformed_bbox(self):
        errors = UnfallatlasConnector().validate_config(
            {"url": "http://x/x.csv", "bbox": "abc,def,ghi,jkl"}
        )
        self.assertTrue(any("bbox" in e.lower() for e in errors))

    def test_parse_bbox_helper(self):
        self.assertEqual(_parse_bbox("1,2,3,4"), (1.0, 2.0, 3.0, 4.0))
        self.assertEqual(_parse_bbox(" 1 , 2 , 3 , 4 "), (1.0, 2.0, 3.0, 4.0))
        self.assertIsNone(_parse_bbox("1,2,3"))
        self.assertIsNone(_parse_bbox(""))
        # west > east → invalid.
        self.assertIsNone(_parse_bbox("4,2,3,1"))
        self.assertEqual(_parse_bbox([1, 2, 3, 4]), (1.0, 2.0, 3.0, 4.0))

    def test_row_to_feature_drops_rows_outside_bbox(self):
        outside_row = {
            "XGCSWGS84": "13,4050",
            "YGCSWGS84": "52,5200",
            "UKATEGORIE": "1",
            "UJAHR": "2024",
            "UMONAT": "5",
            "USTUNDE": "10",
        }
        self.assertIsNone(_row_to_feature(outside_row, bbox=(12.0, 51.0, 13.0, 52.0)))
        self.assertIsNotNone(_row_to_feature(outside_row, bbox=None))


# --------------------------------------------------------------------------- #
# CKAN connector
# --------------------------------------------------------------------------- #


class _JsonResponse:
    """Minimal stand-in for a requests.Response that yields JSON."""

    def __init__(self, payload, status_code=200, content_type="application/json"):
        self._payload = payload
        self.status_code = status_code
        self.text = str(payload)
        self.headers = {"Content-Type": content_type}
        # The GeoJSON and CSV connectors read the body as bytes through
        # `_http.fetch_bytes`, which uses `response.content`. A real
        # `requests.Response` always carries it, so this stand-in must too —
        # without it the delegating connectors fail on the response object
        # rather than on anything the test is actually asserting.
        self.content = json.dumps(payload).encode()

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self):
        return self._payload


class _BytesResponse(_StreamMixin):
    """Stand-in for a binary response (used by CSV/GTFS connectors under the hood)."""

    def __init__(self, content):
        self.content = content if isinstance(content, bytes) else content.encode("utf-8")

    def raise_for_status(self):
        return None


CKAN_PACKAGE = {
    "success": True,
    "result": {
        "name": "bike-counters",
        "resources": [
            {
                "id": "r-pdf",
                "name": "Methodology",
                "format": "PDF",
                "url": "http://example/method.pdf",
            },
            {
                "id": "r-csv",
                "name": "Counts",
                "format": "CSV",
                "url": "http://example/counts.csv",
            },
            {
                "id": "r-geo",
                "name": "Stations",
                "format": "GeoJSON",
                "url": "http://example/stations.geojson",
            },
        ],
    },
}

STATIONS_GEOJSON = {
    "type": "FeatureCollection",
    "features": [
        {
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [12.37, 51.34]},
            "properties": {"id": "S1", "name": "Augustusplatz"},
        }
    ],
}


class CKANConnectorTests(TestCase):
    def test_resolves_geojson_resource_by_preference_and_delegates(self):
        from connectors.ckan_connector import CKANConnector

        # CKAN resolves a resource and then hands the URL to the GeoJSON
        # connector, so two fetches happen in one call. Both end up at the same
        # `requests.get`, so one patch covers them and dispatches by URL.
        seen = []

        def dispatch(url, params=None, timeout=None, headers=None):
            seen.append(url)
            if "/api/3/action/" in url:
                return _JsonResponse(CKAN_PACKAGE)
            if url.endswith(".geojson"):
                return _JsonResponse(STATIONS_GEOJSON)
            raise AssertionError(f"Unexpected URL {url}")

        with mock.patch(
            "connectors.ckan_connector.requests.get", side_effect=dispatch
        ):
            result = CKANConnector().fetch(
                {
                    "portal_url": "https://opendata.example/",
                    "package_id": "bike-counters",
                }
            )

        self.assertEqual(result.record_count, 1)
        self.assertEqual(
            result.feature_collection["features"][0]["properties"]["name"],
            "Augustusplatz",
        )
        # First call hits the CKAN package_show endpoint, then the resource URL.
        self.assertTrue(any("/api/3/action/package_show" in u for u in seen))
        self.assertTrue(any(u.endswith(".geojson") for u in seen))

    def test_validate_config_requires_portal_and_id(self):
        from connectors.ckan_connector import CKANConnector

        errors = CKANConnector().validate_config({})
        self.assertTrue(any("portal_url" in e for e in errors))
        self.assertTrue(any("package_id or resource_id" in e for e in errors))


# --------------------------------------------------------------------------- #
# WFS connector
# --------------------------------------------------------------------------- #


WFS_RESPONSE = {
    "type": "FeatureCollection",
    "features": [
        {
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [12.4, 51.3]},
            "properties": {"id": "D1", "name": "Zentrum"},
        },
        {
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [12.5, 51.4]},
            "properties": {"id": "D2", "name": "Plagwitz"},
        },
    ],
}


@dataclass
class _StubBounds:
    extent: tuple


@dataclass
class _StubWorkspace:
    bounds: _StubBounds


class WFSConnectorTests(TestCase):
    def test_fetch_returns_feature_collection(self):
        from connectors.wfs_connector import WFSConnector

        with mock.patch(
            "connectors.wfs_connector.requests.get",
            return_value=_JsonResponse(WFS_RESPONSE),
        ):
            result = WFSConnector().fetch(
                {"url": "https://wfs.example/", "layer_name": "districts"}
            )
        self.assertEqual(result.record_count, 2)
        ids = {f["properties"]["id"] for f in result.feature_collection["features"]}
        self.assertEqual(ids, {"D1", "D2"})

    def test_workspace_bbox_is_added_to_params(self):
        from connectors.wfs_connector import WFSConnector

        captured = {}

        def fake_get(url, params=None, headers=None, timeout=None):
            captured["params"] = params
            return _JsonResponse(WFS_RESPONSE)

        ws = _StubWorkspace(bounds=_StubBounds(extent=(12.0, 51.0, 13.0, 52.0)))
        with mock.patch("connectors.wfs_connector.requests.get", side_effect=fake_get):
            WFSConnector().fetch(
                {"url": "https://wfs.example/", "layer_name": "districts"},
                workspace=ws,
            )
        self.assertIn("bbox", captured["params"])
        self.assertTrue(captured["params"]["bbox"].startswith("12.0,51.0,13.0,52.0,EPSG:4326"))

    def test_bbox_axis_order_yx_swaps_coordinates(self):
        from connectors.wfs_connector import WFSConnector

        captured = {}

        def fake_get(url, params=None, headers=None, timeout=None):
            captured["params"] = params
            return _JsonResponse(WFS_RESPONSE)

        ws = _StubWorkspace(bounds=_StubBounds(extent=(12.0, 51.0, 13.0, 52.0)))
        with mock.patch("connectors.wfs_connector.requests.get", side_effect=fake_get):
            WFSConnector().fetch(
                {
                    "url": "https://wfs.example/",
                    "layer_name": "flood",
                    "bbox_axis_order": "yx",
                },
                workspace=ws,
            )
        # Y,X order: south,west,north,east instead of west,south,east,north.
        self.assertTrue(
            captured["params"]["bbox"].startswith("51.0,12.0,52.0,13.0,EPSG:4326")
        )

    def test_cql_filter_disables_workspace_bbox(self):
        from connectors.wfs_connector import WFSConnector

        captured = {}

        def fake_get(url, params=None, headers=None, timeout=None):
            captured["params"] = params
            return _JsonResponse(WFS_RESPONSE)

        ws = _StubWorkspace(bounds=_StubBounds(extent=(12.0, 51.0, 13.0, 52.0)))
        with mock.patch("connectors.wfs_connector.requests.get", side_effect=fake_get):
            WFSConnector().fetch(
                {
                    "url": "https://wfs.example/",
                    "layer_name": "districts",
                    "cql_filter": "population > 1000",
                },
                workspace=ws,
            )
        self.assertNotIn("bbox", captured["params"])
        self.assertEqual(captured["params"]["CQL_FILTER"], "population > 1000")

    def test_validate_config_flags_missing_fields(self):
        from connectors.wfs_connector import WFSConnector

        errors = WFSConnector().validate_config({})
        self.assertTrue(any("URL" in e for e in errors))
        self.assertTrue(any("layer_name" in e for e in errors))


# --------------------------------------------------------------------------- #
# REST connector
# --------------------------------------------------------------------------- #


UBA_LIKE_RESPONSE = {
    "stations": [
        {
            "id": "DESN001",
            "name": "Leipzig-Mitte",
            "coords": {"lat": "51.3397", "lon": "12.3731"},
            "no2_ugm3": 28.4,
        },
        {
            "id": "DESN002",
            "name": "Leipzig-West",
            "coords": {"lat": "51.3300", "lon": "12.3100"},
            "no2_ugm3": 22.1,
        },
        {
            "id": "BAD",
            "name": "no-coords",
            "coords": {"lat": None, "lon": None},
            "no2_ugm3": None,
        },
    ]
}


class RESTConnectorTests(TestCase):
    def test_fetch_with_lat_lon_mapping(self):
        from connectors.rest_connector import RESTConnector

        with mock.patch(
            "connectors.rest_connector.requests.get",
            return_value=_JsonResponse(UBA_LIKE_RESPONSE),
        ):
            result = RESTConnector().fetch(
                {
                    "url": "https://uba.example/stations",
                    "json_path": "stations",
                    "geometry_mapping": {"lat": "coords.lat", "lon": "coords.lon"},
                }
            )
        self.assertEqual(result.record_count, 2)  # BAD is dropped (no coords)
        f = result.feature_collection["features"][0]
        self.assertEqual(f["geometry"]["type"], "Point")
        # Comma-decimal would also work; here we use plain floats.
        self.assertAlmostEqual(f["geometry"]["coordinates"][0], 12.3731)
        self.assertEqual(f["properties"]["id"], "DESN001")

    def test_fetch_with_embedded_geojson_geometry(self):
        from connectors.rest_connector import RESTConnector

        payload = {
            "items": [
                {
                    "name": "Park A",
                    "shape": {"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 0]]]},
                }
            ]
        }
        with mock.patch(
            "connectors.rest_connector.requests.get",
            return_value=_JsonResponse(payload),
        ):
            result = RESTConnector().fetch(
                {
                    "url": "https://example/",
                    "json_path": "items",
                    "geometry_mapping": {"geojson": "shape"},
                }
            )
        self.assertEqual(result.record_count, 1)
        self.assertEqual(result.feature_collection["features"][0]["geometry"]["type"], "Polygon")

    def test_validate_config_requires_geometry_mapping(self):
        from connectors.rest_connector import RESTConnector

        errors = RESTConnector().validate_config({"url": "https://x"})
        self.assertTrue(any("geometry_mapping" in e for e in errors))


# --------------------------------------------------------------------------- #
# Mobilithek connector
# --------------------------------------------------------------------------- #


class MobilithekConnectorTests(TestCase):
    def test_open_mode_dispatches_geojson_to_geojson_connector(self):
        from connectors.mobilithek_connector import MobilithekConnector

        with mock.patch(
            "requests.get",
            return_value=_JsonResponse(STATIONS_GEOJSON),
        ):
            result = MobilithekConnector().fetch(
                {
                    "distribution_url": "https://mobilithek.example/stations.geojson",
                    "format_hint": "geojson",
                }
            )
        self.assertEqual(result.record_count, 1)
        self.assertEqual(
            result.feature_collection["features"][0]["properties"]["name"],
            "Augustusplatz",
        )

    def test_open_mode_dispatches_gtfs_to_gtfs_connector(self):
        from connectors.mobilithek_connector import MobilithekConnector

        archive = _build_archive()
        with mock.patch(
            "connectors.gtfs_connector.requests.get",
            return_value=_BytesResponse(archive),
        ):
            result = MobilithekConnector().fetch(
                {
                    "distribution_url": "https://mobilithek.example/gtfs.zip",
                    "format_hint": "gtfs",
                    "inner_options": {"layer": "transit_stops"},
                }
            )
        self.assertGreater(result.record_count, 0)
        ids = {f["properties"]["stop_id"] for f in result.feature_collection["features"]}
        self.assertIn("A", ids)

    def test_subscriber_mode_validates_cert_paths(self):
        from connectors.mobilithek_connector import MobilithekConnector

        errors = MobilithekConnector().validate_config(
            {
                "distribution_url": "https://x",
                "format_hint": "geojson",
                "mode": "subscriber",
            }
        )
        self.assertTrue(any("cert_path" in e and "key_path" in e for e in errors))

    def test_subscriber_mode_passes_cert_to_inner_connector(self):
        from connectors.mobilithek_connector import MobilithekConnector

        captured: dict = {}

        def fake_get(url, *args, **kwargs):
            captured["url"] = url
            captured["cert"] = kwargs.get("cert")
            return _JsonResponse(STATIONS_GEOJSON)

        with mock.patch(
            "requests.get", side_effect=fake_get
        ):
            result = MobilithekConnector().fetch(
                {
                    "distribution_url": "https://mobilithek.example/restricted.geojson",
                    "format_hint": "geojson",
                    "mode": "subscriber",
                    "cert_path": "/run/secrets/cert.pem",
                    "key_path": "/run/secrets/key.pem",
                }
            )

        self.assertEqual(result.record_count, 1)
        self.assertEqual(
            captured["cert"], ("/run/secrets/cert.pem", "/run/secrets/key.pem")
        )
        self.assertEqual(
            captured["url"], "https://mobilithek.example/restricted.geojson"
        )

    def test_open_mode_does_not_send_cert(self):
        from connectors.mobilithek_connector import MobilithekConnector

        captured: dict = {}

        def fake_get(url, *args, **kwargs):
            captured["cert"] = kwargs.get("cert", "SENTINEL_NOT_PASSED")
            return _JsonResponse(STATIONS_GEOJSON)

        with mock.patch(
            "requests.get", side_effect=fake_get
        ):
            MobilithekConnector().fetch(
                {
                    "distribution_url": "https://mobilithek.example/open.geojson",
                    "format_hint": "geojson",
                }
            )

        self.assertEqual(captured["cert"], "SENTINEL_NOT_PASSED")

    def test_subscriber_mode_test_connection_sends_cert_on_head(self):
        from connectors.mobilithek_connector import MobilithekConnector

        captured: dict = {}

        class _HeadResponse:
            headers = {"Content-Length": "1234"}

            def raise_for_status(self):
                return None

        def fake_head(url, *args, **kwargs):
            captured["cert"] = kwargs.get("cert")
            return _HeadResponse()

        with mock.patch(
            "connectors.mobilithek_connector.requests.head", side_effect=fake_head
        ):
            result = MobilithekConnector().test_connection(
                {
                    "distribution_url": "https://mobilithek.example/restricted.geojson",
                    "format_hint": "geojson",
                    "mode": "subscriber",
                    "cert_path": "/run/secrets/cert.pem",
                    "key_path": "/run/secrets/key.pem",
                }
            )

        self.assertTrue(result.success)
        self.assertEqual(
            captured["cert"], ("/run/secrets/cert.pem", "/run/secrets/key.pem")
        )
        self.assertIn("subscriber mode", result.message)

    def test_validate_rejects_unknown_format(self):
        from connectors.mobilithek_connector import MobilithekConnector

        errors = MobilithekConnector().validate_config(
            {"distribution_url": "https://x", "format_hint": "datex"}
        )
        self.assertTrue(any("format_hint" in e for e in errors))


class GermanPresetsTests(TestCase):
    """German federal preset connectors delegate correctly to CSV/REST."""

    BNETZA_CSV = (
        "Betreiber;Straße;Breitengrad;Längengrad;Nennleistung\n"
        "EnBW;Hauptstr. 1;51.3400;12.3700;22\n"
        "Ionity;Autobahnraststätte;51.3500;12.3800;350\n"
    )

    def _csv_response(self, text, encoding="cp1252"):
        class _Resp:
            content = text.encode(encoding)
            status_code = 200

            def raise_for_status(self):
                return None

        return _Resp()

    def test_bnetza_fetch_delegates_with_correct_columns(self):
        from connectors.german_presets import BNetzAChargingConnector

        with mock.patch(
            "requests.get",
            return_value=self._csv_response(self.BNETZA_CSV),
        ):
            result = BNetzAChargingConnector().fetch(
                {"url": "https://example.com/bnetza.csv"}
            )
        self.assertEqual(result.record_count, 2)
        feat = result.feature_collection["features"][0]
        self.assertEqual(feat["geometry"]["coordinates"], [12.37, 51.34])
        self.assertIn("Betreiber", feat["properties"])

    def test_bnetza_validate_requires_url(self):
        from connectors.german_presets import BNetzAChargingConnector

        errors = BNetzAChargingConnector().validate_config({})
        self.assertTrue(any("url" in e for e in errors))

    # Shape of the live v3 station list: column names once, rows as arrays.
    UBA_V3 = {
        "indices": [
            "station id", "station code", "station name", "station city",
            "station active from", "station active to",
            "station longitude", "station latitude",
        ],
        "data": {
            "1": ["1", "DESN025", "Leipzig-Mitte", "Leipzig", "1993-01-01", None,
                  "12.3773", "51.3441"],
            "2": ["2", "DESN001", "Closed", "Leipzig", "1980-01-01", "1999-01-01",
                  "12.38", "51.34"],
            "3": ["3", "DEBE010", "Elsewhere", "Berlin", "1990-01-01", None,
                  "13.35", "52.54"],
        },
    }

    def _uba_fetch(self, workspace=None):
        from connectors.german_presets import UBAAirQualityConnector

        with mock.patch(
            "connectors.rest_connector.requests.get",
            return_value=_MockJSONResponse(self.UBA_V3),
        ):
            return UBAAirQualityConnector().fetch({}, workspace)

    def test_uba_air_reads_the_column_oriented_response(self):
        result = self._uba_fetch()
        names = [f["properties"]["name"] for f in result.feature_collection["features"]]
        self.assertEqual(names, ["Leipzig-Mitte", "Elsewhere"])

    def test_uba_air_keeps_only_stations_inside_the_workspace(self):
        ws = _Workspace(bounds=_Bounds(extent=(12.2, 51.2, 12.6, 51.5)))
        result = self._uba_fetch(ws)
        self.assertEqual(result.record_count, 1)
        feat = result.feature_collection["features"][0]
        self.assertEqual(feat["properties"]["station_code"], "DESN025")
        self.assertEqual(feat["geometry"]["coordinates"], [12.3773, 51.3441])

    def test_dwd_validate_requires_url(self):
        from connectors.german_presets import DWDClimateConnector

        errors = DWDClimateConnector().validate_config({})
        self.assertTrue(any("url" in e for e in errors))

    def test_bast_validate_requires_url(self):
        from connectors.german_presets import BASTCountsConnector

        errors = BASTCountsConnector().validate_config({})
        self.assertTrue(any("url" in e for e in errors))


class ZensusGridConnectorTests(TestCase):
    """Zensus 2022 100m grid connector — parses INSPIRE grid IDs and
    converts EPSG:3035 cells to WGS84 polygons."""

    SAMPLE_CSV = (
        "Gitter_ID_100m;Einwohner;Alter_unter_18;Alter_65_und_aelter\n"
        "100mN28550E43900;45;12;8\n"
        "100mN28551E43900;0;0;0\n"
        "100mN28552E43901;30;5;10\n"
        # Outside Leipzig bbox (far north):
        "100mN35000E43000;100;20;20\n"
    )

    def _fake_get(self, csv_text):
        class _Resp:
            content = csv_text.encode("utf-8")
            status_code = 200

            def raise_for_status(self):
                return None

        return _Resp()

    def test_parse_grid_id(self):
        from connectors.zensus_grid_connector import _parse_grid_id

        result = _parse_grid_id("100mN26850E43350")
        self.assertEqual(result, (100, 4335000, 2685000))

    def test_fetch_filters_by_min_population(self):
        from connectors.zensus_grid_connector import ZensusGridConnector

        with mock.patch(
            "connectors.zensus_grid_connector.requests.get",
            return_value=self._fake_get(self.SAMPLE_CSV),
        ):
            result = ZensusGridConnector().fetch(
                {
                    "url": "https://example.com/zensus.csv",
                    "indicator_columns": ["Einwohner", "Alter_unter_18", "Alter_65_und_aelter"],
                    "min_population": 1,
                }
            )
        # Row with Einwohner=0 is skipped
        self.assertEqual(result.record_count, 3)
        for feat in result.feature_collection["features"]:
            self.assertEqual(feat["geometry"]["type"], "Polygon")
            self.assertGreater(feat["properties"]["Einwohner"], 0)

    def test_fetch_clips_to_workspace_bbox(self):
        from connectors.zensus_grid_connector import ZensusGridConnector

        @dataclass
        class _B:
            extent: tuple = (12.2, 51.2, 12.6, 51.5)

        @dataclass
        class _W:
            bounds: _B = None

        with mock.patch(
            "connectors.zensus_grid_connector.requests.get",
            return_value=self._fake_get(self.SAMPLE_CSV),
        ):
            result = ZensusGridConnector().fetch(
                {
                    "url": "https://example.com/zensus.csv",
                    "indicator_columns": ["Einwohner", "Alter_unter_18", "Alter_65_und_aelter"],
                    "min_population": 1,
                },
                workspace=_W(bounds=_B()),
            )
        # The far-north cell (N35000) should be outside Leipzig bbox
        self.assertLess(result.record_count, 3)

    def test_validate_config_requires_url_and_indicators(self):
        from connectors.zensus_grid_connector import ZensusGridConnector

        errors = ZensusGridConnector().validate_config({})
        self.assertTrue(any("url" in e for e in errors))
        self.assertTrue(any("indicator_columns" in e for e in errors))


class HTTPHelperTests(TestCase):
    """Shared client-cert helper used by every connector that talks HTTP."""

    def test_returns_tuple_when_both_cert_and_key_present(self):
        from connectors._http import cert_from_config, request_kwargs

        cfg = {"client_cert_path": "/c.pem", "client_key_path": "/k.pem"}
        self.assertEqual(cert_from_config(cfg), ("/c.pem", "/k.pem"))
        self.assertEqual(request_kwargs(cfg), {"cert": ("/c.pem", "/k.pem")})

    def test_returns_single_path_for_combined_pem(self):
        from connectors._http import cert_from_config

        self.assertEqual(
            cert_from_config({"client_cert_path": "/combined.pem"}),
            "/combined.pem",
        )

    def test_returns_none_when_no_cert_configured(self):
        from connectors._http import cert_from_config, request_kwargs

        self.assertIsNone(cert_from_config({}))
        self.assertEqual(request_kwargs({}), {})
        self.assertIsNone(cert_from_config(None))


class OSMTemplateExtensionsTests(TestCase):
    """The decision-support templates (kindergartens, hospitals, public
    buildings, pedestrian crossings, EV chargers) must be registered and
    must compile against a workspace bbox without hitting the network."""

    def test_new_templates_registered(self):
        from connectors.osm_connector import OVERPASS_TEMPLATES

        for tpl in (
            "kindergartens",
            "hospitals",
            "public_buildings",
            "pedestrian_crossings",
            "ev_chargers_osm",
        ):
            self.assertIn(tpl, OVERPASS_TEMPLATES)

    def test_templates_render_workspace_bbox(self):
        from connectors.osm_connector import OSMOverpassConnector

        # Re-use the same workspace stub pattern as the other tests in this file.
        @dataclass
        class _Bnds:
            extent: tuple = (12.295, 51.236, 12.549, 51.443)

        @dataclass
        class _Ws:
            bounds: _Bnds = None

        ws = _Ws(bounds=_Bnds())
        conn = OSMOverpassConnector()
        for tpl in (
            "kindergartens",
            "hospitals",
            "public_buildings",
            "pedestrian_crossings",
            "ev_chargers_osm",
        ):
            q = conn._build_query({"template": tpl}, ws)
            self.assertIn("51.236,12.295,51.443,12.549", q)
            self.assertNotIn("{bbox}", q)

    def test_node_templates_ask_for_coordinates(self):
        """`out tags` prints no lat/lon, so a node layer silently stays empty."""
        from connectors.osm_connector import OVERPASS_TEMPLATES

        for name, query in OVERPASS_TEMPLATES.items():
            self.assertNotIn("out tags;", query, name)

    def test_aborted_query_is_an_error_not_an_empty_layer(self):
        """Overpass answers 200 with a `remark` when a query times out."""
        from connectors.osm_connector import OSMOverpassConnector, OverpassIncompleteError

        payload = {
            "elements": [],
            "remark": 'runtime error: Query timed out in "query" at line 3 after 91 seconds.',
        }
        with mock.patch(
            "connectors.osm_connector.requests.post",
            return_value=_OSMFakeResponse(json_data=payload),
        ), self.assertRaises(OverpassIncompleteError):
            OSMOverpassConnector().fetch({"template": "trees", "bbox": "51,12,52,13"})

    def test_overpass_call_routed_through_request_mock(self):
        """Sanity-check that fetch() round-trips the response through the
        shared element-to-feature converter for the new templates."""
        from connectors.osm_connector import OSMOverpassConnector

        sample = {
            "elements": [
                {
                    "type": "node",
                    "id": 1,
                    "lat": 51.34,
                    "lon": 12.37,
                    "tags": {"amenity": "kindergarten", "name": "Kita Süd"},
                }
            ]
        }

        @dataclass
        class _Bnds:
            extent: tuple = (12.295, 51.236, 12.549, 51.443)

        @dataclass
        class _Ws:
            bounds: _Bnds = None

        ws = _Ws(bounds=_Bnds())

        with mock.patch(
            "connectors.osm_connector.requests.post",
            return_value=_OSMFakeResponse(json_data=sample),
        ):
            result = OSMOverpassConnector().fetch({"template": "kindergartens"}, ws)

        self.assertEqual(result.record_count, 1)
        feat = result.feature_collection["features"][0]
        self.assertEqual(feat["geometry"]["type"], "Point")
        self.assertEqual(feat["properties"]["amenity"], "kindergarten")


# ---------------------------------------------------------------------------
# Mobilithek catalog browser tests
# ---------------------------------------------------------------------------

# Minimal DCAT-AP RDF/XML fixture with two datasets:
#   1. A GTFS transit feed (Deutsche Bahn)
#   2. A GeoJSON / CSV bike-counter dataset (municipality)
_DCAT_AP_FIXTURE = b"""<?xml version="1.0" encoding="UTF-8"?>
<rdf:RDF
  xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
  xmlns:rdfs="http://www.w3.org/2000/01/rdf-schema#"
  xmlns:dcat="http://www.w3.org/ns/dcat#"
  xmlns:dct="http://purl.org/dc/terms/"
  xmlns:foaf="http://xmlns.com/foaf/0.1/"
  xmlns:xml="http://www.w3.org/XML/1998/namespace">

  <!-- Dataset 1: nationwide GTFS feed -->
  <dcat:Dataset rdf:about="https://mobilithek.info/offers/11111">
    <dct:title xml:lang="de">Deutschlandweites GTFS-Paket</dct:title>
    <dct:title xml:lang="en">Nationwide GTFS package</dct:title>
    <dct:description xml:lang="de">Haltestellen und Fahrtplandaten fuer ganz Deutschland.</dct:description>
    <dcat:keyword xml:lang="de">GTFS</dcat:keyword>
    <dcat:keyword xml:lang="de">Fahrplandaten</dcat:keyword>
    <dct:publisher>
      <foaf:Organization>
        <foaf:name xml:lang="de">Deutsche Bahn AG</foaf:name>
      </foaf:Organization>
    </dct:publisher>
    <dcat:distribution>
      <dcat:Distribution rdf:about="https://mobilithek.info/offers/11111/dist/1">
        <dcat:downloadURL rdf:resource="https://download.example.com/db-gtfs.zip"/>
        <dct:format>GTFS</dct:format>
        <dct:license rdf:resource="https://creativecommons.org/licenses/by/4.0/"/>
      </dcat:Distribution>
    </dcat:distribution>
  </dcat:Dataset>

  <!-- Dataset 2: bike counter GeoJSON (also has a CSV distribution) -->
  <dcat:Dataset rdf:about="https://mobilithek.info/offers/22222">
    <dct:title xml:lang="de">Radverkehrszaehlstellen Leipzig</dct:title>
    <dct:description xml:lang="de">Automatische Radverkehrszaehlung der Stadt Leipzig.</dct:description>
    <dcat:keyword xml:lang="de">Radverkehr</dcat:keyword>
    <dct:publisher>
      <foaf:Organization>
        <foaf:name xml:lang="de">Stadt Leipzig</foaf:name>
      </foaf:Organization>
    </dct:publisher>
    <dcat:distribution>
      <dcat:Distribution rdf:about="https://mobilithek.info/offers/22222/dist/1">
        <dcat:downloadURL rdf:resource="https://download.example.com/bike-counters.geojson"/>
        <dct:format>GeoJSON</dct:format>
        <dct:license rdf:resource="https://www.govdata.de/dl-de/by-2-0"/>
      </dcat:Distribution>
    </dcat:distribution>
    <dcat:distribution>
      <dcat:Distribution rdf:about="https://mobilithek.info/offers/22222/dist/2">
        <dcat:downloadURL rdf:resource="https://download.example.com/bike-counters.csv"/>
        <dct:format>CSV</dct:format>
        <dct:license rdf:resource="https://www.govdata.de/dl-de/by-2-0"/>
      </dcat:Distribution>
    </dcat:distribution>
  </dcat:Dataset>

  <!-- Dataset 3: DATEX II feed (no supported format_hint) -->
  <dcat:Dataset rdf:about="https://mobilithek.info/offers/33333">
    <dct:title xml:lang="de">Baustellen Autobahn GmbH DATEX II</dct:title>
    <dct:description xml:lang="de">Realtime-Baustellen auf Bundesautobahnen.</dct:description>
    <dcat:keyword xml:lang="de">DATEX II</dcat:keyword>
    <dcat:distribution>
      <dcat:Distribution rdf:about="https://mobilithek.info/offers/33333/dist/1">
        <dcat:accessURL rdf:resource="https://datex.example.com/roadworks"/>
        <dct:format>DATEX II</dct:format>
      </dcat:Distribution>
    </dcat:distribution>
  </dcat:Dataset>

</rdf:RDF>
"""


class MobilithekCatalogTests(TestCase):
    """Tests for mobilithek_catalog.parse_catalog and browse_catalog."""

    def _datasets(self):
        from connectors.mobilithek_catalog import parse_catalog

        return parse_catalog(_DCAT_AP_FIXTURE)

    # ------------------------------------------------------------------
    # parse_catalog
    # ------------------------------------------------------------------

    def test_parse_returns_three_datasets(self):
        datasets = self._datasets()
        self.assertEqual(len(datasets), 3)

    def test_parse_title_german_preferred(self):
        datasets = {d.uid: d for d in self._datasets()}
        # Dataset 1 has both de and en titles — German should win
        ds1 = datasets["https://mobilithek.info/offers/11111"]
        self.assertIn("GTFS", ds1.title)
        self.assertIn("Deutschland", ds1.title)

    def test_parse_publisher_extracted(self):
        datasets = {d.uid: d for d in self._datasets()}
        ds1 = datasets["https://mobilithek.info/offers/11111"]
        self.assertIn("Deutsche Bahn", ds1.publisher)

    def test_parse_keywords(self):
        datasets = {d.uid: d for d in self._datasets()}
        ds1 = datasets["https://mobilithek.info/offers/11111"]
        self.assertIn("GTFS", ds1.keywords)

    def test_parse_gtfs_distribution(self):
        datasets = {d.uid: d for d in self._datasets()}
        ds1 = datasets["https://mobilithek.info/offers/11111"]
        self.assertEqual(len(ds1.distributions), 1)
        dist = ds1.distributions[0]
        self.assertEqual(dist.url, "https://download.example.com/db-gtfs.zip")
        self.assertEqual(dist.format_hint, "gtfs")
        self.assertIn("creativecommons", dist.license_url)

    def test_parse_multiple_distributions(self):
        datasets = {d.uid: d for d in self._datasets()}
        ds2 = datasets["https://mobilithek.info/offers/22222"]
        self.assertEqual(len(ds2.distributions), 2)
        hints = {d.format_hint for d in ds2.distributions}
        self.assertIn("geojson", hints)
        self.assertIn("csv", hints)

    def test_parse_datexii_format_hint(self):
        """DATEX II gets its own format_hint value even though it's not directly parseable."""
        datasets = {d.uid: d for d in self._datasets()}
        ds3 = datasets["https://mobilithek.info/offers/33333"]
        dist = ds3.distributions[0]
        self.assertEqual(dist.format_hint, "datexii")
        self.assertEqual(dist.url, "https://datex.example.com/roadworks")

    # ------------------------------------------------------------------
    # CatalogDataset.best_distribution
    # ------------------------------------------------------------------

    def test_best_distribution_prefers_requested_format(self):
        datasets = {d.uid: d for d in self._datasets()}
        ds2 = datasets["https://mobilithek.info/offers/22222"]
        best_csv = ds2.best_distribution("csv")
        self.assertEqual(best_csv.format_hint, "csv")
        best_geojson = ds2.best_distribution("geojson")
        self.assertEqual(best_geojson.format_hint, "geojson")

    def test_best_distribution_falls_back_to_geojson(self):
        """Without an explicit preference the default priority picks geojson over csv."""
        datasets = {d.uid: d for d in self._datasets()}
        ds2 = datasets["https://mobilithek.info/offers/22222"]
        best = ds2.best_distribution()
        self.assertEqual(best.format_hint, "geojson")

    def test_has_supported_format_true(self):
        datasets = {d.uid: d for d in self._datasets()}
        self.assertTrue(datasets["https://mobilithek.info/offers/11111"].has_supported_format())
        self.assertTrue(datasets["https://mobilithek.info/offers/22222"].has_supported_format())

    def test_has_supported_format_false_for_datexii(self):
        datasets = {d.uid: d for d in self._datasets()}
        self.assertFalse(datasets["https://mobilithek.info/offers/33333"].has_supported_format())

    # ------------------------------------------------------------------
    # browse_catalog
    # ------------------------------------------------------------------

    def test_browse_no_keyword_returns_all(self):
        from connectors.mobilithek_catalog import browse_catalog

        results = browse_catalog(_xml_bytes=_DCAT_AP_FIXTURE)
        self.assertEqual(len(results), 3)

    def test_browse_keyword_filter(self):
        from connectors.mobilithek_catalog import browse_catalog

        results = browse_catalog(keyword="GTFS", _xml_bytes=_DCAT_AP_FIXTURE)
        self.assertEqual(len(results), 1)
        self.assertIn("GTFS", results[0].title)

    def test_browse_keyword_matches_description(self):
        from connectors.mobilithek_catalog import browse_catalog

        results = browse_catalog(keyword="Bundesautobahn", _xml_bytes=_DCAT_AP_FIXTURE)
        self.assertEqual(len(results), 1)
        self.assertIn("DATEX", results[0].title)

    def test_browse_keyword_matches_keywords_field(self):
        from connectors.mobilithek_catalog import browse_catalog

        results = browse_catalog(keyword="Fahrplandaten", _xml_bytes=_DCAT_AP_FIXTURE)
        self.assertEqual(len(results), 1)
        self.assertIn("GTFS", results[0].title)

    def test_browse_returns_sorted_by_title(self):
        from connectors.mobilithek_catalog import browse_catalog

        results = browse_catalog(_xml_bytes=_DCAT_AP_FIXTURE)
        titles = [r.title for r in results]
        self.assertEqual(titles, sorted(titles, key=str.lower))

    def test_browse_empty_keyword_no_match(self):
        from connectors.mobilithek_catalog import browse_catalog

        results = browse_catalog(keyword="ThisKeywordDoesNotExist", _xml_bytes=_DCAT_AP_FIXTURE)
        self.assertEqual(len(results), 0)

    # ------------------------------------------------------------------
    # get_distribution_url
    # ------------------------------------------------------------------

    def test_get_distribution_url_found(self):
        from connectors.mobilithek_catalog import get_distribution_url

        url = get_distribution_url(
            "https://mobilithek.info/offers/11111",
            _xml_bytes=_DCAT_AP_FIXTURE,
        )
        self.assertEqual(url, "https://download.example.com/db-gtfs.zip")

    def test_get_distribution_url_with_format_preference(self):
        from connectors.mobilithek_catalog import get_distribution_url

        url = get_distribution_url(
            "https://mobilithek.info/offers/22222",
            format_preference="csv",
            _xml_bytes=_DCAT_AP_FIXTURE,
        )
        self.assertEqual(url, "https://download.example.com/bike-counters.csv")

    def test_get_distribution_url_not_found(self):
        from connectors.mobilithek_catalog import get_distribution_url

        url = get_distribution_url(
            "https://mobilithek.info/offers/99999",
            _xml_bytes=_DCAT_AP_FIXTURE,
        )
        self.assertIsNone(url)

    # ------------------------------------------------------------------
    # Format normalization edge cases
    # ------------------------------------------------------------------

    def test_norm_format_media_type_uris(self):
        from connectors.mobilithek_catalog import _norm_format

        self.assertEqual(_norm_format("application/json"), "json")
        self.assertEqual(_norm_format("application/geo+json"), "geojson")
        self.assertEqual(_norm_format("https://www.iana.org/assignments/media-types/text/csv"), "csv")
        self.assertEqual(_norm_format("application/x-gtfs+zip"), "gtfs")
        self.assertIsNone(_norm_format("application/xml"))
        self.assertIsNone(_norm_format("application/octet-stream"))

    # ------------------------------------------------------------------
    # Malformed XML
    # ------------------------------------------------------------------

    def test_parse_malformed_xml_raises_value_error(self):
        from connectors.mobilithek_catalog import parse_catalog

        with self.assertRaises(ValueError):
            parse_catalog(b"<this is not valid xml >>>")

    def test_parse_empty_catalog(self):
        from connectors.mobilithek_catalog import parse_catalog

        result = parse_catalog(b'<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"/>')
        self.assertEqual(result, [])


class _OSMFakeResponse:
    """Minimal stand-in for ``requests.Response`` used by the OSM tests above.

    Other test classes in this file define their own fake responses tailored
    to the request/response shape of their connector (CSV needs ``.content``,
    Unfallatlas needs ``.content``+ encoding, etc.) — keep this one local to
    the OSM tests so it can't collide with them.
    """

    def __init__(self, json_data=None):
        self._json = json_data or {}
        self.status_code = 200
        self.headers = {"Content-Type": "application/json"}
        self.text = ""

    def raise_for_status(self):
        return None

    def json(self):
        return self._json


# ---------------------------------------------------------------------------
# KPI importer tests (ADFC Fahrradklimatest + MiD modal-split)
# ---------------------------------------------------------------------------

_ADFC_CSV = (
    "Ort;Einwohnerklasse;Gesamtbewertung;Sicherheit;Komfort\n"
    "Leipzig;Großstadt;3,8;4,2;3,5\n"
    "München;Großstadt;3,5;3,8;3,2\n"
    "Musterstadt;Kleinstadt;4,1;4,5;4,0\n"
    ";Großstadt;2,0;2,1;1,9\n"  # empty city — should be skipped
)

_MID_CSV = (
    "Raumeinheit;Fuß;Rad;ÖV;MIV\n"
    "Leipzig;22;19;16;43\n"
    "München;24;18;21;37\n"
    ";10;5;5;80\n"  # empty city — should be skipped
)


class ADFCFahrradklimaTests(TestCase):
    """ADFC Fahrradklimatest CSV parser tests."""

    def test_parse_basic_grades(self):
        from connectors.kpi_importers import parse_adfc

        records = parse_adfc(_csv_bytes=_ADFC_CSV.encode())
        # 3 cities (empty city row skipped), 1 record each (no subcategories)
        self.assertEqual(len(records), 3)
        by_city = {r.city_name: r for r in records}
        self.assertAlmostEqual(by_city["Leipzig"].value, 3.8)
        self.assertAlmostEqual(by_city["München"].value, 3.5)
        self.assertAlmostEqual(by_city["Musterstadt"].value, 4.1)

    def test_parse_with_subcategories(self):
        from connectors.kpi_importers import parse_adfc

        records = parse_adfc(
            _csv_bytes=_ADFC_CSV.encode(),
            subcategory_cols=["Sicherheit", "Komfort"],
        )
        # 3 cities × (1 overall + 2 subcategories) = 9
        self.assertEqual(len(records), 9)
        leipzig = [r for r in records if r.city_name == "Leipzig"]
        self.assertEqual(len(leipzig), 3)
        codes = {r.goal_code for r in leipzig}
        self.assertIn("adfc_fahrradklima", codes)
        self.assertIn("adfc_fahrradklima_sicherheit", codes)
        self.assertIn("adfc_fahrradklima_komfort", codes)

    def test_parse_german_decimal_comma(self):
        from connectors.kpi_importers import parse_adfc

        records = parse_adfc(_csv_bytes=_ADFC_CSV.encode())
        # "3,8" should be parsed as 3.8
        leipzig = [r for r in records if r.city_name == "Leipzig"][0]
        self.assertAlmostEqual(leipzig.value, 3.8)

    def test_goal_code_is_correct(self):
        from connectors.kpi_importers import parse_adfc

        records = parse_adfc(_csv_bytes=_ADFC_CSV.encode())
        for r in records:
            self.assertEqual(r.goal_code, "adfc_fahrradklima")
            self.assertEqual(r.unit, "Note / grade (1–6)")

    def test_skips_empty_city(self):
        from connectors.kpi_importers import parse_adfc

        records = parse_adfc(_csv_bytes=_ADFC_CSV.encode())
        cities = {r.city_name for r in records}
        self.assertNotIn("", cities)

    def test_requires_url_or_bytes(self):
        from connectors.kpi_importers import parse_adfc

        with self.assertRaises(ValueError):
            parse_adfc()


class MiDModalSplitTests(TestCase):
    """MiD 2017 modal-split CSV parser tests."""

    def test_parse_basic_modal_split(self):
        from connectors.kpi_importers import parse_mid

        records = parse_mid(_csv_bytes=_MID_CSV.encode())
        # 2 cities × 4 modes = 8
        self.assertEqual(len(records), 8)

    def test_parse_mode_values(self):
        from connectors.kpi_importers import parse_mid

        records = parse_mid(_csv_bytes=_MID_CSV.encode())
        leipzig = {r.goal_code: r for r in records if r.city_name == "Leipzig"}
        self.assertAlmostEqual(leipzig["mid_walking_share"].value, 22.0)
        self.assertAlmostEqual(leipzig["mid_cycling_share"].value, 19.0)
        self.assertAlmostEqual(leipzig["mid_transit_share"].value, 16.0)
        self.assertAlmostEqual(leipzig["mid_car_share"].value, 43.0)

    def test_all_modes_have_percent_unit(self):
        from connectors.kpi_importers import parse_mid

        records = parse_mid(_csv_bytes=_MID_CSV.encode())
        for r in records:
            self.assertEqual(r.unit, "%")

    def test_skips_empty_city(self):
        from connectors.kpi_importers import parse_mid

        records = parse_mid(_csv_bytes=_MID_CSV.encode())
        cities = {r.city_name for r in records}
        self.assertNotIn("", cities)

    def test_custom_column_names(self):
        from connectors.kpi_importers import parse_mid

        custom_csv = (
            "Stadt;Gehen;Fahrrad;Bus;Auto\n"
            "Leipzig;22;19;16;43\n"
        ).encode()
        records = parse_mid(
            _csv_bytes=custom_csv,
            city_col="Stadt",
            walking_col="Gehen",
            cycling_col="Fahrrad",
            transit_col="Bus",
            car_col="Auto",
        )
        self.assertEqual(len(records), 4)

    def test_handles_percentage_symbol(self):
        from connectors.kpi_importers import parse_mid

        csv_with_pct = "Raumeinheit;Fuß;Rad;ÖV;MIV\nLeipzig;22%;19%;16%;43%\n".encode()
        records = parse_mid(_csv_bytes=csv_with_pct)
        self.assertEqual(len(records), 4)
        by_code = {r.goal_code: r for r in records}
        self.assertAlmostEqual(by_code["mid_cycling_share"].value, 19.0)

    def test_requires_url_or_bytes(self):
        from connectors.kpi_importers import parse_mid

        with self.assertRaises(ValueError):
            parse_mid()


class CityNormalizationTests(TestCase):
    """Tests for the accent-folding city name matcher."""

    def test_normalize_basic(self):
        from connectors.kpi_importers import _normalize_city

        self.assertEqual(_normalize_city("Leipzig"), "leipzig")
        self.assertEqual(_normalize_city("MÜNCHEN"), "munchen")
        self.assertEqual(_normalize_city("  Köln  "), "koln")
        self.assertEqual(_normalize_city("Düsseldorf"), "dusseldorf")
        self.assertEqual(_normalize_city("Freiburg im Breisgau"), "freiburg im breisgau")


class MobilithekDiscoveryTests(TestCase):
    """`MobilithekConnector.discover` against the in-memory DCAT-AP fixture."""

    def _connector(self):
        from connectors.mobilithek_connector import MobilithekConnector

        return MobilithekConnector()

    def test_supports_discovery(self):
        self.assertTrue(self._connector().supports_discovery())

    def test_discover_supported_only_filters_datexii(self):
        page = self._connector().discover(_xml_bytes=_DCAT_AP_FIXTURE)
        # GTFS + GeoJSON datasets are kept; the DATEX II dataset is filtered.
        self.assertEqual(page.total, 2)
        hints = {e.format_hint for e in page.entries}
        self.assertEqual(hints, {"gtfs", "geojson"})

    def test_discover_show_all_includes_datexii(self):
        page = self._connector().discover(
            facets={"show_all": "1"}, _xml_bytes=_DCAT_AP_FIXTURE
        )
        self.assertEqual(page.total, 3)
        hints = {e.format_hint for e in page.entries}
        self.assertIn("datexii", hints)

    def test_discover_keyword_filter(self):
        page = self._connector().discover(query="GTFS", _xml_bytes=_DCAT_AP_FIXTURE)
        self.assertEqual(page.total, 1)
        self.assertEqual(page.entries[0].format_hint, "gtfs")

    def test_discover_gtfs_maps_to_transit_stops_layer(self):
        page = self._connector().discover(query="GTFS", _xml_bytes=_DCAT_AP_FIXTURE)
        entry = page.entries[0]
        self.assertEqual(entry.suggested_layer_kind, "transit_stops")
        self.assertEqual(
            entry.suggested_config["distribution_url"],
            "https://download.example.com/db-gtfs.zip",
        )
        self.assertEqual(entry.suggested_config["format_hint"], "gtfs")
        self.assertEqual(entry.suggested_config["mode"], "open")

    def test_discover_format_counts_facet(self):
        page = self._connector().discover(_xml_bytes=_DCAT_AP_FIXTURE)
        counts = page.facets["format_counts"]
        # Each catalog dataset contributes once via its best_distribution.
        self.assertEqual(counts.get("gtfs"), 1)
        self.assertEqual(counts.get("geojson"), 1)
        self.assertEqual(counts.get("datexii"), 1)

    def test_discover_catalog_url_override_via_facet(self):
        captured = {}

        def fake_browse(keyword=None, catalog_url=None, _xml_bytes=None, **_):
            captured["url"] = catalog_url
            return []

        with mock.patch(
            "connectors.mobilithek_catalog.browse_catalog", side_effect=fake_browse
        ):
            self._connector().discover(
                facets={"catalog_url": "https://override.example/feed.rdf"}
            )
        self.assertEqual(captured["url"], "https://override.example/feed.rdf")

    def test_discover_catalog_url_failure_returns_url_in_facets(self):
        with mock.patch(
            "connectors.mobilithek_catalog.browse_catalog",
            side_effect=RuntimeError("404 Not Found"),
        ):
            page = self._connector().discover(
                facets={"catalog_url": "https://broken.example/feed.rdf"}
            )
        self.assertIn("404", page.message)
        self.assertEqual(page.facets["catalog_url"], "https://broken.example/feed.rdf")

    def test_quick_add_happy_path(self):
        entry = self._connector().quick_add(
            {
                "name": "GTFS Sachsen",
                "distribution_url": "https://x.example/feed.zip",
                "format_hint": "gtfs",
            }
        )
        self.assertEqual(entry.suggested_name, "GTFS Sachsen")
        self.assertEqual(entry.suggested_layer_kind, "transit_stops")
        self.assertEqual(entry.suggested_config["distribution_url"], "https://x.example/feed.zip")
        self.assertEqual(entry.suggested_config["format_hint"], "gtfs")
        self.assertIn("custom", entry.badges)

    def test_quick_add_rejects_unsupported_format(self):
        with self.assertRaises(ValueError):
            self._connector().quick_add(
                {"name": "x", "distribution_url": "https://x.example/y", "format_hint": "pdf"}
            )

    def test_quick_add_requires_https(self):
        with self.assertRaises(ValueError):
            self._connector().quick_add(
                {"name": "x", "distribution_url": "ftp://example.com/y", "format_hint": "gtfs"}
            )


class ZipExtractionTests(TestCase):
    """`extract_member_if_zip` and end-to-end ZIP support in the CSV +
    Unfallatlas + GeoJSON connectors."""

    @staticmethod
    def _make_zip(members):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            for name, content in members.items():
                zf.writestr(name, content)
        return buf.getvalue()

    # ------------------------------------------------------------------
    # helper
    # ------------------------------------------------------------------

    def test_passthrough_when_not_zip(self):
        from connectors._http import extract_member_if_zip

        raw = b"col1,col2\n1,2\n"
        self.assertEqual(extract_member_if_zip(raw), raw)

    def test_extracts_first_csv(self):
        from connectors._http import extract_member_if_zip

        archive = self._make_zip({"unfaelle_2024.csv": b"A;B\n1;2\n"})
        self.assertEqual(extract_member_if_zip(archive), b"A;B\n1;2\n")

    def test_walks_nested_destatis_layout(self):
        from connectors._http import extract_member_if_zip

        archive = self._make_zip(
            {
                "UnfaelleMitPersonenschaden_2024/CSV/Unfaelle_2024.csv": b"X;Y\n3;4\n",
                "UnfaelleMitPersonenschaden_2024/readme.txt": b"ignore",
            }
        )
        self.assertEqual(extract_member_if_zip(archive), b"X;Y\n3;4\n")

    def test_zip_without_matching_member_raises(self):
        from connectors._http import extract_member_if_zip

        archive = self._make_zip({"readme.txt": b"x", "image.png": b"\x89PNG"})
        with self.assertRaises(ValueError) as ctx:
            extract_member_if_zip(archive, extensions=(".csv",))
        self.assertIn(".csv", str(ctx.exception))

    def test_picks_largest_matching_member(self):
        """A real-world archive ships one small metadata CSV plus the big
        data CSV. The picker must choose the data file, not the first one in
        archive order. This is the bug that gave the mfdz body.zip a 2888-row
        result instead of millions."""
        from connectors._http import extract_member_if_zip

        archive = self._make_zip(
            {
                "metadata.csv": b"key,value\nbuild,2024-01\n",
                "body.csv": b"col,a,b\n" + b"x,1,2\n" * 5000,
            }
        )
        out = extract_member_if_zip(archive, extensions=(".csv",))
        self.assertIn(b"x,1,2", out)
        self.assertNotIn(b"build,2024-01", out)

    def test_return_member_name_round_trips(self):
        from connectors._http import extract_member_if_zip

        archive = self._make_zip({"data.csv": b"a,b\n1,2\n"})
        out, member = extract_member_if_zip(
            archive, extensions=(".csv",), return_member_name=True
        )
        self.assertEqual(out, b"a,b\n1,2\n")
        self.assertEqual(member, "data.csv")

        raw = b"plain,csv\n1,2\n"
        out, member = extract_member_if_zip(
            raw, extensions=(".csv",), return_member_name=True
        )
        self.assertEqual(out, raw)
        self.assertIsNone(member)

    # ------------------------------------------------------------------
    # CSV connector
    # ------------------------------------------------------------------

    def test_csv_connector_reads_zipped_csv(self):
        from connectors.csv_connector import CSVConnector

        archive = self._make_zip(
            {"data.csv": b"name,lat,lon\nstop,50.0,12.0\n"}
        )
        # `csv_connector` re-exports `fetch_bytes` after the `from ._http import`
        # statement, so we patch that bound name.
        with mock.patch(
            "connectors.csv_connector.fetch_bytes", return_value=archive
        ):
            result = CSVConnector().fetch({"url": "http://example/x.zip"})
        self.assertEqual(result.record_count, 1)

    # ------------------------------------------------------------------
    # Unfallatlas connector
    # ------------------------------------------------------------------

    def test_unfallatlas_connector_reads_zipped_csv(self):
        from connectors.unfallat_connector import UnfallatlasConnector

        archive = self._make_zip(
            {
                "UnfaelleMitPersonenschaden_2024/CSV/Unfaelle_2024.csv": (
                    UNFALLATLAS_CSV.encode("utf-8")
                )
            }
        )
        with mock.patch(
            "connectors.unfallat_connector.fetch_bytes", return_value=archive
        ):
            result = UnfallatlasConnector().fetch(
                {"url": "http://example/u.zip", "clip_to_workspace": False}
            )
        # The fixture has 3 rows; with no clipping all 3 land as features.
        self.assertEqual(result.record_count, 3)

    # ------------------------------------------------------------------
    # GeoJSON connector
    # ------------------------------------------------------------------

    def test_geojson_connector_reads_zipped_geojson(self):
        from connectors.geojson_connector import GeoJSONConnector

        archive = self._make_zip(
            {
                "layer.geojson": (
                    b'{"type":"FeatureCollection","features":['
                    b'{"type":"Feature","geometry":{"type":"Point","coordinates":[12,51]},'
                    b'"properties":{"name":"a"}}]}'
                )
            }
        )
        with mock.patch(
            "connectors.geojson_connector.fetch_bytes", return_value=archive
        ):
            result = GeoJSONConnector().fetch({"url": "http://example/x.zip"})
        self.assertEqual(result.record_count, 1)


class UnfallatlasMfdzLayoutTests(TestCase):
    """The Mobility Data Foundation mirror (data.mfdz.de) re-publishes the
    Destatis accident files as comma-delimited CSV with renamed columns:
    LON/LAT instead of XGCSWGS84/YGCSWGS84, IstSonstig instead of IstSonstige,
    STRZUSTAND instead of USTRZUSTAND. The connector must accept both."""

    MFDZ_CSV = (
        "OBJECTID,ULAND,UREGBEZ,UKREIS,UGEMEINDE,UJAHR,UMONAT,USTUNDE,UWOCHENTAG,"
        "UKATEGORIE,UART,UTYP1,ULICHTVERH,IstRad,IstPKW,IstFuss,IstKrad,IstGkfz,"
        "IstSonstig,STRZUSTAND,LON,LAT\n"
        "1,14,01,001,001,2024,5,14,3,2,5,1,0,1,1,0,0,0,0,0,12.3731,51.3397\n"
        "2,14,01,001,001,2024,7,22,5,3,1,2,0,0,1,1,0,0,0,0,12.4000,51.3500\n"
    ).encode("utf-8")

    def test_fetch_reads_comma_delimited_with_lon_lat_columns(self):
        from connectors.unfallat_connector import UnfallatlasConnector

        with mock.patch(
            "connectors.unfallat_connector.fetch_bytes", return_value=self.MFDZ_CSV
        ):
            result = UnfallatlasConnector().fetch(
                {"url": "http://example/u.csv", "clip_to_workspace": False}
            )
        self.assertEqual(result.record_count, 2)
        first = result.feature_collection["features"][0]
        self.assertEqual(first["geometry"]["coordinates"], [12.3731, 51.3397])
        self.assertEqual(first["properties"]["severity"], "serious")
        # IstRad=1, IstPKW=1 → cyclist + car
        self.assertEqual(
            sorted(first["properties"]["involved_modes"]), ["car", "cyclist"]
        )
        # IstSonstig column under its renamed alias still works (was 0 here)
        self.assertNotIn("other", first["properties"]["involved_modes"])

    def test_test_connection_accepts_mfdz_layout(self):
        from connectors.unfallat_connector import UnfallatlasConnector

        with mock.patch(
            "connectors.unfallat_connector.fetch_bytes", return_value=self.MFDZ_CSV
        ):
            result = UnfallatlasConnector().test_connection(
                {"url": "http://example/u.csv", "clip_to_workspace": False}
            )
        self.assertTrue(result.success, result.message)
        # "required columns detected" has never been part of this connector's
        # message — the assertion was written against wording that does not
        # exist. What proves the MFDZ layout was understood is that both rows
        # were read through the renamed columns, not merely that nothing threw.
        self.assertIn("2 rows parsed", result.message)

    def test_test_connection_reports_aliases_when_columns_missing(self):
        from connectors.unfallat_connector import UnfallatlasConnector

        bad = b"OBJECTID,UJAHR,LON,LAT\n1,2024,12.0,51.0\n"
        with mock.patch(
            "connectors.unfallat_connector.fetch_bytes", return_value=bad
        ):
            result = UnfallatlasConnector().test_connection(
                {"url": "http://example/u.csv", "clip_to_workspace": False}
            )
        self.assertFalse(result.success)
        # UKATEGORIE is missing; LON/LAT present so they shouldn't be flagged.
        self.assertIn("UKATEGORIE", result.message)
        self.assertNotIn("longitude", result.message)

    def test_explicit_delimiter_overrides_auto_detection(self):
        from connectors.unfallat_connector import UnfallatlasConnector

        # Header contains both ',' and ';' — auto-detect would pick whichever
        # is more frequent (here, ';'). Forcing ',' must still work.
        weird = (
            "OBJECTID,UKATEGORIE,LON,LAT,extra;col\n"
            "1,2,12.0,51.0,;\n"
        ).encode("utf-8")
        with mock.patch(
            "connectors.unfallat_connector.fetch_bytes", return_value=weird
        ):
            result = UnfallatlasConnector().fetch(
                {
                    "url": "http://example/u.csv",
                    "clip_to_workspace": False,
                    "delimiter": ",",
                }
            )
        self.assertEqual(result.record_count, 1)

    def test_delimiter_auto_detection_picks_semicolon_for_destatis(self):
        from connectors.unfallat_connector import _resolve_delimiter

        header = "OBJECTID;UJAHR;UMONAT;UKATEGORIE;XGCSWGS84;YGCSWGS84\nrow\n"
        self.assertEqual(_resolve_delimiter(header, None), ";")

    def test_delimiter_auto_detection_picks_comma_for_mfdz(self):
        from connectors.unfallat_connector import _resolve_delimiter

        header = "OBJECTID,UJAHR,UMONAT,UKATEGORIE,LON,LAT\nrow\n"
        self.assertEqual(_resolve_delimiter(header, None), ",")


class UnfallatlasDiagnosticsAndFallbackTests(TestCase):
    """Behaviour the operator depends on when the clip result is 0.

    A clip that keeps nothing is a configuration problem, so the sync has to
    refuse it and say which two boxes disagree. The earlier behaviour —
    importing the whole file instead — turned a broken configuration into a
    successful sync whose only trace was a warning line, and shipped a
    workspace full of another region's data that the map could not show.
    """

    NATIONWIDE_CSV = (
        # Two rows, neither in the (10, 50, 11, 51) bbox below.
        "OBJECTID,UJAHR,UMONAT,USTUNDE,UWOCHENTAG,UKATEGORIE,UART,UTYP1,ULICHTVERH,"
        "IstRad,IstPKW,IstFuss,IstKrad,IstGkfz,IstSonstig,STRZUSTAND,LON,LAT\n"
        "1,2024,5,14,3,2,5,1,0,1,1,0,0,0,0,0,12.3731,51.3397\n"
        "2,2024,7,22,5,3,1,2,0,0,1,1,0,0,0,0,12.4000,51.3500\n"
    ).encode("utf-8")

    class _FakeBounds:
        extent = (10.0, 50.0, 11.0, 51.0)

    class _FakeWS:
        bounds = None
        slug = "fake"

    def _ws(self):
        ws = self._FakeWS()
        ws.bounds = self._FakeBounds()
        return ws

    def test_fetch_refuses_when_the_clip_would_drop_everything(self):
        from connectors.unfallat_connector import UnfallatlasConnector

        with mock.patch(
            "connectors.unfallat_connector.fetch_bytes",
            return_value=self.NATIONWIDE_CSV,
        ), self.assertRaises(ValueError) as ctx:
            UnfallatlasConnector().fetch(
                {"url": "x", "clip_to_workspace": True}, workspace=self._ws()
            )
        self.assertIn("none of the 2 rows", str(ctx.exception).lower())

    def test_the_refusal_names_both_boxes_that_disagree(self):
        """Without both, the operator cannot tell which side is wrong."""
        from connectors.unfallat_connector import UnfallatlasConnector

        with mock.patch(
            "connectors.unfallat_connector.fetch_bytes",
            return_value=self.NATIONWIDE_CSV,
        ), self.assertRaises(ValueError) as ctx:
            UnfallatlasConnector().fetch(
                {"url": "x", "clip_to_workspace": True}, workspace=self._ws()
            )
        message = str(ctx.exception)
        self.assertIn("10.0000, 50.0000", message)   # workspace bounds
        self.assertIn("12.3731, 51.3397", message)   # where the data actually is
        self.assertIn("clip_to_workspace", message)  # the documented way out

    def test_an_unclipped_import_is_still_possible_on_purpose(self):
        """The refusal must not remove the deliberate whole-file import."""
        from connectors.unfallat_connector import UnfallatlasConnector

        with mock.patch(
            "connectors.unfallat_connector.fetch_bytes",
            return_value=self.NATIONWIDE_CSV,
        ):
            result = UnfallatlasConnector().fetch(
                {"url": "x", "clip_to_workspace": False}, workspace=self._ws()
            )
        self.assertEqual(result.record_count, 2)

    def test_an_empty_file_is_not_reported_as_a_bounds_problem(self):
        """No rows at all is a different fault and must not be misnamed."""
        from connectors.unfallat_connector import UnfallatlasConnector

        header_only = self.NATIONWIDE_CSV.split(b"\n")[0] + b"\n"
        with mock.patch(
            "connectors.unfallat_connector.fetch_bytes", return_value=header_only
        ):
            result = UnfallatlasConnector().fetch(
                {"url": "x", "clip_to_workspace": True}, workspace=self._ws()
            )
        self.assertEqual(result.record_count, 0)

    def test_fetch_keeps_clip_when_at_least_one_row_is_inside(self):
        from connectors.unfallat_connector import UnfallatlasConnector

        # Bbox covers the second row (12.4/51.35) but not the first.
        ws = self._ws()
        ws.bounds.extent = (12.39, 51.34, 12.42, 51.36)
        with mock.patch(
            "connectors.unfallat_connector.fetch_bytes",
            return_value=self.NATIONWIDE_CSV,
        ):
            result = UnfallatlasConnector().fetch(
                {"url": "x", "clip_to_workspace": True}, workspace=ws
            )
        self.assertEqual(result.record_count, 1)
        self.assertEqual(result.warnings, [])
        self.assertEqual(result.diagnostics["inside_bounds_count"], 1)

    def test_test_connection_diagnostics_contain_geographic_summary(self):
        from connectors.unfallat_connector import UnfallatlasConnector

        with mock.patch(
            "connectors.unfallat_connector.fetch_bytes",
            return_value=self.NATIONWIDE_CSV,
        ):
            result = UnfallatlasConnector().test_connection(
                {"url": "x", "clip_to_workspace": True}, workspace=self._ws()
            )
        self.assertTrue(result.success)
        d = result.diagnostics
        # All four bbox numbers — west/south/east/north
        self.assertEqual(len(d["coord_range"]), 4)
        self.assertEqual(d["workspace_bounds"], [10.0, 50.0, 11.0, 51.0])
        # Both rows are outside the workspace bbox → inside count is 0,
        # which is exactly the case where the message must warn the user.
        self.assertEqual(d["inside_bounds_count"], 0)
        self.assertIn("None of them fall inside", result.message)
        # "Test connection" has to predict what a sync will do. It now refuses,
        # so promising a full-dataset import here would be a lie told one click
        # before the sync contradicts it.
        self.assertIn("would be refused", result.message)
        self.assertIn("10.0000, 50.0000", result.message)
        self.assertIn("12.3731, 51.3397", result.message)

    def test_test_connection_diagnostics_record_archive_member(self):
        from connectors.unfallat_connector import UnfallatlasConnector

        # Wrap the CSV in a zip that also contains a small metadata file.
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("metadata.csv", b"key,value\nbuild,2024-01\n")
            zf.writestr("body.csv", self.NATIONWIDE_CSV)
        archive = buf.getvalue()

        with mock.patch(
            "connectors.unfallat_connector.fetch_bytes",
            return_value=archive,
        ):
            result = UnfallatlasConnector().test_connection(
                {"url": "x.zip", "clip_to_workspace": False}, workspace=None
            )
        self.assertTrue(result.success, result.message)
        self.assertEqual(result.diagnostics["archive_member"], "body.csv")
        self.assertEqual(result.diagnostics["row_count"], 2)


class DedicatedBikeInfraClassifyTests(TestCase):
    """Classifier that splits dedicated bike infra into protected vs painted lane."""

    def _c(self, **tags):
        from connectors.osm_connector import _classify_bike_infra

        return _classify_bike_infra(tags)

    def test_standalone_cycleway_is_protected(self):
        self.assertEqual(self._c(highway="cycleway"), "protected")

    def test_track_is_protected(self):
        self.assertEqual(self._c(highway="residential", **{"cycleway:right": "track"}), "protected")
        self.assertEqual(self._c(highway="secondary", cycleway="track"), "protected")

    def test_bicycle_road_is_protected(self):
        self.assertEqual(self._c(highway="residential", bicycle_road="yes"), "protected")
        self.assertEqual(self._c(highway="living_street", cyclestreet="yes"), "protected")

    def test_designated_path_is_protected(self):
        self.assertEqual(self._c(highway="path", bicycle="designated"), "protected")

    def test_painted_lane_is_lane(self):
        self.assertEqual(self._c(highway="secondary", cycleway="lane"), "lane")
        self.assertEqual(self._c(highway="primary", **{"cycleway:left": "lane"}), "lane")

    def test_ambiguous_defaults_to_lane(self):
        # No recognizable protected signal → cautious "lane" reading.
        self.assertEqual(self._c(highway="tertiary"), "lane")


class DedicatedBikeYearTests(TestCase):
    """Year extraction from OSM date tags on dedicated bike infrastructure."""

    def _y(self, **tags):
        from connectors.osm_connector import _extract_bike_year

        return _extract_bike_year(tags)

    def test_year_only_start_date(self):
        self.assertEqual(self._y(start_date="2024"), 2024)

    def test_full_iso_start_date(self):
        self.assertEqual(self._y(start_date="2024-05-01"), 2024)

    def test_opening_date_fallback(self):
        self.assertEqual(self._y(opening_date="2021-09"), 2021)

    def test_no_date_tag_returns_none(self):
        self.assertIsNone(self._y(highway="cycleway"))

    def test_implausible_year_ignored(self):
        self.assertIsNone(self._y(start_date="not-a-date"))


class DedicatedBikeFetchTests(TestCase):
    """fetch() tags dedicated-bike features with bike_infra_class; others untouched."""

    def _fake_overpass(self, elements):
        return {"elements": elements}

    def _way(self, osm_id, tags):
        return {
            "type": "way",
            "id": osm_id,
            "geometry": [{"lon": 0.0, "lat": 0.0}, {"lon": 0.01, "lat": 0.0}],
            "tags": tags,
        }

    def test_dedicated_template_classifies_features(self):
        from connectors.osm_connector import OSMOverpassConnector

        elements = [
            self._way(1, {"highway": "cycleway"}),
            self._way(2, {"highway": "secondary", "cycleway": "lane"}),
        ]
        conn = OSMOverpassConnector()
        with mock.patch.object(conn, "_call_overpass", return_value=self._fake_overpass(elements)):
            result = conn.fetch(
                {"template": "dedicated_bike_network", "bbox": "0,0,1,1"}, workspace=None
            )
        classes = [f["properties"]["bike_infra_class"] for f in result.feature_collection["features"]]
        self.assertEqual(classes, ["protected", "lane"])

    def test_other_templates_are_not_classified(self):
        from connectors.osm_connector import OSMOverpassConnector

        elements = [self._way(1, {"highway": "cycleway"})]
        conn = OSMOverpassConnector()
        with mock.patch.object(conn, "_call_overpass", return_value=self._fake_overpass(elements)):
            result = conn.fetch(
                {"template": "bike_network", "bbox": "0,0,1,1"}, workspace=None
            )
        self.assertNotIn("bike_infra_class", result.feature_collection["features"][0]["properties"])

    def test_dedicated_template_sets_year_when_dated(self):
        from connectors.osm_connector import OSMOverpassConnector

        elements = [
            self._way(1, {"highway": "cycleway", "start_date": "2024-06-01"}),
            self._way(2, {"highway": "secondary", "cycleway": "lane"}),  # undated
        ]
        conn = OSMOverpassConnector()
        with mock.patch.object(conn, "_call_overpass", return_value=self._fake_overpass(elements)):
            result = conn.fetch(
                {"template": "dedicated_bike_network", "bbox": "0,0,1,1"}, workspace=None
            )
        feats = result.feature_collection["features"]
        self.assertEqual(feats[0]["properties"]["year"], 2024)
        self.assertNotIn("year", feats[1]["properties"])


# --------------------------------------------------------------------------- #
# GBFS shared-mobility connector
# --------------------------------------------------------------------------- #


GBFS_DISCOVERY_V2 = {
    "version": "2.3",
    "data": {
        "en": {
            "feeds": [
                {"name": "system_information", "url": "https://x/system_information.json"},
                {"name": "station_information", "url": "https://x/station_information.json"},
                {"name": "station_status", "url": "https://x/station_status.json"},
                {"name": "free_bike_status", "url": "https://x/free_bike_status.json"},
                {"name": "vehicle_types", "url": "https://x/vehicle_types.json"},
            ]
        }
    },
}

GBFS_DISCOVERY_V3 = {
    "version": "3.0",
    "data": {
        "feeds": [
            {"name": "station_information", "url": "https://x/station_information.json"},
            {"name": "station_status", "url": "https://x/station_status.json"},
            {"name": "vehicle_status", "url": "https://x/vehicle_status.json"},
        ]
    },
}

GBFS_FREE_BIKES = {
    "data": {
        "name": "nextbike Leipzig",
        "bikes": [
            {"bike_id": "b1", "lat": 51.34, "lon": 12.37, "is_reserved": 0, "is_disabled": 0},
            {"bike_id": "b2", "lat": 51.35, "lon": 12.38, "is_reserved": 0,
             "is_disabled": 0, "vehicle_type_id": "scoot1"},
            # Out of Leipzig bounds — clipped when a workspace is supplied.
            {"bike_id": "b3", "lat": 48.10, "lon": 11.50, "is_reserved": 0, "is_disabled": 0},
            # No coordinates — dropped.
            {"bike_id": "b4", "is_reserved": 0, "is_disabled": 0},
        ],
    }
}

GBFS_VEHICLE_TYPES = {
    "data": {
        "vehicle_types": [
            {"vehicle_type_id": "scoot1", "form_factor": "scooter",
             "propulsion_type": "electric", "name": "E-Scooter"},
        ]
    }
}

GBFS_STATION_INFO = {
    "data": {
        "name": "nextbike Leipzig",
        "stations": [
            {"station_id": "s1", "name": "Augustusplatz", "lat": 51.34,
             "lon": 12.38, "capacity": 10, "address": "Augustusplatz 1"},
            {"station_id": "s2", "name": "Hauptbahnhof", "lat": 51.345,
             "lon": 12.382, "capacity": 20},
        ],
    }
}

GBFS_STATION_STATUS = {
    "data": {
        "stations": [
            {"station_id": "s1", "num_bikes_available": 2, "num_docks_available": 8,
             "is_renting": 1, "is_returning": 1},
            {"station_id": "s2", "num_bikes_available": 0, "num_docks_available": 20,
             "is_renting": 1, "is_returning": 1},
        ]
    }
}


def _gbfs_dispatch(extra=None):
    """Return a requests.get stand-in dispatching GBFS URLs to fixtures."""
    routes = {
        "gbfs.json": GBFS_DISCOVERY_V2,
        "station_information.json": GBFS_STATION_INFO,
        "station_status.json": GBFS_STATION_STATUS,
        "free_bike_status.json": GBFS_FREE_BIKES,
        "vehicle_types.json": GBFS_VEHICLE_TYPES,
    }
    if extra:
        routes.update(extra)

    def dispatch(url, params=None, timeout=None, headers=None, **kwargs):
        for suffix, payload in routes.items():
            if url.endswith(suffix):
                return _JsonResponse(payload)
        raise AssertionError(f"Unexpected URL {url}")

    return mock.patch("connectors.gbfs_connector.requests.get", side_effect=dispatch)


class _FakeBounds:
    """Stand-in for a GEOS polygon exposing only `.extent` (W,S,E,N)."""

    def __init__(self, extent):
        self.extent = extent


class _FakeWorkspace:
    def __init__(self, extent):
        self.bounds = _FakeBounds(extent)


class GBFSVehiclesTests(TestCase):
    def _config(self, **over):
        cfg = {
            "discovery_url": "https://gbfs.nextbike.net/.../gbfs.json",
            "layer": "shared_vehicles",
        }
        cfg.update(over)
        return cfg

    def test_free_bikes_normalize_to_points(self):
        from connectors.gbfs_connector import GBFSConnector

        with _gbfs_dispatch():
            result = GBFSConnector().fetch(self._config(default_form_factor="bicycle"))
        feats = result.feature_collection["features"]
        # b4 has no coordinates → dropped; b1/b2/b3 kept (no workspace clip).
        self.assertEqual(len(feats), 3)
        ids = {f["properties"]["vehicle_id"] for f in feats}
        self.assertEqual(ids, {"b1", "b2", "b3"})
        b1 = next(f for f in feats if f["properties"]["vehicle_id"] == "b1")
        self.assertEqual(b1["geometry"]["type"], "Point")
        self.assertEqual(b1["properties"]["form_factor"], "bicycle")
        self.assertFalse(b1["properties"]["is_disabled"])
        self.assertEqual(b1["properties"]["provider"], "nextbike Leipzig")

    def test_vehicle_types_enrich_form_factor(self):
        from connectors.gbfs_connector import GBFSConnector

        with _gbfs_dispatch():
            result = GBFSConnector().fetch(self._config())
        b2 = next(
            f for f in result.feature_collection["features"]
            if f["properties"]["vehicle_id"] == "b2"
        )
        self.assertEqual(b2["properties"]["form_factor"], "scooter")
        self.assertEqual(b2["properties"]["propulsion_type"], "electric")
        self.assertEqual(b2["properties"]["vehicle_type"], "E-Scooter")

    def test_workspace_bounds_clip_vehicles(self):
        from connectors.gbfs_connector import GBFSConnector

        ws = _FakeWorkspace((12.295, 51.236, 12.549, 51.443))  # Leipzig bbox
        with _gbfs_dispatch():
            result = GBFSConnector().fetch(self._config(), workspace=ws)
        ids = {f["properties"]["vehicle_id"] for f in result.feature_collection["features"]}
        # b3 (Munich) is dropped; b1/b2 remain.
        self.assertEqual(ids, {"b1", "b2"})

    def test_missing_vehicle_feed_raises_helpful_message(self):
        from connectors.gbfs_connector import GBFSConnector

        # A station-only system: discovery without free_bike_status/vehicle_status.
        station_only = {
            "data": {"en": {"feeds": [
                {"name": "station_information", "url": "https://x/station_information.json"},
            ]}}
        }
        with _gbfs_dispatch({"gbfs.json": station_only}):
            res = GBFSConnector().test_connection(self._config())
        self.assertFalse(res.success)
        self.assertIn("free_bike_status", res.message)


class GBFSStationsTests(TestCase):
    def _config(self, **over):
        cfg = {
            "discovery_url": "https://gbfs.nextbike.net/.../gbfs.json",
            "layer": "shared_stations",
        }
        cfg.update(over)
        return cfg

    def test_stations_merge_info_and_status(self):
        from connectors.gbfs_connector import GBFSConnector

        with _gbfs_dispatch():
            result = GBFSConnector().fetch(self._config())
        feats = result.feature_collection["features"]
        self.assertEqual(len(feats), 2)
        s1 = next(f for f in feats if f["properties"]["station_id"] == "s1")
        self.assertEqual(s1["properties"]["name"], "Augustusplatz")
        self.assertEqual(s1["properties"]["capacity"], 10)
        self.assertEqual(s1["properties"]["num_vehicles_available"], 2)
        self.assertEqual(s1["properties"]["num_docks_available"], 8)
        # availability_ratio = available / capacity (planner rebalancing signal).
        self.assertEqual(s1["properties"]["availability_ratio"], 0.2)
        self.assertTrue(s1["properties"]["is_renting"])

    def test_empty_station_has_zero_ratio(self):
        from connectors.gbfs_connector import GBFSConnector

        with _gbfs_dispatch():
            result = GBFSConnector().fetch(self._config())
        s2 = next(
            f for f in result.feature_collection["features"]
            if f["properties"]["station_id"] == "s2"
        )
        self.assertEqual(s2["properties"]["availability_ratio"], 0.0)
        self.assertEqual(s2["properties"]["num_vehicles_available"], 0)

    def test_test_connection_reports_advertised_feeds(self):
        from connectors.gbfs_connector import GBFSConnector

        with _gbfs_dispatch():
            res = GBFSConnector().test_connection(self._config())
        self.assertTrue(res.success)
        self.assertIn("station_information", res.diagnostics["advertised_feeds"])
        self.assertEqual(res.diagnostics["feature_count"], 2)


class GBFSDiscoveryTests(TestCase):
    def test_v3_flat_discovery_and_vehicle_status_feed(self):
        from connectors.gbfs_connector import GBFSConnector

        vehicle_status = {
            "data": {"vehicles": [
                {"vehicle_id": "v1", "lat": 51.34, "lon": 12.37,
                 "is_reserved": False, "is_disabled": False},
            ]}
        }
        extra = {
            "gbfs.json": GBFS_DISCOVERY_V3,
            "vehicle_status.json": vehicle_status,
        }
        cfg = {
            "discovery_url": "https://x/gbfs.json",
            "layer": "shared_vehicles",
            "default_form_factor": "bicycle",
        }
        with _gbfs_dispatch(extra):
            result = GBFSConnector().fetch(cfg)
        feats = result.feature_collection["features"]
        self.assertEqual(len(feats), 1)
        self.assertEqual(feats[0]["properties"]["vehicle_id"], "v1")

    def test_validate_config_flags_missing_and_bad_layer(self):
        from connectors.gbfs_connector import GBFSConnector

        errors = GBFSConnector().validate_config({"discovery_url": "", "layer": "nope"})
        self.assertTrue(any("discovery URL" in e for e in errors))
        self.assertTrue(any("layer" in e for e in errors))


class StreetSpaceNormalizerTests(TestCase):
    """The street-space layers feed a space budget used to argue for removing
    people's parking, so normalisation must be exact about what OSM does and
    does not say."""

    def setUp(self):
        from connectors import osm_connector

        self.osm = osm_connector

    def _way(self, tags, coords=None):
        return {
            "type": "Feature",
            "geometry": {
                "type": "LineString",
                "coordinates": coords or [[0.0, 0.0], [0.0, 0.001]],
            },
            "properties": dict(tags),
        }

    # --- kerbside parking ---

    def test_current_scheme_is_read(self):
        feat = self._way({"parking:both": "lane", "parking:both:orientation": "parallel"})
        self.osm._normalize_street_parking(feat)
        props = feat["properties"]
        self.assertTrue(props["parking_present"])
        self.assertEqual(props["side"], "both")
        self.assertEqual(props["orientation"], "parallel")

    def test_legacy_scheme_is_read(self):
        feat = self._way({"parking:lane:right": "perpendicular"})
        self.osm._normalize_street_parking(feat)
        props = feat["properties"]
        self.assertTrue(props["parking_present"])
        self.assertEqual(props["side"], "right")
        self.assertEqual(props["orientation"], "perpendicular")

    def test_no_parking_is_recorded_as_absent(self):
        feat = self._way({"parking:both": "no"})
        self.osm._normalize_street_parking(feat)
        self.assertFalse(feat["properties"]["parking_present"])

    def test_separate_parking_is_not_counted_as_kerbside(self):
        feat = self._way({"parking:left": "separate"})
        self.osm._normalize_street_parking(feat)
        self.assertFalse(feat["properties"]["parking_present"])

    def test_length_is_measured_in_metres(self):
        feat = self._way({"parking:right": "lane"})
        self.osm._normalize_street_parking(feat)
        # 0.001 degrees of latitude is about 111 m.
        self.assertAlmostEqual(feat["properties"]["length_m"], 111.1, delta=1.0)

    def test_space_count_is_left_to_the_engine(self):
        """Bay length is a per-workspace parameter, so the connector must not
        bake a default into stored data."""
        feat = self._way({"parking:right": "lane"})
        self.osm._normalize_street_parking(feat)
        self.assertNotIn("estimated_spaces", feat["properties"])

    # --- car lanes ---

    def test_tagged_width_is_marked_as_tagged(self):
        feat = self._way({"lanes": "2", "width": "7.5"})
        self.osm._normalize_car_lanes(feat)
        props = feat["properties"]
        self.assertEqual(props["width_m"], 7.5)
        self.assertEqual(props["width_source"], "tagged")

    def test_lane_count_without_width_is_marked_estimated_with_no_number(self):
        feat = self._way({"lanes": "3"})
        self.osm._normalize_car_lanes(feat)
        props = feat["properties"]
        self.assertIsNone(props["width_m"])
        self.assertEqual(props["width_source"], "estimated")
        self.assertEqual(props["lanes"], 3)

    def test_neither_width_nor_lanes_is_unknown(self):
        feat = self._way({"highway": "residential"})
        self.osm._normalize_car_lanes(feat)
        self.assertEqual(feat["properties"]["width_source"], "unknown")

    def test_oneway_is_normalised_to_a_boolean(self):
        feat = self._way({"oneway": "yes", "lanes": "1"})
        self.osm._normalize_car_lanes(feat)
        self.assertIs(feat["properties"]["oneway"], True)

    # --- obstacles ---

    def test_tram_track_is_classified_as_a_cycling_obstacle(self):
        feat = self._way({"railway": "tram"})
        self.osm._normalize_obstacles(feat)
        self.assertEqual(feat["properties"]["obstacle_type"], "tram_track")
        self.assertEqual(feat["properties"]["affects"], "cycling")

    def test_bridge_and_tunnel_are_classified(self):
        bridge = self._way({"bridge": "yes", "highway": "primary"})
        self.osm._normalize_obstacles(bridge)
        self.assertEqual(bridge["properties"]["obstacle_type"], "bridge")

        tunnel = self._way({"tunnel": "yes", "highway": "primary"})
        self.osm._normalize_obstacles(tunnel)
        self.assertEqual(tunnel["properties"]["obstacle_type"], "tunnel")

    def test_unclassifiable_obstacle_still_gets_a_type(self):
        feat = self._way({"highway": "residential"})
        self.osm._normalize_obstacles(feat)
        self.assertEqual(feat["properties"]["obstacle_type"], "narrow_section")


class StreetSpaceTemplateTests(TestCase):
    def test_the_three_templates_exist_and_use_the_bbox_placeholder(self):
        from connectors.osm_connector import OVERPASS_TEMPLATES

        for name in ("street_parking", "car_lanes", "obstacles"):
            self.assertIn(name, OVERPASS_TEMPLATES)
            self.assertIn("{bbox}", OVERPASS_TEMPLATES[name])

    def test_obstacles_template_does_not_collect_every_fence_and_kerb(self):
        """`barrier=*` in OSM covers garden fences, walls and kerbs as well.

        Collecting those unfiltered buries the handful of barriers that decide
        whether a cycle lane can be built under thousands of irrelevant ones —
        which is exactly what the layer looked like before this filter.
        """
        from connectors.osm_connector import OVERPASS_TEMPLATES

        query = OVERPASS_TEMPLATES["obstacles"]
        self.assertNotIn('node["barrier"](', query)
        self.assertNotIn('way["barrier"](', query)
        for irrelevant in ("fence", "wall", "hedge", "kerb", "guard_rail"):
            self.assertNotIn(irrelevant, query)
        for relevant in ("bollard", "cycle_barrier", "chicane"):
            self.assertIn(relevant, query)

    def test_templates_are_offered_in_the_config_schema(self):
        from connectors.osm_connector import OSMOverpassConnector

        enum = OSMOverpassConnector.config_schema["template"]["enum"]
        for name in ("street_parking", "car_lanes", "obstacles"):
            self.assertIn(name, enum)


class PedestrianAndParkingTemplateTests(TestCase):
    """Contract tests for the two layers behind the parking-vs-walking view."""

    def test_the_templates_exist_and_use_the_bbox_placeholder(self):
        from connectors.osm_connector import OVERPASS_TEMPLATES

        for name in ("parking_lots", "footways"):
            self.assertIn(name, OVERPASS_TEMPLATES)
            self.assertIn("{bbox}", OVERPASS_TEMPLATES[name])

    def test_templates_are_offered_in_the_config_schema(self):
        from connectors.osm_connector import OSMOverpassConnector

        enum = OSMOverpassConnector.config_schema["template"]["enum"]
        for name in ("parking_lots", "footways"):
            self.assertIn(name, enum)

    def test_the_workspace_bbox_is_substituted(self):
        from connectors.osm_connector import OSMOverpassConnector

        # Same workspace stub pattern as the other template tests in this file.
        @dataclass
        class _Bnds:
            extent: tuple = (12.295, 51.236, 12.549, 51.443)

        @dataclass
        class _Ws:
            bounds: _Bnds = None

        ws = _Ws(bounds=_Bnds())
        connector = OSMOverpassConnector()
        for name in ("parking_lots", "footways"):
            query = connector._build_query({"template": name}, ws)
            self.assertIn("51.236,12.295,51.443,12.549", query)
            self.assertNotIn("{bbox}", query)

    def test_parking_lots_asks_for_geometry_not_just_a_centre_point(self):
        """The whole reason this template exists next to `parking` is that a
        lot's area is needed to estimate how many cars it holds. `out center`
        would give a pin and no footprint, silently making that impossible."""
        from connectors.osm_connector import OVERPASS_TEMPLATES

        query = OVERPASS_TEMPLATES["parking_lots"]
        self.assertIn("out geom", query)
        self.assertNotIn("out center", query)

    def test_parking_lots_does_not_replace_the_lighter_parking_template(self):
        """`parking` stays a cheap point layer. Turning it into polygons would
        make every workspace that already synced it pay for full rings."""
        from connectors.osm_connector import OVERPASS_TEMPLATES

        self.assertIn("parking", OVERPASS_TEMPLATES)
        self.assertIn("out center", OVERPASS_TEMPLATES["parking"])

    def test_footways_collects_both_osm_sidewalk_schemes(self):
        """OSM maps pedestrian space either as its own way or as a tag on the
        carriageway, and which one a city uses is a local habit. Collecting one
        scheme only would blank out half the cities on earth."""
        from connectors.osm_connector import OVERPASS_TEMPLATES

        query = OVERPASS_TEMPLATES["footways"]
        self.assertIn("footway", query)
        self.assertIn("pedestrian", query)
        self.assertIn("steps", query)
        for side in ("sidewalk:both", "sidewalk:left", "sidewalk:right"):
            self.assertIn(side, query)

    def test_both_templates_have_a_normalizer(self):
        from connectors.osm_connector import _STREET_SPACE_NORMALIZERS

        for name in ("parking_lots", "footways"):
            self.assertIn(name, _STREET_SPACE_NORMALIZERS)


class ParkingLotNormalizerTests(TestCase):
    def setUp(self):
        from connectors import osm_connector

        self.osm = osm_connector

    def _lot(self, tags, *, width_m=100.0, height_m=50.0):
        """A rectangular car park of a known size, near Leipzig."""
        import math

        d_lat = height_m / 111_132.0
        d_lon = width_m / (111_320.0 * math.cos(math.radians(51.34)))
        lon, lat = 12.37, 51.34
        ring = [
            [lon, lat],
            [lon + d_lon, lat],
            [lon + d_lon, lat + d_lat],
            [lon, lat + d_lat],
            [lon, lat],
        ]
        return {
            "type": "Feature",
            "geometry": {"type": "Polygon", "coordinates": [ring]},
            "properties": dict(tags),
        }

    def test_area_is_computed_from_the_footprint(self):
        feat = self._lot({"amenity": "parking"}, width_m=100.0, height_m=50.0)
        self.osm._normalize_parking_lots(feat)
        self.assertAlmostEqual(feat["properties"]["area_m2"], 5000.0, delta=25.0)

    def test_a_tagged_capacity_is_kept_and_marked_as_tagged(self):
        feat = self._lot({"amenity": "parking", "capacity": "120"})
        self.osm._normalize_parking_lots(feat)
        props = feat["properties"]
        self.assertEqual(props["capacity"], 120)
        self.assertEqual(props["capacity_source"], "tagged")

    def test_capacity_is_never_guessed_from_the_area(self):
        """Square metres per space depends on the layout standard in force,
        which is a per-workspace measures parameter. Baking a default in here
        would silently ignore that override — the same boundary the kerbside
        parking normaliser keeps."""
        feat = self._lot({"amenity": "parking"})
        self.osm._normalize_parking_lots(feat)
        props = feat["properties"]
        self.assertIsNone(props["capacity"])
        self.assertEqual(props["capacity_source"], "unknown")
        self.assertGreater(props["area_m2"], 0)

    def test_access_is_classified_so_private_lots_can_be_filtered_out(self):
        cases = {
            "yes": "public",
            "public": "public",
            "permissive": "public",
            "customers": "customers",
            "private": "private",
            "no": "private",
        }
        for tag, expected in cases.items():
            with self.subTest(access=tag):
                feat = self._lot({"amenity": "parking", "access": tag})
                self.osm._normalize_parking_lots(feat)
                self.assertEqual(feat["properties"]["access_class"], expected)

    def test_an_untagged_access_is_unknown_not_assumed_public(self):
        feat = self._lot({"amenity": "parking"})
        self.osm._normalize_parking_lots(feat)
        self.assertEqual(feat["properties"]["access_class"], "unknown")

    def test_form_fee_and_levels_are_read(self):
        feat = self._lot(
            {
                "amenity": "parking",
                "parking": "multi-storey",
                "fee": "yes",
                "parking:levels": "4",
            }
        )
        self.osm._normalize_parking_lots(feat)
        props = feat["properties"]
        self.assertEqual(props["parking_form"], "multi-storey")
        self.assertIs(props["fee"], True)
        self.assertEqual(props["levels"], 4)

    def test_an_unstated_fee_is_none_rather_than_false(self):
        feat = self._lot({"amenity": "parking"})
        self.osm._normalize_parking_lots(feat)
        self.assertIsNone(feat["properties"]["fee"])

    def test_an_interior_ring_is_subtracted_from_the_area(self):
        feat = self._lot({"amenity": "parking"}, width_m=100.0, height_m=100.0)
        outer = feat["geometry"]["coordinates"][0]
        lon0, lat0 = outer[0]
        lon1, lat1 = outer[2]
        # A hole covering the middle quarter of the lot.
        hole = [
            [lon0 + (lon1 - lon0) * 0.25, lat0 + (lat1 - lat0) * 0.25],
            [lon0 + (lon1 - lon0) * 0.75, lat0 + (lat1 - lat0) * 0.25],
            [lon0 + (lon1 - lon0) * 0.75, lat0 + (lat1 - lat0) * 0.75],
            [lon0 + (lon1 - lon0) * 0.25, lat0 + (lat1 - lat0) * 0.75],
        ]
        feat["geometry"]["coordinates"].append(hole)
        self.osm._normalize_parking_lots(feat)
        # 10 000 m² outer minus a 50 m x 50 m hole.
        self.assertAlmostEqual(feat["properties"]["area_m2"], 7500.0, delta=50.0)


class FootwayNormalizerTests(TestCase):
    """Pedestrian space is mapped two ways in OSM, and the difference between
    "surveyed, none here" and "nobody has looked" is the whole ballgame for a
    walkability reading — so both are pinned down here."""

    def setUp(self):
        from connectors import osm_connector

        self.osm = osm_connector

    def _way(self, tags):
        return {
            "type": "Feature",
            "geometry": {
                "type": "LineString",
                "coordinates": [[12.37, 51.34], [12.3714, 51.34]],
            },
            "properties": dict(tags),
        }

    def _normalized(self, tags):
        feat = self._way(tags)
        self.osm._normalize_footways(feat)
        return feat["properties"]

    # --- the three states of footway_present ---

    def test_a_tagged_sidewalk_is_present(self):
        props = self._normalized({"highway": "residential", "sidewalk": "both"})
        self.assertIs(props["footway_present"], True)
        self.assertEqual(props["sides"], "both")
        self.assertEqual(props["foot_scheme"], "street_tag")

    def test_a_surveyed_absence_is_false(self):
        props = self._normalized({"highway": "residential", "sidewalk": "no"})
        self.assertIs(props["footway_present"], False)
        self.assertEqual(props["sides"], "none")

    def test_silence_is_none_and_not_an_absence(self):
        """An untagged street is not a street without pavements. Collapsing
        these two would mark most of an unmapped city as hostile to walk in,
        which the data does not say."""
        props = self._normalized({"highway": "residential"})
        self.assertIsNone(props["footway_present"])
        self.assertEqual(props["sides"], "unknown")

    def test_one_side_tagged_yes_and_the_other_no(self):
        props = self._normalized(
            {"highway": "residential", "sidewalk:left": "yes", "sidewalk:right": "no"}
        )
        self.assertIs(props["footway_present"], True)
        self.assertEqual(props["sides"], "left")

    def test_an_unrecognised_sidewalk_value_stays_unknown(self):
        """A tag we do not understand is not evidence that there is no
        pavement. Reading it as an absence would invent a finding out of our
        own ignorance."""
        props = self._normalized({"highway": "residential", "sidewalk": "wibble"})
        self.assertIsNone(props["footway_present"])
        self.assertEqual(props["sides"], "unknown")

    def test_shared_space_is_flagged(self):
        """On a living street or a pedestrian street people on foot may use the
        full width, so "no pavement" there means something else entirely."""
        self.assertTrue(self._normalized({"highway": "living_street"})["shared_space"])
        self.assertTrue(self._normalized({"highway": "pedestrian"})["shared_space"])
        self.assertFalse(self._normalized({"highway": "residential"})["shared_space"])
        self.assertFalse(self._normalized({"highway": "footway"})["shared_space"])

    def test_a_separately_mapped_sidewalk_is_a_pointer_not_an_absence(self):
        """`sidewalk=separate` means the pavement exists and is mapped as its
        own way. Reading it as "surveyed, none here" would mark the streets in
        the best-mapped cities on Earth as having no pavement at all."""
        props = self._normalized({"highway": "residential", "sidewalk": "separate"})
        self.assertIsNone(props["footway_present"])
        self.assertEqual(props["sides"], "separate")

    def test_separate_is_kept_distinct_from_silence(self):
        """Both read as None, but only one of them says where to look."""
        separate = self._normalized({"highway": "residential", "sidewalk": "separate"})
        silent = self._normalized({"highway": "residential"})
        self.assertIsNone(separate["footway_present"])
        self.assertIsNone(silent["footway_present"])
        self.assertNotEqual(separate["sides"], silent["sides"])
        self.assertEqual(silent["sides"], "unknown")

    def test_separate_on_one_side_outranks_no_on_the_other(self):
        """One side mapped separately still means there is a pavement to find,
        so the street must not come out as a surveyed absence."""
        props = self._normalized(
            {"highway": "residential", "sidewalk:left": "no", "sidewalk:right": "separate"}
        )
        self.assertIsNone(props["footway_present"])
        self.assertEqual(props["sides"], "separate")

    def test_a_surveyed_side_still_wins_over_separate(self):
        """If one side is tagged as actually present, that is a reading, and a
        reading beats a pointer."""
        props = self._normalized(
            {"highway": "residential", "sidewalk:left": "yes", "sidewalk:right": "separate"}
        )
        self.assertIs(props["footway_present"], True)
        self.assertEqual(props["sides"], "left")

    # --- separate ways ---

    def test_a_footway_way_is_read_as_its_own_pedestrian_space(self):
        props = self._normalized({"highway": "footway", "width": "2.5"})
        self.assertEqual(props["foot_scheme"], "separate_way")
        self.assertIs(props["footway_present"], True)
        self.assertEqual(props["width_m"], 2.5)
        self.assertEqual(props["width_source"], "tagged")

    def test_a_way_closed_to_people_on_foot_is_a_surveyed_absence(self):
        props = self._normalized({"highway": "footway", "foot": "no"})
        self.assertIs(props["footway_present"], False)

    def test_steps_are_flagged(self):
        props = self._normalized({"highway": "steps", "step_count": "18"})
        self.assertTrue(props["is_steps"])
        self.assertEqual(props["step_count"], 18)

    def test_a_pedestrian_street_is_pedestrian_space(self):
        props = self._normalized({"highway": "pedestrian"})
        self.assertIs(props["footway_present"], True)
        self.assertEqual(props["foot_scheme"], "separate_way")

    # --- widths are never invented ---

    def test_width_source_is_never_estimated(self):
        """A carriageway width can be inferred from a lane count. There is no
        equivalent inference for a pavement, so this normaliser must only ever
        report a tagged width or admit it does not know."""
        for tags in (
            {"highway": "footway"},
            {"highway": "footway", "width": "2.5"},
            {"highway": "residential", "sidewalk": "both"},
            {"highway": "residential", "sidewalk": "no"},
            {"highway": "residential"},
            {"highway": "steps"},
        ):
            with self.subTest(tags=tags):
                props = self._normalized(tags)
                self.assertIn(props["width_source"], ("tagged", "unknown"))

    def test_an_untagged_width_is_unknown(self):
        props = self._normalized({"highway": "residential", "sidewalk": "both"})
        self.assertIsNone(props["width_m"])
        self.assertEqual(props["width_source"], "unknown")

    def test_the_narrowest_stated_sidewalk_width_is_taken(self):
        """The tightest pavement is what constrains a walk, so an average
        would flatter a street with one wide side and one unusable one."""
        props = self._normalized(
            {
                "highway": "residential",
                "sidewalk": "both",
                "sidewalk:left:width": "2.4",
                "sidewalk:right:width": "1.2",
            }
        )
        self.assertEqual(props["width_m"], 1.2)
        self.assertEqual(props["width_source"], "tagged")

    # --- other surface qualities ---

    def test_lit_is_tri_state(self):
        self.assertIs(self._normalized({"highway": "footway", "lit": "yes"})["lit"], True)
        self.assertIs(self._normalized({"highway": "footway", "lit": "no"})["lit"], False)
        self.assertIsNone(self._normalized({"highway": "footway"})["lit"])

    def test_a_percent_incline_is_read_as_a_number(self):
        self.assertEqual(
            self._normalized({"highway": "footway", "incline": "8%"})["incline_pct"], 8.0
        )
        self.assertEqual(
            self._normalized({"highway": "footway", "incline": "-5%"})["incline_pct"], 5.0
        )

    def test_a_direction_only_incline_states_no_number(self):
        """`incline=up` says a slope exists but not how steep. Turning that
        into a figure would be inventing one."""
        self.assertIsNone(
            self._normalized({"highway": "footway", "incline": "up"})["incline_pct"]
        )

    def test_length_is_measured(self):
        props = self._normalized({"highway": "footway"})
        self.assertIsNotNone(props["length_m"])
        self.assertGreater(props["length_m"], 0)


class MaxspeedParserTests(TestCase):
    """OSM records a speed limit in whatever the local law and local habit
    produce. Nothing downstream can compare those as strings, and nothing here
    may quietly assume one country's numbers."""

    def setUp(self):
        from connectors import osm_connector

        self.parse = osm_connector._maxspeed_kmh

    def test_a_bare_number_is_kilometres_per_hour(self):
        self.assertEqual(self.parse("30"), (30.0, "tagged"))
        self.assertEqual(self.parse(50), (50.0, "tagged"))

    def test_miles_per_hour_are_converted(self):
        self.assertEqual(self.parse("30 mph"), (48.3, "tagged"))
        self.assertEqual(self.parse("30mph"), (48.3, "tagged"))
        self.assertEqual(self.parse("20 MPH"), (32.2, "tagged"))

    def test_walk_is_a_named_speed_but_still_a_survey(self):
        kmh, source = self.parse("walk")
        self.assertEqual(kmh, 7.0)
        self.assertEqual(source, "tagged_walk")

    def test_unlimited_is_never_zero(self):
        """`maxspeed=none` is an unrestricted road. Reading it as 0 km/h would
        score an autobahn as the calmest street in the city."""
        kmh, source = self.parse("none")
        self.assertIsNone(kmh)
        self.assertEqual(source, "unlimited")

    def test_an_implicit_zone_is_never_resolved_to_a_number(self):
        """What `urban` means is a question of national law. A table of country
        defaults in core code is exactly the coupling this project forbids, so
        the zone is preserved and the number is left to the workspace."""
        for value in ("DE:urban", "NZ:urban", "GB:nsl_single", "FR:rural"):
            with self.subTest(value=value):
                kmh, source = self.parse(value)
                self.assertIsNone(kmh)
                self.assertEqual(source, "implicit")

    def test_no_country_is_privileged_over_another(self):
        """The German and the New Zealand zone must be treated identically —
        if one of them ever resolves to a number, this feature has a home city."""
        self.assertEqual(self.parse("DE:urban"), self.parse("NZ:urban"))

    def test_nonsense_is_unparsed_not_guessed(self):
        for value in ("fast", "signals", "-10", "0"):
            with self.subTest(value=value):
                kmh, source = self.parse(value)
                self.assertIsNone(kmh)
                self.assertEqual(source, "unparsed")

    def test_absence_is_unknown(self):
        for value in (None, "", "   "):
            with self.subTest(value=value):
                self.assertEqual(self.parse(value), (None, "unknown"))


class StreetsWithSpeedNormalizerTests(TestCase):
    """The speed layer had no normaliser at all, so `maxspeed` reached every
    consumer as a raw string."""

    def setUp(self):
        from connectors import osm_connector

        self.osm = osm_connector

    def _normalized(self, tags):
        feat = {
            "type": "Feature",
            "geometry": {
                "type": "LineString",
                "coordinates": [[12.37, 51.34], [12.3714, 51.34]],
            },
            "properties": dict(tags),
        }
        self.osm._normalize_streets_with_speed(feat)
        return feat["properties"]

    def test_it_exposes_a_comparable_number(self):
        props = self._normalized({"highway": "residential", "maxspeed": "30"})
        self.assertEqual(props["maxspeed_kmh"], 30.0)
        self.assertEqual(props["maxspeed_source"], "tagged")
        self.assertIsNone(props["maxspeed_zone"])
        self.assertEqual(props["maxspeed_raw"], "30")

    def test_an_mph_city_is_readable(self):
        props = self._normalized({"highway": "residential", "maxspeed": "20 mph"})
        self.assertEqual(props["maxspeed_kmh"], 32.2)
        self.assertEqual(props["maxspeed_source"], "tagged")

    def test_an_implicit_zone_keeps_its_zone_and_states_no_number(self):
        props = self._normalized({"highway": "residential", "maxspeed": "DE:urban"})
        self.assertIsNone(props["maxspeed_kmh"])
        self.assertEqual(props["maxspeed_source"], "implicit")
        self.assertEqual(props["maxspeed_zone"], "de:urban")

    def test_the_raw_value_always_survives(self):
        """Whatever we failed to parse, a human must still be able to see it."""
        props = self._normalized({"highway": "residential", "maxspeed": "at:urban"})
        self.assertEqual(props["maxspeed_raw"], "at:urban")

    def test_an_untagged_street_is_unknown_not_zero(self):
        props = self._normalized({"highway": "residential"})
        self.assertIsNone(props["maxspeed_kmh"])
        self.assertEqual(props["maxspeed_source"], "unknown")
        self.assertIsNone(props["maxspeed_raw"])

    def test_it_also_normalises_the_street_basics(self):
        props = self._normalized(
            {"highway": "Residential", "maxspeed": "30", "lanes": "2", "oneway": "yes"}
        )
        self.assertEqual(props["highway"], "residential")
        self.assertEqual(props["lanes"], 2)
        self.assertIs(props["oneway"], True)
        self.assertGreater(props["length_m"], 0)


class PedestrianCrossingTemplateTests(TestCase):
    """The crossings template asked Overpass for `out tags`, which prints ids
    and tags without node coordinates — so every crossing was dropped by the
    element converter and the layer stored nothing."""

    def test_the_template_asks_for_geometry(self):
        from connectors.osm_connector import OVERPASS_TEMPLATES

        tpl = OVERPASS_TEMPLATES["pedestrian_crossings"]
        self.assertIn("out geom", tpl)

    def test_a_crossing_node_survives_the_element_converter(self):
        from connectors.osm_connector import _osm_element_to_feature

        feat = _osm_element_to_feature(
            {
                "type": "node",
                "id": 1,
                "lat": 51.34,
                "lon": 12.37,
                "tags": {"highway": "crossing", "crossing": "traffic_signals"},
            }
        )
        self.assertIsNotNone(feat)
        self.assertEqual(feat["geometry"]["type"], "Point")

    def test_a_crossing_without_coordinates_is_dropped(self):
        """The failure mode the template fix exists to prevent — recorded so a
        future `out tags` cannot creep back in unnoticed."""
        from connectors.osm_connector import _osm_element_to_feature

        self.assertIsNone(
            _osm_element_to_feature(
                {"type": "node", "id": 1, "tags": {"highway": "crossing"}}
            )
        )


class PedestrianCrossingNormalizerTests(TestCase):
    """A crossing is three-state about its markings and its kerb for the same
    reason a footway is three-state about its existence."""

    def setUp(self):
        from connectors import osm_connector

        self.osm = osm_connector

    def _normalized(self, tags):
        feat = {
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [12.37, 51.34]},
            "properties": dict(tags),
        }
        self.osm._normalize_pedestrian_crossings(feat)
        return feat["properties"]

    def test_a_signalised_crossing(self):
        props = self._normalized({"highway": "crossing", "crossing": "traffic_signals"})
        self.assertEqual(props["crossing_kind"], "traffic_signals")
        self.assertIs(props["has_signals"], True)

    def test_the_current_signals_subkey_is_read(self):
        props = self._normalized({"highway": "crossing", "crossing:signals": "yes"})
        self.assertIs(props["has_signals"], True)
        self.assertEqual(props["crossing_kind"], "traffic_signals")

    def test_a_marked_crossing(self):
        props = self._normalized(
            {"highway": "crossing", "crossing": "marked", "crossing:markings": "zebra"}
        )
        self.assertEqual(props["crossing_kind"], "marked")
        self.assertIs(props["has_signals"], False)

    def test_an_unmarked_crossing_is_a_survey_not_a_gap(self):
        props = self._normalized({"highway": "crossing", "crossing:markings": "no"})
        self.assertEqual(props["crossing_kind"], "unmarked")

    def test_a_level_crossing(self):
        props = self._normalized({"railway": "level_crossing"})
        self.assertEqual(props["crossing_kind"], "level_crossing")

    def test_an_untagged_crossing_says_unknown(self):
        props = self._normalized({"highway": "crossing"})
        self.assertEqual(props["crossing_kind"], "unknown")
        self.assertIsNone(props["has_signals"])

    def test_tactile_paving_is_three_state(self):
        self.assertIs(
            self._normalized({"highway": "crossing", "tactile_paving": "yes"})[
                "tactile_paving"
            ],
            True,
        )
        self.assertIs(
            self._normalized({"highway": "crossing", "tactile_paving": "no"})[
                "tactile_paving"
            ],
            False,
        )
        self.assertIsNone(self._normalized({"highway": "crossing"})["tactile_paving"])

    def test_a_surface_marked_crossing_is_marked(self):
        """`crossing:markings=surface` is a crossing marked by a change of
        paving rather than paint. It is a marking, not the absence of one."""
        props = self._normalized({"highway": "crossing", "crossing:markings": "surface"})
        self.assertEqual(props["crossing_kind"], "marked")

    def test_signals_outrank_missing_paint(self):
        """A signalised crossing with no paint is still a signalised crossing."""
        props = self._normalized(
            {
                "highway": "crossing",
                "crossing": "traffic_signals",
                "crossing:markings": "no",
            }
        )
        self.assertEqual(props["crossing_kind"], "traffic_signals")

    def test_a_kerb_value_we_do_not_recognise_is_not_invented(self):
        self.assertEqual(
            self._normalized({"highway": "crossing", "kerb": "flush"})["kerb"], "flush"
        )
        self.assertIsNone(
            self._normalized({"highway": "crossing", "kerb": "rolled"})["kerb"]
        )


class ObstacleAffectsTests(TestCase):
    """`affects="walking"` has been a documented value since the area-targets
    doc was written, but nothing ever emitted it."""

    def setUp(self):
        from connectors import osm_connector

        self.osm = osm_connector

    def _normalized(self, tags):
        feat = {
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [12.37, 51.34]},
            "properties": dict(tags),
        }
        self.osm._normalize_obstacles(feat)
        return feat["properties"]

    def test_a_step_over_barrier_affects_walking(self):
        for barrier in ("kissing_gate", "stile"):
            with self.subTest(barrier=barrier):
                props = self._normalized({"barrier": barrier})
                self.assertEqual(props["obstacle_type"], "barrier")
                self.assertEqual(props["affects"], "walking")

    def test_an_ordinary_barrier_still_affects_both(self):
        props = self._normalized({"barrier": "bollard"})
        self.assertEqual(props["affects"], "both")

    def test_tram_tracks_are_still_a_cycling_problem(self):
        self.assertEqual(self._normalized({"railway": "tram"})["affects"], "cycling")

    def test_affects_never_leaves_its_documented_domain(self):
        for tags in (
            {"barrier": "stile"},
            {"barrier": "bollard"},
            {"railway": "tram"},
            {"highway": "construction"},
            {"bridge": "yes"},
            {},
        ):
            with self.subTest(tags=tags):
                self.assertIn(
                    self._normalized(tags)["affects"], ("cycling", "walking", "both")
                )
