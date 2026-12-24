"""Connectors against the shapes the national registers publish today (no network)."""

import io
import zipfile
from types import SimpleNamespace
from unittest import mock

from django.contrib.gis.geos import Point, Polygon
from django.core.cache import cache
from django.test import TestCase

from connectors.dutch_presets import BRONAccidentConnector
from connectors.german_presets import BNetzAChargingConnector, UBAAirQualityConnector
from connectors.wfs_connector import WFSConnector
from connectors.zensus_grid_connector import ZensusGridConnector, _parse_grid_id
from datasets.models import DataSource, NormalizedFeatureSet
from datasets.readiness import layer_provenance_map
from goals.indicators import compute_baseline
from measures.accident_kpis import compute_accident_kpis
from measures.inputs import analysis_inputs
from measures.transit_kpis import compute_transit_kpis
from workspaces.models import District, Workspace

LEIPZIG = SimpleNamespace(bounds=SimpleNamespace(extent=(12.2, 51.2, 12.6, 51.5)))
UTRECHT = SimpleNamespace(bounds=SimpleNamespace(extent=(5.03, 52.04, 5.18, 52.13)))


def point(fid, **props):
    return {
        "type": "Feature",
        "id": f"layer.{fid}",
        "geometry": {"type": "Point", "coordinates": [5.1, 52.09]},
        "properties": props,
    }


class Response:
    headers = {"Content-Type": "application/json"}
    text = "{"

    def __init__(self, payload=None, content=b""):
        self.payload, self.content = payload, content

    def raise_for_status(self):
        return None

    def json(self):
        return self.payload


def capped_server(features, cap, ignores_start=False, announces=True):
    """A WFS that never sends more than ``cap`` features, like PDOK."""

    def get(url, params=None, **_kwargs):
        start = 0 if ignores_start else int(params.get("startIndex", 0))
        size = min(cap, int(params.get("count", cap)))
        page = features[start : start + size]
        # PDOK announces the size of the page it cut off as if it were the total.
        return Response(
            {"features": page, "numberMatched": len(features if announces else page)}
        )

    return mock.patch("connectors.wfs_connector.requests.get", side_effect=get)


class WFSPagingTests(TestCase):
    config = {"url": "https://wfs.example/", "layer_name": "l"}

    def test_reads_every_page(self):
        with capped_server([point(i, n=i) for i in range(25)], cap=10):
            result = WFSConnector().fetch(self.config)
        self.assertEqual(result.record_count, 25)
        self.assertEqual(result.warnings, [])

    def test_reads_every_page_when_the_announced_total_is_wrong(self):
        with capped_server([point(i) for i in range(25)], cap=10, announces=False):
            result = WFSConnector().fetch(self.config)
        self.assertEqual(result.record_count, 25)

    def test_warns_when_the_layer_stays_incomplete(self):
        with capped_server([point(i) for i in range(25)], cap=10, ignores_start=True):
            result = WFSConnector().fetch(self.config)
        self.assertEqual(result.record_count, 10)
        self.assertIn("incomplete", result.warnings[0])

    def test_operator_limit_is_respected_without_warning(self):
        with capped_server([point(i) for i in range(25)], cap=10):
            result = WFSConnector().fetch({**self.config, "max_features": 12})
        self.assertEqual((result.record_count, result.warnings), (12, []))

    def test_personal_data_can_be_left_out(self):
        features = [point(1, name="Kita", phone="0341", residents=-99997)]
        with capped_server(features, cap=10):
            result = WFSConnector().fetch(
                {
                    **self.config,
                    "keep_properties": ["name", "residents"],
                    "property_rename": {"residents": "Einwohner"},
                    "null_values": [-99997],
                }
            )
        props = result.feature_collection["features"][0]["properties"]
        self.assertEqual(props, {"name": "Kita", "Einwohner": None})


