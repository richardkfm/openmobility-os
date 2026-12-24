"""Regression tests for the whole-repository code review findings."""

import io
import zipfile
from decimal import Decimal
from unittest import mock

from django.contrib.gis.geos import Point, Polygon
from django.test import Client, TestCase, override_settings

from connectors.base import FetchResult
from connectors.gtfs_connector import GTFSConnector
from connectors.manual_connector import ManualConnector
from datasets.models import DataSource, NormalizedFeatureSet
from datasets.views import _run_sync
from goals.indicators import compute_baseline
from goals.models import WorkspaceGoal
from maps.views import _parse_int_range
from measures.engine import run_engine
from measures.models import Measure
from workspaces.models import Workspace

TOKEN = "t0ken-for-tests"


def crash(year=2023, severity="serious"):
    props = {"severity": severity, "involved_modes": ["cyclist"]}
    if year:
        props["year"] = year
    return {
        "type": "Feature",
        "geometry": {"type": "Point", "coordinates": [5.12, 52.09]},
        "properties": props,
    }


def line(coords, **props):
    return {
        "type": "Feature",
        "geometry": {"type": "LineString", "coordinates": coords},
        "properties": props,
    }


@override_settings(ADMIN_TOKEN=TOKEN)
class Base(TestCase):
    def setUp(self):
        from django.core.cache import cache

        cache.clear()
        self.ws = Workspace.objects.create(
            slug="rev", name="Rev", population=100_000,
            center=Point(5.12, 52.09, srid=4326),
            bounds=Polygon.from_bbox((5.0, 52.0, 5.2, 52.2)),
        )
        self.admin = Client(HTTP_AUTHORIZATION=f"Bearer {TOKEN}")

    def layer(self, kind, features, name="s", **kwargs):
        source = DataSource.objects.create(
            workspace=self.ws, name=name, source_type="manual", layer_kind=kind, **kwargs
        )
        NormalizedFeatureSet.objects.create(
            source=source, workspace=self.ws, layer_kind=kind,
            feature_collection={"type": "FeatureCollection", "features": features},
            record_count=len(features),
        )
        return source

    def kpis(self):
        return self.client.get("/api/v1/workspaces/rev/").json()["accident_kpis"]


class LayerSelectionTests(Base):
    def test_accident_years_add_up(self):
        for year in (2021, 2022, 2023):
            self.layer("accidents", [crash(year)] * 100, str(year))
        self.assertEqual(self.kpis()["record_count"], 300)
        self.assertEqual(self.kpis()["year_range"], [2021, 2023])
        run_engine(self.ws)
        measure = Measure.objects.get(slug="accident-hotspot-review")
        self.assertEqual(measure.evidence["accident_count"], 300)

    def test_disabled_source_is_ignored(self):
        self.layer("accidents", [crash()] * 10, is_enabled=False)
        self.assertEqual(self.kpis(), {})
        self.assertEqual(run_engine(self.ws).generated, 0)

    def test_demo_records_never_mix_with_real_ones(self):
        self.layer("accidents", [crash()] * 10, "demo", provenance="illustrative_demo")
        self.assertTrue(self.kpis()["is_demo"])
        self.assertContains(self.client.get("/en/rev/"), "These accidents are invented")
        self.layer("accidents", [crash()] * 7, "real")
        self.assertEqual(self.kpis()["record_count"], 7)
        self.assertFalse(self.kpis()["is_demo"])

    def test_same_stops_from_two_sources_count_once(self):
        stop = {"type": "Feature", "geometry": None, "properties": {}}
        self.layer("transit_stops", [], "empty osm")
        self.layer("transit_stops", [stop] * 8, "gtfs")
        kpis = self.client.get("/api/v1/workspaces/rev/").json()["transit_kpis"]
        self.assertEqual(kpis["stop_count"], 8)

    def test_accidents_without_year_do_not_crash_pages(self):
        self.layer("accidents", [crash(year=None)] * 10)
        for url in ("/rev/", "/rev/data/", "/api/v1/workspaces/rev/"):
            self.assertEqual(self.client.get(url).status_code, 200)


