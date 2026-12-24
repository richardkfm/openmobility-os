"""Rules about which data may back a published number, and how pages show it."""

from django.contrib.gis.geos import Point
from django.test import TestCase, override_settings
from django.utils import timezone

from datasets.models import DataSource, NormalizedFeatureSet
from measures.accident_kpis import compute_accident_kpis
from measures.engine import run_engine
from measures.inputs import analysis_inputs
from measures.models import Measure
from measures.rules.bike_infrastructure import rule_missing_protected_bike_lane
from workspaces.models import Workspace


def accident(year=2024, severity="serious", **props):
    return {
        "type": "Feature",
        "geometry": {"type": "Point", "coordinates": [10.0, 50.0]},
        "properties": {
            "year": year,
            "severity": severity,
            "involved_modes": ["cyclist"],
            "vulnerable_road_user": True,
            **props,
        },
    }


def line(coords, **props):
    return {
        "type": "Feature",
        "geometry": {"type": "LineString", "coordinates": coords},
        "properties": props,
    }


class InputsBase(TestCase):
    def setUp(self):
        self.ws = Workspace.objects.create(
            slug="town", name="Town", center=Point(10.0, 50.0), population=10_000
        )

    def add(self, kind, features, name="src", **source):
        if features:
            source.setdefault("last_synced_at", timezone.now())
        ds = DataSource.objects.create(
            workspace=self.ws,
            name=name,
            source_type="manual",
            layer_kind=kind,
            record_count=len(features),
            **source,
        )
        NormalizedFeatureSet.objects.create(
            source=ds,
            workspace=self.ws,
            layer_kind=kind,
            feature_collection={"type": "FeatureCollection", "features": features},
            record_count=len(features),
        )
        return ds

    def accidents(self):
        return next((i for i in analysis_inputs(self.ws) if i.layer_kind == "accidents"), None)


class AnalysisInputsTests(InputsBase):
    def test_accident_sources_of_several_years_are_pooled(self):
        self.add("accidents", [accident(2022)] * 3, "2022")
        self.add("accidents", [accident(2023)] * 4, "2023")
        kpis = compute_accident_kpis(self.ws, analysis_inputs(self.ws))
        self.assertEqual(kpis["record_count"], 7)
        self.assertEqual(kpis["year_range"], [2022, 2023])

    def test_demo_accidents_never_mix_with_real_ones(self):
        self.add("accidents", [accident()] * 9, "demo", provenance="illustrative_demo")
        self.assertTrue(self.accidents().is_demo)
        self.add("accidents", [accident()] * 2, "police")
        self.assertFalse(self.accidents().is_demo)
        self.assertEqual(self.accidents().record_count, 2)

    def test_disabled_sources_do_not_count(self):
        self.add("accidents", [accident()] * 9, is_enabled=False)
        self.assertIsNone(self.accidents())
        self.assertEqual(run_engine(self.ws).generated, 0)

    def test_crowdsourced_reports_are_not_recorded_accidents(self):
        near_miss = accident(incident_type="near_miss", data_origin="crowdsourced")
        self.add("accidents", [accident(), near_miss])
        self.assertEqual(self.accidents().record_count, 1)

    def test_a_second_source_of_the_same_stops_is_not_added_on_top(self):
        stop = {
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [10, 50]},
            "properties": {},
        }
        self.add("transit_stops", [stop], "osm")
        self.add("transit_stops", [stop], "gtfs")
        stops = next(i for i in analysis_inputs(self.ws) if i.layer_kind == "transit_stops")
        self.assertEqual(stops.record_count, 1)

    def test_undated_accidents_do_not_break_the_dashboard(self):
        self.add("accidents", [accident(year=None)] * 60)
        kpis = compute_accident_kpis(self.ws, analysis_inputs(self.ws))
        self.assertEqual(kpis["record_count"], 60)
        self.assertNotIn("coverage_pct", kpis)


class BikeGapRuleTests(InputsBase):
    def test_only_streets_without_bike_infrastructure_alongside_are_counted(self):
        covered = [[10.0, 50.0], [10.01, 50.0]]
        bare = [[10.0, 50.02], [10.01, 50.02]]
        self.add(
            "streets_with_speed",
            [line(covered, highway="primary"), line(bare, highway="primary")],
        )
        self.add("dedicated_bike_network", [line([[10.0, 50.00005], [10.01, 50.00005]])])
        (candidate,) = rule_missing_protected_bike_lane(self.ws, analysis_inputs(self.ws))
        self.assertEqual(candidate.evidence["main_street_count"], 2)
        self.assertEqual(candidate.evidence["uncovered_main_street_count"], 1)

    def test_no_suggestion_when_every_main_street_is_covered(self):
        coords = [[10.0, 50.0], [10.01, 50.0]]
        self.add("streets_with_speed", [line(coords, highway="primary")])
        self.add("dedicated_bike_network", [line(coords)])
        self.assertEqual(rule_missing_protected_bike_lane(self.ws, analysis_inputs(self.ws)), [])


@override_settings(ALLOWED_HOSTS=["testserver"])
class MeasurePageTests(InputsBase):
    def setUp(self):
        super().setUp()
        self.add(
            "accidents",
            [accident()] * 6,
            "Example accidents",
            provenance="illustrative_demo",
            license="CC0",
        )
        run_engine(self.ws)
        self.measure = Measure.objects.get(slug="accident-hotspot-review")

    def page(self, language="en"):
        url = f"/town/measures/{self.measure.slug}/"
        return self.client.get(url if language == "de" else f"/{language}{url}").content.decode()

    def test_measure_records_the_data_it_rests_on(self):
        (item,) = self.measure.evidence["data_inputs"]
        self.assertEqual(item["layer_kind"], "accidents")
        self.assertEqual(item["sources"][0]["name"], "Example accidents")

    def test_page_follows_the_reader_language(self):
        self.assertIn(self.measure.title_en, self.page("en"))
        self.assertNotIn(self.measure.title_de, self.page("en"))

    def test_page_warns_about_example_data_and_lists_the_source(self):
        html = self.page()
        self.assertIn("illustrative example data", html)
        self.assertIn("Example accidents", html)
        self.assertIn("download=csv", html)

    def test_unsupported_scores_are_called_assumptions(self):
        self.assertIn("fixed assumption", self.page())

    def test_description_markdown_is_rendered_and_escaped(self):
        self.measure.description_en_md = "## Finding\n**Six** <script>x</script>\n- one"
        self.measure.save()
        html = self.page()
        self.assertIn("<h3>Finding</h3>", html)
        self.assertIn("<strong>Six</strong> &lt;script&gt;x", html)
        self.assertIn("<li>one</li>", html)
