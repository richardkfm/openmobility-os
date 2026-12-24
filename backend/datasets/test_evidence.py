"""One vocabulary for trust: how levels combine, and that every page uses it."""

from django.test import SimpleTestCase, TestCase
from django.utils import translation

from datasets import evidence
from datasets.evidence import EXAMPLE, MEASURED, MODELLED, UNKNOWN, combine
from datasets.models import DataSource
from goals.models import WorkspaceGoal
from measures.models import Measure
from measures.test_inputs import InputsBase, accident, line
from workspaces.models import Workspace


class CombineTests(SimpleTestCase):
    def test_a_result_is_as_weak_as_its_weakest_input(self):
        self.assertEqual(combine(MEASURED, MODELLED, EXAMPLE), EXAMPLE)
        self.assertEqual(combine(MEASURED, MODELLED), MODELLED)
        self.assertEqual(combine(MEASURED, UNKNOWN), MEASURED)
        self.assertEqual(combine(UNKNOWN), UNKNOWN)
        self.assertEqual(combine(), UNKNOWN)

    def test_every_level_has_its_own_word(self):
        self.assertEqual(len({evidence.level_label(lv) for lv in evidence.LEVELS}), 4)


class LayerEvidenceTests(InputsBase):
    def test_levels_follow_the_sources(self):
        self.add("accidents", [accident()] * 2, provenance=DataSource.Provenance.ILLUSTRATIVE_DEMO)
        self.add("trees", [accident()])
        levels = {k: e.level for k, e in evidence.layer_evidence_map(self.ws).items()}
        self.assertEqual(levels, {"accidents": EXAMPLE, "trees": MEASURED})

    def test_real_records_displace_the_example_for_the_same_layer(self):
        self.add("accidents", [accident()], "demo", provenance=DataSource.Provenance.ILLUSTRATIVE_DEMO)
        self.add("accidents", [accident()] * 3, "register")
        basis = evidence.layer_evidence_map(self.ws)["accidents"]
        self.assertEqual((basis.level, basis.record_count), (MEASURED, 3))

    def test_a_source_without_data_is_not_evidence(self):
        self.add("trees", [])
        self.assertEqual(evidence.layer_evidence_map(self.ws), {})


class PagesUseTheSameWordsTests(InputsBase):
    def setUp(self):
        super().setUp()
        self.add("accidents", [accident()] * 3, provenance=DataSource.Provenance.ILLUSTRATIVE_DEMO)
        self.add("streets_with_speed", [line([[10, 50], [10.001, 50]], osm_id=7, name="A")])
        self.add("trees", [], "empty source")
        self.measure = Measure.objects.create(
            workspace=self.ws,
            slug="m",
            title_de="M",
            evidence={"data_inputs": [{"layer_kind": "accidents", "is_demo": True}]},
        )
        WorkspaceGoal.objects.create(
            workspace=self.ws, code="g", title_en="G", target_value=1, current_value=2
        )

    def html(self, path):
        response = self.client.get(f"/en/town/{path}")
        self.assertEqual(response.status_code, 200, path)
        return response.content.decode()

    def test_example_data_is_named_on_every_page(self):
        for path in ("", "measures/", "measures/m/", "data/", "methodology/", "map/"):
            self.assertIn("ev-example", self.html(path), path)

    def test_both_methodology_pages_explain_all_four_words(self):
        for path in ("/en/methodology/", "/en/town/methodology/"):
            html = self.client.get(path).content.decode()
            with translation.override("en"):
                hints = [evidence.level_hint(level) for level in evidence.LEVELS]
            for hint in hints:
                self.assertIn(hint, html, path)

    def test_a_goal_without_a_source_is_unknown(self):
        self.assertIn("ev-unknown", self.html(""))

    def test_a_source_that_delivered_nothing_is_not_called_measured(self):
        row = self.html("data/").split("empty source")[1].split("</a>")[1].split("records")[0]
        self.assertIn("ev-unknown", row)
        self.assertNotIn("ev-measured", row)

    def test_a_measure_resting_on_example_data_offers_no_citation(self):
        self.assertNotIn("Cite this page", self.html("measures/m/"))
        self.measure.evidence = {"data_inputs": [{"layer_kind": "trees", "is_demo": False}]}
        self.measure.save()
        self.assertIn("Cite this page", self.html("measures/m/"))

    def test_the_api_carries_the_level(self):
        data = self.client.get("/api/v1/workspaces/town/").json()
        self.assertEqual(data["evidence"]["accident_kpis"]["level"], EXAMPLE)
        self.assertIsNone(data["evidence"]["transit_kpis"])
        rows = self.client.get("/api/v1/workspaces/town/measures/").json()
        rows = rows if isinstance(rows, list) else next(v for v in rows.values() if isinstance(v, list))
        self.assertEqual(rows[0]["evidence_level"], EXAMPLE)


class GoalEvidenceTests(TestCase):
    def goal(self, **kwargs):
        demo = kwargs.pop("demo", False)
        ws = Workspace.objects.create(slug="x", name="X", is_demo=demo)
        return WorkspaceGoal.objects.create(workspace=ws, code="g", title_en="G", current_value=2, **kwargs)

    def test_a_named_source_makes_it_measured(self):
        goal = self.goal(source_url="https://example.org/report")
        self.assertEqual(evidence.goal_evidence(goal).level, MEASURED)

    def test_a_demo_city_stays_an_example(self):
        goal = self.goal(source_url="https://example.org/report", demo=True)
        self.assertEqual(evidence.goal_evidence(goal).level, EXAMPLE)
