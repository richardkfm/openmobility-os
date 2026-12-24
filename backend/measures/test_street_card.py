"""The street card: what it says about one section, and where it says nothing."""

import json
from io import StringIO

from django.core.management import call_command
from django.test import Client, SimpleTestCase, override_settings
from django.utils import translation

from datasets.models import DataSource
from measures import cross_section
from measures.street_card import as_json, build_street_card, nearest_section
from measures.street_space import params_for
from measures.test_inputs import InputsBase, accident, line
from workspaces import street_contacts
from workspaces.models import Workspace

WEST_EAST = [[10.0, 50.0], [10.004, 50.0]]
DEMO = DataSource.Provenance.ILLUSTRATIVE_DEMO


def crash_on_street(**props):
    return {**accident(**props), "geometry": {"type": "Point", "coordinates": [10.002, 50.00002]}}


class CardBase(InputsBase):
    def setUp(self):
        super().setUp()
        # Texts are compared, so do not depend on the language a test before left.
        language = translation.override("en")
        language.__enter__()
        self.addCleanup(language.__exit__, None, None, None)

    def street(self, **props):
        base = {"osm_id": 7, "osm_type": "way", "name": "Long Street", "highway": "secondary"}
        return line(WEST_EAST, **{**base, **props})

    def card(self, **props):
        self.add("streets_with_speed", [self.street(**props)])
        return build_street_card(self.ws, 7)

    def row(self, card, key):
        return next(r for r in card["rows"] if r["key"] == key)


class CardContentTests(CardBase):
    def test_an_unknown_section_has_no_card(self):
        self.add("streets_with_speed", [self.street()])
        self.assertIsNone(build_street_card(self.ws, 8))

    def test_a_street_known_only_to_another_layer_still_gets_a_card(self):
        self.add("streets_with_speed", [self.street()])
        self.add("car_lanes", [self.street(osm_id=8, name="Side Street")])
        self.assertEqual(build_street_card(self.ws, 8)["name"], "Side Street")
        self.assertEqual(build_street_card(self.ws, 7)["name"], "Long Street")

    def test_missing_values_are_unknown_not_zero(self):
        card = self.card()
        for key in ("speed", "parking", "cycling", "crashes"):
            row = self.row(card, key)
            self.assertEqual(row["evidence"].level, "unknown", key)
            self.assertNotIn("0", row["value"], key)

    def test_a_recorded_speed_limit_is_measured(self):
        row = self.row(self.card(maxspeed="30", maxspeed_kmh=30), "speed")
        self.assertEqual((row["evidence"].level, "30" in row["value"]), ("measured", True))

    def test_only_crashes_on_the_section_are_counted(self):
        self.add("accidents", [crash_on_street()] * 2)
        far = {**accident(), "geometry": {"type": "Point", "coordinates": [10.002, 50.01]}}
        self.add("accidents", [far], "far")
        row = self.row(self.card(), "crashes")
        self.assertIn("2", row["value"])
        self.assertEqual(row["evidence"].level, "measured")

    def test_a_layer_without_a_crash_here_says_none_recorded(self):
        far = {**accident(), "geometry": {"type": "Point", "coordinates": [10.002, 50.01]}}
        self.add("accidents", [far])
        self.assertIn("None recorded", str(self.row(self.card(), "crashes")["value"]))

    def test_example_crashes_never_read_as_a_safe_street(self):
        far = {**accident(), "geometry": {"type": "Point", "coordinates": [10.002, 50.01]}}
        self.add("accidents", [far], provenance=DEMO)
        row = self.row(self.card(), "crashes")
        self.assertEqual(row["evidence"].level, "example")
        self.assertEqual(row["value"], "No real crash data yet")

    def test_the_card_is_plain_json(self):
        self.assertIn("Long Street", json.dumps(as_json(self.card())))


class NearestSectionTests(CardBase):
    def test_finds_the_street_under_the_finger_and_nothing_further_away(self):
        self.add("streets_with_speed", [self.street()])
        self.assertEqual(nearest_section(self.ws, 10.002, 50.0001, 25), 7)  # 11 m
        self.assertIsNone(nearest_section(self.ws, 10.002, 50.001, 25))  # 110 m


