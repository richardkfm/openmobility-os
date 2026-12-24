"""Layer downloads as CSV and GeoJSON."""

import csv
import io

from django.core.cache import cache
from django.test import TestCase

from datasets.models import DataSource, NormalizedFeatureSet
from workspaces.models import Workspace


class LayerDownloadTests(TestCase):
    def setUp(self):
        cache.clear()  # the endpoint is cached for 30 s
        self.ws = Workspace.objects.create(slug="dl", name="Download town")
        self.source = DataSource.objects.create(
            workspace=self.ws,
            name="Schools",
            source_type="manual",
            layer_kind="schools",
            license="ODbL",
        )
        NormalizedFeatureSet.objects.create(
            source=self.source,
            workspace=self.ws,
            layer_kind="schools",
            feature_collection={
                "type": "FeatureCollection",
                "features": [
                    {
                        "type": "Feature",
                        "geometry": {"type": "Point", "coordinates": [12.3, 51.3]},
                        "properties": {"name": "Größe", "note": "=HYPERLINK(1)", "delta": "-3"},
                    }
                ],
            },
            record_count=1,
        )
        self.url = "/api/v1/workspaces/dl/features/schools/"

    def test_csv_carries_source_licence_and_position(self):
        response = self.client.get(self.url, {"download": "csv"})
        self.assertIn('filename="dl-schools.csv"', response["Content-Disposition"])
        (row,) = csv.DictReader(io.StringIO(response.content.decode("utf-8-sig")))
        self.assertEqual((row["source"], row["license"]), ("Schools", "ODbL"))
        self.assertEqual((row["lon"], row["lat"], row["name"]), ("12.3", "51.3", "Größe"))

    def test_csv_cells_cannot_become_spreadsheet_formulas(self):
        body = self.client.get(self.url, {"download": "csv"}).content.decode("utf-8-sig")
        self.assertIn("'=HYPERLINK(1)", body)
        self.assertNotIn("'-3", body)

    def test_geojson_names_its_sources(self):
        data = self.client.get(self.url, {"download": "geojson"}).json()
        self.assertEqual(data["metadata"]["sources"][0]["license"], "ODbL")
        self.assertEqual(len(data["features"]), 1)

    def test_unknown_or_foreign_source_is_not_found(self):
        for source in ("999999", "abc"):
            response = self.client.get(self.url, {"download": "csv", "source": source})
            self.assertEqual(response.status_code, 404)

    def test_disabled_source_is_not_downloadable(self):
        DataSource.objects.filter(pk=self.source.pk).update(is_enabled=False)
        response = self.client.get(self.url, {"download": "csv"})
        self.assertEqual(response.status_code, 404)
