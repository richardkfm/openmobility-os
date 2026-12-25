"""Tests for workspace management commands.

Covers the `seed_unfallatlas` command end-to-end without hitting the network.
"""

from __future__ import annotations

import json
import re
import tempfile
from io import StringIO
from pathlib import Path
from unittest import mock

from django.contrib.gis.geos import Point, Polygon
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import translation

from datasets.models import DataSource, NormalizedFeatureSet
from workspaces.management.commands.seed_unfallatlas import (
    _disable_demo_accidents,
    _parse_years,
)
from workspaces.models import FocusArea, Workspace


class ParseYearsTests(TestCase):
    def test_single_year(self):
        self.assertEqual(_parse_years("2024"), [2024])

    def test_comma_list(self):
        self.assertEqual(_parse_years("2021,2023,2024"), [2021, 2023, 2024])

    def test_range(self):
        self.assertEqual(_parse_years("2021-2024"), [2021, 2022, 2023, 2024])

    def test_descending_range_normalized(self):
        self.assertEqual(_parse_years("2024-2021"), [2021, 2022, 2023, 2024])

    def test_dedup_and_sort(self):
        self.assertEqual(_parse_years("2024,2021,2024"), [2021, 2024])

    def test_blank_returns_empty(self):
        self.assertEqual(_parse_years(""), [])
        self.assertEqual(_parse_years("   "), [])

    def test_invalid_returns_empty(self):
        self.assertEqual(_parse_years("not-years"), [])
        self.assertEqual(_parse_years("2021,abc"), [])


class SeedDemoProvenanceTests(TestCase):
    """`seed_demo` reads the per-source `provenance:` key from the YAML configs
    so demo placeholder layers are honestly flagged. Run offline (--no-network)
    so only the manual demo sources are synced."""

    def test_utrecht_demo_accidents_flagged_illustrative(self):
        out = StringIO()
        call_command("seed_demo", only="utrecht", no_network=True, stdout=out, stderr=StringIO())
        ws = Workspace.objects.get(slug="utrecht")
        accidents = ws.data_sources.get(layer_kind=DataSource.LayerKind.ACCIDENTS, source_type="manual")
        self.assertEqual(accidents.provenance, DataSource.Provenance.ILLUSTRATIVE_DEMO)
        # Live OSM sources keep the default live provenance.
        bike = ws.data_sources.filter(layer_kind=DataSource.LayerKind.BIKE_NETWORK).first()
        self.assertIsNotNone(bike)
        self.assertEqual(bike.provenance, DataSource.Provenance.LIVE)


class DisableDemoAccidentsTests(TestCase):
    def setUp(self):
        self.ws = Workspace.objects.create(
            slug="testtown",
            name="Test Town",
            country_code="DE",
            language_code="de",
            timezone="Europe/Berlin",
            bounds=Polygon.from_bbox((12.0, 51.0, 13.0, 52.0)),
        )

    def _accident_source(self, name, source_type=DataSource.SourceType.MANUAL, attribution=""):
        return DataSource.objects.create(
            workspace=self.ws,
            name=name,
            source_type=source_type,
            layer_kind=DataSource.LayerKind.ACCIDENTS,
            attribution=attribution,
        )

    def test_only_demo_named_manual_accident_sources_are_removed(self):
        keeper_curated = self._accident_source("Manuelle Zusatzdaten Bürgermeldung")
        keeper_unfallat = self._accident_source(
            "Unfallatlas 2024", source_type="unfallat"
        )
        target_demo_de = self._accident_source("Beispiel — Unfälle (Demo)")
        target_demo_en = self._accident_source("Example accidents")
        target_attr = self._accident_source(
            "Crowd-curated points", attribution="Illustrative demo data only"
        )

        removed = _disable_demo_accidents(self.ws)
        self.assertEqual(removed, 3)

        remaining = set(self.ws.data_sources.values_list("name", flat=True))
        self.assertIn(keeper_curated.name, remaining)
        self.assertIn(keeper_unfallat.name, remaining)
        self.assertNotIn(target_demo_de.name, remaining)
        self.assertNotIn(target_demo_en.name, remaining)
        self.assertNotIn(target_attr.name, remaining)