class BRONTests(TestCase):
    features = [
        point(
            1, verkeersongeval_afloop="Dodelijk", partij_1_objecttype="Personenauto",
            partij_2_objecttype="Voetganger", jaar_ongeval=2024, maximum_snelheid=50,
            weersgesteldheid="Regen", lichtgesteldheid="Duisternis",
            wegsituatie="Kruispunt, 4 takken", straatnaam="Biltstraat",
            niveau_koppelen="Ongeval exact gekoppeld op wegvak of junctie aan BN.",
        ),
        point(
            2, verkeersongeval_afloop="Letsel", partij_1_objecttype="e-bike",
            partij_2_objecttype=None, jaar_ongeval=2023,
            niveau_koppelen="Ongeval gekoppeld op straat niveau.",
        ),
        point(3, verkeersongeval_afloop="Uitsluitend materiele schade", jaar_ongeval=2023),
    ]

    def fetch(self, **config):
        with capped_server(self.features, cap=100):
            return BRONAccidentConnector().fetch(config, UTRECHT)

    def test_maps_the_register_to_the_accident_schema(self):
        result = self.fetch()
        fatal, injury = (f["properties"] for f in result.feature_collection["features"])
        self.assertEqual(fatal["severity"], "fatal")
        self.assertEqual(fatal["involved_modes"], ["car", "pedestrian"])
        self.assertTrue(fatal["vulnerable_road_user"])
        self.assertEqual(
            (fatal["weather"], fatal["time_of_day"], fatal["intersection_type"]),
            ("wet", "night", "crossing"),
        )
        # The register does not grade injuries; neither may we.
        self.assertEqual(injury["severity"], "injury")
        self.assertEqual(injury["involved_modes"], ["cyclist"])
        self.assertEqual(injury["location_precision"], "street")

    def test_damage_only_accidents_are_opt_in(self):
        self.assertEqual(self.fetch().record_count, 2)
        self.assertEqual(self.fetch().diagnostics["damage_only_records"], 1)
        self.assertEqual(self.fetch(include_damage_only=True).record_count, 3)

    def test_refuses_to_load_the_whole_country(self):
        with self.assertRaises(ValueError):
            BRONAccidentConnector().fetch({}, SimpleNamespace(bounds=None))