class CrossSectionTests(SimpleTestCase):
    def build(self, props, parking=None, lanes=None):
        ws = Workspace(slug="x", name="X")
        return cross_section.build(props, parking=parking, lanes=lanes, params=params_for(ws), is_demo=False)

    def test_nothing_recorded_means_nothing_to_draw(self):
        self.assertTrue(self.build({"highway": "residential"})["nothing_known"])

    def test_a_recorded_width_is_kept_as_it_is(self):
        section = self.build({"highway": "residential", "width": "7"}, lanes={"width": "7"})
        self.assertEqual(section["carriageway_width_m"], 7)
        self.assertEqual(section["carriageway_width_basis"], "tagged")

    def test_strips_never_overlap_and_stay_in_the_picture(self):
        section = self.build({"width": "9", "sidewalk": "both", "cycleway:both": "lane"})
        strips = cross_section.layout(section)["strips"]
        for a, b in zip(strips, strips[1:]):
            self.assertAlmostEqual(a["x"] + a["w"], b["x"], delta=1)
        self.assertGreaterEqual(strips[0]["x"], 0)
        self.assertLessEqual(strips[-1]["x"] + strips[-1]["w"], cross_section.VIEW_WIDTH + 1)


    def test_the_total_width_is_only_drawn_when_it_adds_something(self):
        alone = self.build({"width": "7"}, lanes={"width": "7"})
        shared = self.build({"width": "9", "cycleway:both": "lane"}, lanes={"width": "9"})
        self.assertIsNone(cross_section.layout(alone)["bracket"])
        self.assertEqual(cross_section.layout(shared)["bracket"]["width_m"], 9)


class StreetPageTests(CardBase):
    def setUp(self):
        super().setUp()
        self.add("streets_with_speed", [self.street(name="<b>Long</b>")])

    def test_page_and_drawer_show_the_same_card(self):
        page = self.client.get("/en/town/streets/7/").content.decode()
        drawer = self.client.get("/en/town/streets/7/?card=1").content.decode()
        self.assertIn("<html", page)
        self.assertNotIn("<html", drawer)
        for html in (page, drawer):
            self.assertIn("&lt;b&gt;Long&lt;/b&gt;", html)
            self.assertNotIn("<b>Long</b>", html)

    def test_the_card_does_not_leak_into_another_city(self):
        Workspace.objects.create(slug="other", name="Other")
        for path in ("/en/other/streets/7/", "/api/v1/workspaces/other/streets/7/"):
            self.assertEqual(self.client.get(path).status_code, 404, path)

    def test_api(self):
        data = self.client.get("/api/v1/workspaces/town/streets/7/").json()
        self.assertEqual(data["osm_id"], 7)
        self.assertEqual(self.client.get("/api/v1/workspaces/town/streets/9/").status_code, 404)

    def test_api_answers_in_the_language_asked_for(self):
        url = "/api/v1/workspaces/town/streets/7/"
        texts = {
            self.client.get(url, {"lang": lang}).json()["rows"][0]["label"]
            for lang in ("de", "en")
        }
        self.assertEqual(len(texts), 2)

    def test_nearest_api(self):
        url = "/api/v1/workspaces/town/streets/nearest/"
        self.assertEqual(self.client.get(url, {"lon": 10.002, "lat": 50.0}).json(), {"osm_id": 7})
        self.assertEqual(self.client.get(url, {"lon": 11, "lat": 50.0}).json(), {"osm_id": None})
        for bad in ({}, {"lon": "x", "lat": 1}, {"lon": "nan", "lat": 1}, {"lon": 200, "lat": 1}):
            self.assertEqual(self.client.get(url, bad).status_code, 400, bad)
        response = self.client.get(url, {"lon": 10.002, "lat": 50.0, "radius": "nan"})
        self.assertEqual(response.status_code, 400)

    def test_the_map_only_offers_the_card_when_there_are_streets(self):
        self.assertIn('id="street-drawer"', self.client.get("/en/town/map/").content.decode())
        Workspace.objects.create(slug="empty", name="Empty")
        self.assertNotIn('id="street-drawer"', self.client.get("/en/empty/map/").content.decode())