class SeedUnfallatlasCommandTests(TestCase):
    def setUp(self):
        self.ws = Workspace.objects.create(
            slug="leipzig",
            name="Leipzig",
            country_code="DE",
            language_code="de",
            timezone="Europe/Berlin",
            bounds=Polygon.from_bbox((12.295, 51.236, 12.549, 51.443)),
        )

    def _call(self, **kwargs):
        out = StringIO()
        err = StringIO()
        call_command("seed_unfallatlas", stdout=out, stderr=err, **kwargs)
        return out.getvalue() + err.getvalue()

    def test_missing_workspace_raises_command_error(self):
        with self.assertRaises(CommandError) as ctx:
            self._call(workspace="ghost", years="2024", **{"no_sync": True})
        self.assertIn("not found", str(ctx.exception))

    def test_workspace_without_bounds_raises(self):
        ws = Workspace.objects.create(
            slug="boundsless",
            name="No Bounds",
            country_code="DE",
            language_code="de",
            timezone="Europe/Berlin",
        )
        with self.assertRaises(CommandError) as ctx:
            self._call(workspace=ws.slug, years="2024", **{"no_sync": True})
        self.assertIn("bounding box", str(ctx.exception))

    def test_url_pattern_path_creates_one_source_per_year(self):
        self._call(
            workspace="leipzig",
            years="2023-2024",
            url_pattern="https://example.org/u/{year}.csv",
            **{"no_sync": True},
        )
        sources = list(
            self.ws.data_sources.filter(source_type="unfallat").order_by("name")
        )
        self.assertEqual([s.name for s in sources], ["Unfallatlas 2023", "Unfallatlas 2024"])
        self.assertEqual(sources[0].config["url"], "https://example.org/u/2023.csv")
        self.assertEqual(sources[1].config["url"], "https://example.org/u/2024.csv")
        self.assertEqual(sources[0].config["encoding"], "utf-8")
        self.assertTrue(sources[0].config["clip_to_workspace"])
        self.assertEqual(sources[0].layer_kind, DataSource.LayerKind.ACCIDENTS)
        self.assertEqual(sources[0].license, "dl-de/by-2-0")

    def test_url_pattern_requires_year_placeholder(self):
        with self.assertRaises(CommandError):
            self._call(
                workspace="leipzig",
                years="2024",
                url_pattern="https://example.org/static.csv",
                **{"no_sync": True},
            )

    def test_demo_accidents_replaced_by_default(self):
        DataSource.objects.create(
            workspace=self.ws,
            name="Beispiel — Unfälle (Demo-Daten 2021–2025)",
            source_type=DataSource.SourceType.MANUAL,
            layer_kind=DataSource.LayerKind.ACCIDENTS,
            attribution="Illustrative demo data only",
        )
        self.assertEqual(self.ws.data_sources.count(), 1)
        self._call(
            workspace="leipzig",
            years="2024",
            url_pattern="https://example.org/u/{year}.csv",
            **{"no_sync": True},
        )
        names = list(self.ws.data_sources.values_list("name", flat=True))
        self.assertEqual(names, ["Unfallatlas 2024"])

    def test_keep_demo_flag_preserves_existing_demo(self):
        DataSource.objects.create(
            workspace=self.ws,
            name="Beispiel — Unfälle (Demo-Daten 2021–2025)",
            source_type=DataSource.SourceType.MANUAL,
            layer_kind=DataSource.LayerKind.ACCIDENTS,
            attribution="Illustrative demo data only",
        )
        self._call(
            workspace="leipzig",
            years="2024",
            url_pattern="https://example.org/u/{year}.csv",
            replace_demo=False,
            **{"no_sync": True},
        )
        names = sorted(self.ws.data_sources.values_list("name", flat=True))
        self.assertEqual(
            names,
            ["Beispiel — Unfälle (Demo-Daten 2021–2025)", "Unfallatlas 2024"],
        )

    def test_idempotent_run(self):
        kwargs = {
            "workspace": "leipzig",
            "years": "2024",
            "url_pattern": "https://example.org/u/{year}.csv",
            "no_sync": True,
        }
        self._call(**kwargs)
        self._call(**kwargs)
        self.assertEqual(
            self.ws.data_sources.filter(source_type="unfallat").count(), 1
        )

    @mock.patch("workspaces.management.commands.seed_unfallatlas._run_sync")
    def test_sync_runs_unless_no_sync(self, mock_sync):
        mock_sync.return_value = (True, "Synced 1234 records.")
        self._call(
            workspace="leipzig",
            years="2024",
            url_pattern="https://example.org/u/{year}.csv",
        )
        self.assertEqual(mock_sync.call_count, 1)
        synced_source = mock_sync.call_args.args[0]
        self.assertEqual(synced_source.name, "Unfallatlas 2024")

    def test_yaml_config_path_with_missing_year_raises(self):
        # No url-pattern, no per-workspace YAML, default config has empty sources →
        # all years are missing.
        with self.assertRaises(CommandError) as ctx:
            self._call(workspace="leipzig", years="2024", **{"no_sync": True})
        self.assertIn("No URL configured", str(ctx.exception))