class ZensusTests(TestCase):
    csv = (
        "\ufeffGITTER_ID_100m;x_mp_100m;y_mp_100m;Einwohner;Unter3\n"
        "CRS3035RES100mN3136500E4478600;4478650;3136550;41;3\n"
        "CRS3035RES100mN3136600E4478600;4478650;3136650;7;–\n"
        "CRS3035RES100mN2691700E4341100;4341150;2691750;4;–\n"
    )

    def test_full_metre_ids_are_not_scaled_twice(self):
        self.assertEqual(
            _parse_grid_id("CRS3035RES100mN2691700E4341100"), (100, 4341100, 2691700)
        )

    def test_reads_the_published_zip(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("Zensus2022_Bevoelkerungszahl_100m-Gitter.csv", self.csv)
            archive.writestr("readme.txt", "x")
        with mock.patch(
            "connectors.zensus_grid_connector.requests.get",
            return_value=Response(content=buffer.getvalue()),
        ):
            result = ZensusGridConnector().fetch(
                {"url": "https://x/z.zip", "indicator_columns": ["Einwohner", "Unter3"]}, LEIPZIG
            )
        props = [f["properties"] for f in result.feature_collection["features"]]
        # The third cell is in Bavaria; the withheld count is unknown, not text or 0.
        self.assertEqual(
            props, [{"Einwohner": 41, "Unter3": 3}, {"Einwohner": 7, "Unter3": None}]
        )


class GermanPresetTests(TestCase):
    def test_charging_register_with_preamble_and_utf8(self):
        content = (
            "Ladesäulenregister;\nStand: 2026;\n"
            "Betreiber;Breitengrad;Längengrad\n"
            "Stadtwerke;51,34;12,37\nAnderswo;48,1;11,5\n"
        )
        for encoding in ("utf-8-sig", "cp1252"):
            with self.subTest(encoding), mock.patch(
                "connectors.csv_connector.fetch_bytes", return_value=content.encode(encoding)
            ):
                result = BNetzAChargingConnector().fetch({"url": "https://x"}, LEIPZIG)
                names = [
                    f["properties"]["Betreiber"] for f in result.feature_collection["features"]
                ]
                self.assertEqual(names, ["Stadtwerke"])

    def test_connection_test_fails_when_coordinates_are_missing(self):
        with mock.patch(
            "connectors.csv_connector.fetch_bytes", return_value=b"a;b\n1;2\n"
        ):
            result = BNetzAChargingConnector().test_connection({"url": "https://x"})
        self.assertFalse(result.success)

    def test_archived_air_quality_stations_are_dropped(self):
        columns = ["station name", "station active to", "station longitude", "station latitude"]
        rows = {
            "1": ["Leipzig-Mitte", None, "12.37", "51.34"],
            "2": ["zDDR_Leipzig", None, "12.38", "51.34"],
            "3": ["z_GUAN Leipzig", None, "12.38", "51.34"],
        }
        with mock.patch(
            "connectors.rest_connector.requests.get",
            return_value=Response({"indices": columns, "data": rows}),
        ):
            result = UBAAirQualityConnector().fetch({}, LEIPZIG)
        self.assertEqual(result.record_count, 1)


class UngradedInjuryTests(TestCase):
    """Accidents from a register that records injuries but not how serious they were."""

    def setUp(self):
        cache.clear()
        self.ws = Workspace.objects.create(
            slug="nl", name="NL", population=100_000, center=Point(5.1, 52.09, srid=4326),
            bounds=Polygon.from_bbox((5.0, 52.0, 5.2, 52.2)),
        )
        self.real = self.add(
            "BRON",
            [
                point(1, severity="fatal", year=2024, involved_modes=["cyclist"]),
                point(2, severity="injury", year=2024, involved_modes=["cyclist"]),
            ],
        )

    def add(self, name, features, kind="accidents", **kwargs):
        source = DataSource.objects.create(
            workspace=self.ws, name=name, source_type="manual", layer_kind=kind,
            last_synced_at="2026-01-01T00:00Z", record_count=len(features), **kwargs,
        )
        NormalizedFeatureSet.objects.create(
            workspace=self.ws, source=source, layer_kind=kind, record_count=len(features),
            feature_collection={"type": "FeatureCollection", "features": features},
        )
        return source

    def test_not_counted_as_minor(self):
        kpis = compute_accident_kpis(self.ws, analysis_inputs(self.ws))
        self.assertEqual(
            (kpis["fatal_count"], kpis["injury_count"], kpis["minor_count"]), (1, 1, 0)
        )
        html = self.client.get("/en/nl/").content.decode()
        self.assertIn("seriousness not published", html)

    def test_baseline_says_what_it_cannot_see(self):
        features = {"accidents": analysis_inputs(self.ws)[0].feature_collection["features"]}
        value, meta = compute_baseline("cyclist_fatal_serious", features)
        self.assertEqual((value, meta["ungraded_injury_cases"]), (1.0, 1))
        _value, meta = compute_baseline("cyclist_accidents_all", features)
        self.assertEqual(meta["ungraded_injury_cases"], 0)

    def test_real_accidents_replace_the_demo_ones_on_the_map(self):
        self.add(
            "Demo", [point(9, severity="fatal", year=2021)], provenance="illustrative_demo"
        )
        url = "/api/v1/workspaces/nl/features/accidents/"
        self.assertEqual(len(self.client.get(url).json()["features"]), 2)
        self.assertEqual(layer_provenance_map(self.ws)["accidents"]["level"], "live")
        cache.clear()
        self.real.is_enabled = False
        self.real.save()
        self.assertEqual(len(self.client.get(url).json()["features"]), 1)
        self.assertEqual(layer_provenance_map(self.ws)["accidents"]["level"], "demo")

    def test_unknown_night_service_is_not_zero(self):
        self.add("Stops", [point(1, name="A"), point(2, name="B")], kind="transit_stops")
        self.assertNotIn(
            "night_service_pct", compute_transit_kpis(self.ws, analysis_inputs(self.ws))
        )

    def test_district_without_measures_has_no_score(self):
        District.objects.create(
            workspace=self.ws, name="Centrum",
            geometry="MULTIPOLYGON(((5.1 52.1,5.11 52.1,5.11 52.11,5.1 52.1)))",
        )
        data = self.client.get("/api/v1/workspaces/nl/district-scores/").json()
        self.assertIsNone(data["features"][0]["properties"]["score"])


class PageTests(TestCase):
    def test_missing_page_is_translated_and_offers_a_way_on(self):
        response = self.client.get("/en/does-not-exist/")
        self.assertContains(response, "This page does not exist", status_code=404)

    def test_template_comments_do_not_reach_the_reader(self):
        ws = Workspace.objects.create(
            slug="c", name="C", center=Point(5.1, 52.09, srid=4326),
            bounds=Polygon.from_bbox((5.0, 52.0, 5.2, 52.2)),
        )
        for kind in ("streets_with_speed", "street_parking"):
            source = DataSource.objects.create(
                workspace=ws, name=kind, source_type="manual", layer_kind=kind
            )
            NormalizedFeatureSet.objects.create(
                workspace=ws, source=source, layer_kind=kind,
                feature_collection={"type": "FeatureCollection", "features": []},
            )
        html = self.client.get("/en/c/map/").content.decode()
        self.assertNotIn("{#", html)
        self.assertNotIn("#}", html)