class ResponsibleOfficeTests(CardBase):
    ENTRIES = [
        {"office": "City"},
        {"office": "Motorways", "road_types": ["motorway"], "ref_prefixes": ["A"]},
        {"office": "Province", "ref_prefixes": "N, P"},
    ]

    def office(self, **street):
        entry = street_contacts.contact_for_street(self.ws, **street)
        return entry and entry["office"]

    def test_specific_entries_win_over_the_default_in_any_order(self):
        self.assertIsNone(self.office(highway="residential"))
        street_contacts.store(self.ws, self.ENTRIES, origin="config")
        self.assertEqual(self.office(highway="residential"), "City")
        self.assertEqual(self.office(highway="motorway_link"), "Motorways")
        self.assertEqual(self.office(highway="primary", ref="A 2;N 5"), "Motorways")
        self.assertEqual(self.office(highway="primary", ref="N237"), "Province")
        self.assertEqual(self.office(highway="primary", ref="NB 3"), "City")

    def test_seeding_does_not_overwrite_what_an_administrator_entered(self):
        street_contacts.seed(self.ws, [{"office": "From file"}])
        street_contacts.seed(self.ws, [{"office": "From newer file"}])
        self.assertEqual(self.office(highway="primary"), "From newer file")
        street_contacts.store(self.ws, [{"office": "By hand"}], origin="admin")
        street_contacts.seed(self.ws, [{"office": "From file"}])
        self.assertEqual(self.office(highway="primary"), "By hand")

    def test_the_shipped_cities_come_with_their_offices(self):
        out = {"stdout": StringIO(), "stderr": StringIO()}
        call_command("seed_demo", only="leipzig,utrecht", no_network=True, **out)
        for slug in ("leipzig", "utrecht"):
            self.ws = Workspace.objects.get(slug=slug)
            for street in ({"highway": "motorway"}, {"highway": "residential"}):
                entry = street_contacts.contact_for_street(self.ws, **street)
                self.assertTrue(entry["url"].startswith("https://"), slug)
                self.assertTrue(entry["checked_on"], slug)

    def test_the_card_names_the_office_as_usual_not_certain(self):
        street_contacts.store(self.ws, self.ENTRIES, origin="config")
        contact = self.card()["contact"]
        self.assertEqual((contact["office"], contact["evidence"].level), ("City", "modelled"))

    @override_settings(ADMIN_TOKEN="secret-for-tests")
    def test_only_administrators_can_edit(self):
        url = "/en/town/admin/offices/"
        form = {
            "rows": "2",
            "office-0": "City",
            "url-0": "https://example.org/",
            "ref_prefixes-0": "a, b",
            "checked_on-0": "2026-01-31",
        }
        self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(self.client.post(url, form).status_code, 403)
        self.assertEqual(street_contacts.contacts_for(self.ws), [])

        admin = Client(HTTP_AUTHORIZATION="Bearer secret-for-tests")
        self.assertEqual(admin.post(url, form).status_code, 302)
        self.ws.refresh_from_db()
        (entry,) = street_contacts.contacts_for(self.ws)
        self.assertEqual((entry["ref_prefixes"], entry["checked_on"]), (["A", "B"], "2026-01-31"))
        self.assertContains(admin.get(url), "https://example.org/")

        for bad in ({"url-0": "javascript:alert(1)"}, {"checked_on-0": "31.1."}, {"office-0": ""}):
            self.assertEqual(admin.post(url, {**form, **bad}).status_code, 200, bad)
        self.ws.refresh_from_db()
        self.assertEqual(street_contacts.contacts_for(self.ws), [entry])

        admin.post(url, {**form, "remove-0": "1"})
        self.ws.refresh_from_db()
        self.assertEqual(street_contacts.contacts_for(self.ws), [])


class AreaPlanEvidenceTests(CardBase):
    def test_a_plan_on_example_crashes_says_so(self):
        from django.contrib.gis.geos import MultiPolygon, Polygon

        from goals.models import AreaTarget
        from measures.area_engine import build_area_plan
        from workspaces.models import FocusArea

        self.add("streets_with_speed", [self.street()])
        self.add("accidents", [crash_on_street()] * 3, provenance=DEMO)
        area = FocusArea.objects.create(
            workspace=self.ws,
            slug="centre",
            name="Centre",
            geometry=MultiPolygon(Polygon.from_bbox((9.99, 49.99, 10.01, 50.01))),
        )
        target = AreaTarget.objects.create(
            workspace=self.ws, focus_area=area, code="zero", indicator="cyclist_fatal_serious", target_value=0
        )
        plan = build_area_plan(target)
        inputs = {i["layer_kind"]: i["is_demo"] for i in plan.assumptions["data_inputs"]}
        self.assertEqual(inputs, {"accidents": True, "streets_with_speed": False})
        for path in ("/en/town/areas/centre/", "/en/town/areas/"):
            self.assertContains(self.client.get(path), "ev-example", msg_prefix=path)
        # A plan built before inputs were stored falls back to today's crash layer.
        plan.assumptions = {}
        plan.save()
        self.assertContains(self.client.get("/en/town/areas/centre/"), "ev-example")