@override_settings()
class SeedUnfallatlasYamlConfigTests(TestCase):
    """Exercises the YAML config-loading branch with a tmp config dir."""

    def setUp(self):
        self.ws = Workspace.objects.create(
            slug="leipzig",
            name="Leipzig",
            country_code="DE",
            language_code="de",
            timezone="Europe/Berlin",
            bounds=Polygon.from_bbox((12.295, 51.236, 12.549, 51.443)),
        )

    def test_yaml_config_loads_year_urls(self):
        from django.conf import settings
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            (tmp_path / "config").mkdir()
            (tmp_path / "config" / "unfallatlas.yaml").write_text(
                "default_encoding: latin-1\n"
                "sources:\n"
                "  2023:\n"
                "    url: https://example.org/2023.csv\n"
                "  2024:\n"
                "    url: https://example.org/2024.csv\n"
                "    encoding: utf-8\n"
            )
            with override_settings(REPO_ROOT=tmp_path):
                # Sanity-check: settings.REPO_ROOT got swapped.
                self.assertEqual(settings.REPO_ROOT, tmp_path)
                out = StringIO()
                call_command(
                    "seed_unfallatlas",
                    workspace="leipzig",
                    years="2023,2024",
                    no_sync=True,
                    stdout=out,
                )
        sources = {
            s.name: s
            for s in self.ws.data_sources.filter(source_type="unfallat")
        }
        self.assertEqual(set(sources), {"Unfallatlas 2023", "Unfallatlas 2024"})
        self.assertEqual(sources["Unfallatlas 2023"].config["encoding"], "latin-1")
        self.assertEqual(sources["Unfallatlas 2024"].config["encoding"], "utf-8")


# A trimmed-down sample of a Nominatim ``jsonv2`` response for "Lyon, France".
# boundingbox is [south, north, west, east] as strings, per the Nominatim API.
_NOMINATIM_LYON = [
    {
        "lat": "45.7578137",
        "lon": "4.8320114",
        "name": "Lyon",
        "display_name": "Lyon, Métropole de Lyon, France",
        "boundingbox": ["45.7073666", "45.8082628", "4.7718134", "4.8983774"],
        "address": {"city": "Lyon", "country": "France", "country_code": "fr"},
    }
]


class GeocodePlaceTests(TestCase):
    """Unit tests for the Nominatim parsing helper (no network)."""

    def _patch(self, payload, status=200):
        resp = mock.Mock()
        resp.json.return_value = payload
        resp.raise_for_status.return_value = None
        return mock.patch("workspaces.geocoding.requests.get", return_value=resp)

    def test_parses_bbox_and_center(self):
        from workspaces.geocoding import geocode_place

        with self._patch(_NOMINATIM_LYON):
            results = geocode_place("Lyon")

        self.assertEqual(len(results), 1)
        r = results[0]
        self.assertEqual(r.name, "Lyon")
        self.assertEqual(r.country_code, "FR")
        # bbox is (west, south, east, north)
        self.assertEqual(r.bbox, (4.7718134, 45.7073666, 4.8983774, 45.8082628))
        self.assertEqual(r.center, (4.8320114, 45.7578137))

    def test_as_dict_shape(self):
        from workspaces.geocoding import geocode_place

        with self._patch(_NOMINATIM_LYON):
            d = geocode_place("Lyon")[0].as_dict()

        self.assertEqual(d["country_code"], "FR")
        self.assertEqual(d["bbox"]["minx"], 4.7718134)
        self.assertEqual(d["bbox"]["maxy"], 45.8082628)
        self.assertEqual(d["center"]["lat"], 45.7578137)

    def test_blank_query_skips_request(self):
        from workspaces.geocoding import geocode_place

        with mock.patch("workspaces.geocoding.requests.get") as get:
            self.assertEqual(geocode_place("   "), [])
            get.assert_not_called()

    def test_unparseable_records_are_dropped(self):
        from workspaces.geocoding import geocode_place

        bad = [{"display_name": "no coords here"}]
        with self._patch(bad):
            self.assertEqual(geocode_place("nowhere"), [])

    def test_network_error_raises_geocoding_error(self):
        import requests as _requests

        from workspaces.geocoding import GeocodingError, geocode_place

        with mock.patch(
            "workspaces.geocoding.requests.get",
            side_effect=_requests.RequestException("boom"),
        ):
            with self.assertRaises(GeocodingError):
                geocode_place("Lyon")