class NumberTests(Base):
    def test_crash_free_years_lower_the_yearly_rate(self):
        value, meta = compute_baseline(
            "cyclist_fatal_serious", {"accidents": [crash(2023)]},
            dataset_years={2021, 2022, 2023},
        )
        self.assertEqual((value, meta["years_counted"]), (0.33, 3))

    def test_missed_stay_below_goal_is_not_met(self):
        goal = WorkspaceGoal(
            workspace=self.ws, code="car", unit="%", direction="decrease",
            target_value=Decimal(30), current_value=Decimal(40),
        )
        self.assertFalse(goal.is_met)
        self.assertEqual(goal.gap, 10)
        self.assertEqual(goal.gauge, {"current": 40.0, "target": 30.0})
        goal.current_value = Decimal(30)
        self.assertTrue(goal.is_met)
        self.assertIsNone(goal.gap)

    def test_zero_target_with_deaths_is_not_met(self):
        goal = WorkspaceGoal(
            workspace=self.ws, code="vz", direction="decrease",
            target_value=Decimal(0), current_value=Decimal(8),
        )
        self.assertFalse(goal.is_met)
        self.assertEqual(goal.gauge["target"], 0.0)
        goal.current_value = None
        self.assertIsNone(goal.is_met)

    def test_bar_width_is_valid_css_in_german(self):
        WorkspaceGoal.objects.create(
            workspace=self.ws, code="m", title_de="x", target_value=73, current_value=60.4, unit="%"
        )
        html = self.client.get("/rev/", headers={"accept-language": "de"}).content.decode()
        self.assertIn("left: 60.4%", html)

    def test_served_main_street_is_not_reported_as_lacking(self):
        served = line([[5.12, 52.09], [5.13, 52.09]], highway="primary", maxspeed="50")
        crossed = line([[5.12, 52.10], [5.13, 52.10]], highway="primary", maxspeed="50")
        self.layer("streets_with_speed", [served, crossed])
        self.layer("bike_network", [
            line([[5.12, 52.09005], [5.13, 52.09005]]),
            line([[5.12, 52.099], [5.12, 52.101]]),
        ])
        run_engine(self.ws)
        evidence = Measure.objects.get(slug="protected-bike-lanes-main-corridors").evidence
        self.assertEqual(evidence["main_street_count"], 2)
        self.assertEqual(evidence["uncovered_main_street_count"], 1)

    def test_gtfs_headway_uses_one_day_and_workspace_bounds(self):
        trips, times = "trip_id,route_id,service_id\n", "trip_id,stop_id,arrival_time\n"
        for service in ("WD", "SA", "SU"):
            for i in range(16):
                trips += f"{service}{i},R,{service}\n"
                times += f"{service}{i},S1,{6 + i:02d}:00:00\n"
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr(
                "stops.txt",
                "stop_id,stop_name,stop_lat,stop_lon\nS1,In,52.09,5.12\nS2,Out,53.2,6.5\n",
            )
            archive.writestr("routes.txt", "route_id,route_type\nR,3\n")
            archive.writestr(
                "calendar.txt",
                "service_id,monday,tuesday,wednesday,thursday,friday,saturday,sunday,"
                "start_date,end_date\n"
                "WD,1,1,1,1,1,0,0,20260101,20261231\n"
                "SA,0,0,0,0,0,1,0,20260101,20261231\n"
                "SU,0,0,0,0,0,0,1,20260101,20261231\n",
            )
            archive.writestr("trips.txt", trips)
            archive.writestr("stop_times.txt", times)
        with mock.patch.object(
            GTFSConnector, "_fetch_archive", return_value=zipfile.ZipFile(buffer)
        ):
            result = GTFSConnector().fetch(
                {"url": "x", "layer": "transit_stops"}, workspace=self.ws
            )
        self.assertEqual(result.record_count, 1)
        props = result.feature_collection["features"][0]["properties"]
        self.assertEqual((props["daily_trips"], props["avg_headway_min"]), (16, 60.0))


class SecurityTests(Base):
    def test_config_and_errors_are_admin_only(self):
        source = DataSource.objects.create(
            workspace=self.ws, name="x", source_type="rest", layer_kind="custom",
            config={"headers": {"Authorization": "S3CR3T"}}, error_message="401 key=QK3Y",
        )
        for url in (f"/rev/data/{source.pk}/", "/rev/data/"):
            html = self.client.get(url).content.decode()
            self.assertNotIn("S3CR3T", html)
            self.assertNotIn("QK3Y", html)
        self.assertIn("S3CR3T", self.admin.get(f"/rev/data/{source.pk}/").content.decode())

    def test_visitor_cannot_choose_the_catalogue_url(self):
        with mock.patch("connectors.mobilithek_catalog.requests.get") as get:
            get.side_effect = OSError("stop")
            self.client.get("/rev/data/catalog/mobilithek/?catalog_url=http://10.0.0.1/")
            self.assertNotIn("10.0.0.1", get.call_args.args[0])

    def test_login_ignores_foreign_next_and_token_rotation_ends_session(self):
        response = self.client.post(
            "/workspaces/admin-login/?next=https://evil.example/", {"token": TOKEN}
        )
        self.assertEqual(response["Location"], "/")
        self.assertEqual(self.client.get("/rev/admin/export/").status_code, 200)
        with override_settings(ADMIN_TOKEN="rotated"):
            self.assertEqual(self.client.get("/rev/admin/export/").status_code, 403)


class BadInputTests(Base):
    def test_unusable_query_values(self):
        url = "/api/v1/workspaces/rev/accident-density/?years=abc"
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertEqual(_parse_int_range("0-999999999999", 0, 23), set(range(24)))
        self.assertEqual(
            self.admin.get("/workspaces/admin/compare/?workspace_a=x&workspace_b=1").status_code,
            200,
        )

    def test_non_latin_and_reserved_names(self):
        response = self.admin.post("/workspaces/new/create/", {"name": "東京"})
        self.assertEqual(response["Location"], "/workspace/data/")
        self.admin.post("/workspaces/new/create/", {"name": "About"})
        self.assertFalse(Workspace.objects.filter(slug="about").exists())

    def test_config_must_be_an_object(self):
        response = self.admin.post(
            "/rev/data/add/",
            {"source_type": "rest", "layer_kind": "custom", "config": "[1]"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(self.ws.data_sources.exists())

    def test_unstorable_payload_keeps_previous_data(self):
        source = self.layer("custom", [crash()] * 3)
        bad = {"type": "FeatureCollection", "features": [{"n": "a\x00b"}]}
        with mock.patch.object(
            ManualConnector, "fetch", return_value=FetchResult(bad, 1)
        ), mock.patch.object(ManualConnector, "validate_config", return_value=[]):
            success, _message = _run_sync(source)
        source.refresh_from_db()
        self.assertFalse(success)
        self.assertEqual(source.status, "error")
        self.assertEqual(source.normalized.record_count, 3)