@override_settings(ADMIN_TOKEN="test-token")
class WizardGeocodeViewTests(TestCase):
    """The geocode endpoint used by the new-workspace wizard."""

    def _auth(self):
        return {"HTTP_AUTHORIZATION": "Bearer test-token"}

    def test_requires_admin(self):
        resp = self.client.get(reverse("workspace_geocode"), {"q": "Lyon"})
        self.assertEqual(resp.status_code, 403)

    def test_returns_results_as_json(self):
        resp_obj = mock.Mock()
        resp_obj.json.return_value = _NOMINATIM_LYON
        resp_obj.raise_for_status.return_value = None
        with mock.patch("workspaces.geocoding.requests.get", return_value=resp_obj):
            resp = self.client.get(reverse("workspace_geocode"), {"q": "Lyon"}, **self._auth())

        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(len(data["results"]), 1)
        self.assertEqual(data["results"][0]["country_code"], "FR")
        self.assertEqual(data["results"][0]["bbox"]["minx"], 4.7718134)

    def test_blank_query_returns_empty(self):
        resp = self.client.get(reverse("workspace_geocode"), {"q": ""}, **self._auth())
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json(), {"results": []})

    def test_geocoder_failure_returns_502(self):
        import requests as _requests

        with mock.patch(
            "workspaces.geocoding.requests.get",
            side_effect=_requests.RequestException("down"),
        ):
            resp = self.client.get(reverse("workspace_geocode"), {"q": "Lyon"}, **self._auth())

        self.assertEqual(resp.status_code, 502)
        self.assertIn("error", resp.json())


class FocusAreaViewTests(TestCase):
    """Write actions are token-protected; reads are public; workspaces isolate."""

    def setUp(self):
        from django.contrib.gis.geos import MultiPolygon, Polygon

        self.ws = Workspace.objects.create(
            slug="alpha", name="Alpha", center=Point(0.01, 0.01, srid=4326)
        )
        self.other = Workspace.objects.create(slug="beta", name="Beta")
        self.area = FocusArea.objects.create(
            workspace=self.ws,
            slug="core",
            name="Core",
            geometry=MultiPolygon(Polygon.from_bbox((0, 0, 0.02, 0.02)), srid=4326),
        )

    def test_area_list_is_public(self):
        response = self.client.get(f"/{self.ws.slug}/areas/")
        self.assertEqual(response.status_code, 200)

    def test_area_detail_is_public(self):
        response = self.client.get(f"/{self.ws.slug}/areas/{self.area.slug}/")
        self.assertEqual(response.status_code, 200)

    def test_german_plan_page_shows_no_internal_or_english_text(self):
        from goals.models import AreaTarget
        from measures.models import AreaPlan, AreaPlanItem, Measure

        target = AreaTarget.objects.create(
            workspace=self.ws, focus_area=self.area, code="primary",
            indicator="cyclist_accidents_all", target_mode="absolute", target_value=1,
        )
        plan = AreaPlan.objects.create(
            workspace=self.ws, area_target=target,
            space_budget={"note": "Parking-space counts are estimates"},
            assumptions={"overlap_rule": "one primary intervention per segment"},
            projection={"residual_absolute": 6.25, "meets_target": False},
        )
        AreaPlanItem.objects.create(
            plan=plan, rank=1, intervention="speed_limit_30",
            obstacles=[{"obstacle_type": "tram_track"}, {"obstacle_type": "bridge"}],
            measure=Measure.objects.create(
                workspace=self.ws, slug="m", title_de="Tempo 30", category="speed"
            ),
        )
        with translation.override("de"):
            page = self.client.get(f"/{self.ws.slug}/areas/{self.area.slug}/").content.decode()
        self.assertIn("Straßenbahngleis, Brücke", page)
        self.assertIn("Die Zahl der Stellplätze ist geschätzt", page)
        self.assertIn("Eine Hauptmaßnahme je Abschnitt", page)
        # The unit already says "per year".
        self.assertIn("rund 6,25 Unfälle / Jahr zu erwarten", " ".join(page.split()))
        for text in ("Parking-space", "one primary intervention", "speed_limit_30", "tram_track"):
            self.assertNotIn(text, page)

    def test_area_of_another_workspace_is_not_reachable(self):
        """Cross-workspace leakage is a bug, not a convenience."""
        response = self.client.get(f"/{self.other.slug}/areas/{self.area.slug}/")
        self.assertEqual(response.status_code, 404)

    @override_settings(ADMIN_TOKEN="test-token")
    def test_create_requires_the_admin_token(self):
        response = self.client.post(f"/{self.ws.slug}/areas/create/", {})
        self.assertEqual(response.status_code, 403)

    @override_settings(ADMIN_TOKEN="test-token")
    def test_generate_requires_the_admin_token(self):
        response = self.client.post(
            f"/{self.ws.slug}/areas/{self.area.slug}/generate/"
        )
        self.assertEqual(response.status_code, 403)

    @override_settings(ADMIN_TOKEN="test-token")
    def test_delete_requires_the_admin_token(self):
        response = self.client.post(f"/{self.ws.slug}/areas/{self.area.slug}/delete/")
        self.assertEqual(response.status_code, 403)
        self.assertTrue(FocusArea.objects.filter(pk=self.area.pk).exists())

    @override_settings(ADMIN_TOKEN="test-token")
    def test_admin_can_create_an_area_with_a_vision_zero_target(self):
        polygon = json.dumps(
            {
                "type": "Polygon",
                "coordinates": [
                    [[0, 0], [0.02, 0], [0.02, 0.02], [0, 0.02], [0, 0]]
                ],
            }
        )
        response = self.client.post(
            f"/{self.ws.slug}/areas/create/",
            {
                "name": "Ring Road",
                "geometry": polygon,
                "indicator": "cyclist_fatal_serious",
                "deadline_year": "2030",
            },
            HTTP_AUTHORIZATION="Bearer test-token",
        )
        self.assertEqual(response.status_code, 302)
        area = FocusArea.objects.get(workspace=self.ws, slug="ring-road")
        target = area.current_target
        self.assertEqual(target.target_value, 0)
        self.assertEqual(target.target_mode, "zero")


@override_settings(
    STORAGES={
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    }
)
class MapTileSettingsTests(TestCase):
    """The map page hands tile URLs to MapLibre exactly as configured."""

    def setUp(self):
        self.ws = Workspace.objects.create(
            slug="tiles", name="Tiles", center=Point(0.01, 0.01, srid=4326)
        )

    def _script_constant(self, response, name):
        """The value of a `const NAME = "...";` string in the map script."""
        match = re.search(rf'const {name} = "(.*?)";', response.content.decode())
        self.assertIsNotNone(match, name)
        # escapejs output (\uXXXX escapes) is also a valid JSON string body.
        return json.loads(f'"{match.group(1)}"')

    @override_settings(
        MAP_TILE_URL="https://tiles.example.test/{z}/{x}/{y}.png?key=abc&lang=de",
        MAP_TILE_URL_DARK="",
    )
    def test_query_string_survives_into_the_map_script(self):
        # HTML escaping would hand MapLibre "&amp;lang=de" and break the key.
        response = self.client.get(reverse("workspace_map", kwargs={"workspace_slug": "tiles"}))
        self.assertEqual(
            self._script_constant(response, "MAP_TILE_URL"),
            "https://tiles.example.test/{z}/{x}/{y}.png?key=abc&lang=de",
        )
        self.assertEqual(self._script_constant(response, "MAP_TILE_URL_DARK"), "")

    @override_settings(
        MAP_DARK_STYLE="vector",
        MAP_VECTOR_STYLE_URL_DARK="https://styles.example.test/dark?key=abc&v=2",
        MAP_LIGHT_STYLE="raster",
    )
    def test_basemap_styles_reach_the_map_script(self):
        response = self.client.get(reverse("workspace_map", kwargs={"workspace_slug": "tiles"}))
        self.assertEqual(self._script_constant(response, "MAP_DARK_STYLE"), "vector")
        self.assertEqual(self._script_constant(response, "MAP_LIGHT_STYLE"), "raster")
        self.assertEqual(
            self._script_constant(response, "MAP_VECTOR_STYLE_URL_DARK"),
            "https://styles.example.test/dark?key=abc&v=2",
        )


class FocusAreaApiTests(TestCase):
    def setUp(self):
        from django.contrib.gis.geos import MultiPolygon, Polygon

        self.ws = Workspace.objects.create(slug="alpha", name="Alpha")
        self.area = FocusArea.objects.create(
            workspace=self.ws,
            slug="core",
            name="Core",
            geometry=MultiPolygon(Polygon.from_bbox((0, 0, 0.02, 0.02)), srid=4326),
        )

    def test_focus_areas_endpoint_returns_geojson(self):
        response = self.client.get(f"/api/v1/workspaces/{self.ws.slug}/focus-areas/")
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["type"], "FeatureCollection")
        self.assertEqual(payload["features"][0]["properties"]["slug"], "core")

    def test_plan_endpoint_without_a_plan_explains_itself(self):
        response = self.client.get(
            f"/api/v1/workspaces/{self.ws.slug}/focus-areas/{self.area.slug}/plan/"
        )
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertIsNone(payload["plan"])
        self.assertIn("message", payload)

    def test_plan_endpoint_404s_for_an_unknown_area(self):
        response = self.client.get(
            f"/api/v1/workspaces/{self.ws.slug}/focus-areas/nope/plan/"
        )
        self.assertEqual(response.status_code, 404)


class SeedDemoOverpassResyncTests(TestCase):
    """`seed_demo` must not re-fetch an Overpass layer it has already stored.

    This command runs on every container start, so the cost of getting it wrong
    is not theoretical: the restart spends minutes on network calls before the
    web server can bind — the site is down for that whole window — and the
    repeated requests draw 429s and 504s from a shared public API, emptying
    layers that had synced perfectly well the first time.

    The config is written to a temporary REPO_ROOT rather than read from
    `config/workspaces/`, so the test states its own fixture and stays true if
    the shipped demo workspaces change. No network: `_run_sync` is patched.
    """

    CONFIG = """
slug: testville
name: Testville
data_sources:
  - name: Streets
    source_type: osm_overpass
    layer_kind: streets
    config:
      template: streets
"""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        workspaces_dir = self.root / "config" / "workspaces"
        workspaces_dir.mkdir(parents=True)
        (workspaces_dir / "testville.yaml").write_text(self.CONFIG)

    @staticmethod
    def _fake_sync(source, records=7):
        """Stand in for a successful Overpass fetch, storing what it 'found'."""
        NormalizedFeatureSet.objects.update_or_create(
            source=source,
            defaults={
                "workspace": source.workspace,
                "layer_kind": source.layer_kind,
                "feature_collection": {"type": "FeatureCollection", "features": []},
                "record_count": records,
            },
        )
        return True, f"{records} records"

    def _seed(self, **options):
        out = StringIO()
        with override_settings(REPO_ROOT=self.root):
            with mock.patch(
                "workspaces.management.commands.seed_demo._run_sync",
                side_effect=self._fake_sync,
            ) as sync:
                call_command("seed_demo", stdout=out, **options)
        return sync, out.getvalue()

    def test_first_seed_fetches_the_source(self):
        sync, _ = self._seed()
        self.assertEqual(sync.call_count, 1)
        self.assertEqual(NormalizedFeatureSet.objects.get().record_count, 7)

    def test_second_seed_leaves_a_stored_layer_alone(self):
        self._seed()
        sync, output = self._seed()
        self.assertEqual(sync.call_count, 0)
        self.assertIn("skipped", output)
        self.assertIn("7 features already present", output)

    def test_resync_refetches_deliberately(self):
        self._seed()
        sync, _ = self._seed(resync=True)
        self.assertEqual(sync.call_count, 1)

    def test_a_layer_that_stored_nothing_is_retried(self):
        """Zero features is a failed sync, not a cached answer worth keeping."""
        self._seed()
        NormalizedFeatureSet.objects.update(record_count=0)
        sync, _ = self._seed()
        self.assertEqual(sync.call_count, 1)

    def test_no_network_still_skips_everything(self):
        sync, _ = self._seed(no_network=True)
        self.assertEqual(sync.call_count, 0)
        self.assertFalse(NormalizedFeatureSet.objects.exists())

