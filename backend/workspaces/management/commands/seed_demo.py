"""Idempotent demo seed command.

Reads YAML files under `config/workspaces/` and creates workspaces, goals,
data sources, and optionally pre-baked measures. Running it twice does not
duplicate data — it updates existing records.
"""

import json
from pathlib import Path

import yaml
from django.conf import settings
from django.contrib.gis.geos import GEOSGeometry, MultiPolygon, Point, Polygon
from django.core.management.base import BaseCommand

from datasets.models import DataSource, NormalizedFeatureSet
from datasets.views import _run_sync
from goals.indicators import is_vision_zero
from goals.models import AreaTarget, WorkspaceGoal
from measures.models import Measure, MeasureScore
from workspaces.models import FocusArea, Workspace
from workspaces.street_contacts import seed as seed_street_contacts


def _synced_record_count(source) -> int:
    """How many features this source already holds; 0 if it has never synced.

    Reads the count column rather than the stored ``feature_collection``, so
    asking the question never pulls a multi-megabyte GeoJSON blob out of the
    database.
    """
    return (
        NormalizedFeatureSet.objects.filter(source=source)
        .values_list("record_count", flat=True)
        .first()
        or 0
    )


class Command(BaseCommand):
    help = "Seed demo workspaces from config/workspaces/*.yaml (idempotent)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--only",
            default="",
            help="Comma-separated list of workspace slugs to seed (default: all)",
        )
        parser.add_argument(
            "--no-network",
            action="store_true",
            help=(
                "Skip syncing network-backed (OSM Overpass) sources. Use for "
                "fully offline seeding; manual demo data is still loaded."
            ),
        )
        parser.add_argument(
            "--resync",
            action="store_true",
            help=(
                "Re-fetch network-backed sources that already hold features. "
                "Without this they are left as they are, so repeated seeding "
                "stays cheap and does not hammer the Overpass API."
            ),
        )

    def handle(self, *args, **options):
        config_dir: Path = settings.REPO_ROOT / "config" / "workspaces"
        if not config_dir.exists():
            self.stdout.write(self.style.WARNING(f"No config dir at {config_dir}"))
            return

        only = {s.strip() for s in options["only"].split(",") if s.strip()}

        for path in sorted(config_dir.glob("*.yaml")):
            data = yaml.safe_load(path.read_text())
            slug = data["slug"]
            if only and slug not in only:
                continue
            self._seed_workspace(data, options, config_dir)

    def _seed_workspace(self, data: dict, options: dict, config_dir: Path):
        slug = data["slug"]
        self.stdout.write(f"→ Seeding workspace: {slug}")

        bounds = None
        center = None
        if "bounds" in data:
            b = data["bounds"]
            bounds = Polygon.from_bbox((b["west"], b["south"], b["east"], b["north"]))
        if "center" in data:
            c = data["center"]
            center = Point(c["lon"], c["lat"], srid=4326)
        elif bounds:
            b = data["bounds"]
            center = Point((b["west"] + b["east"]) / 2, (b["south"] + b["north"]) / 2, srid=4326)

        ws, _ = Workspace.objects.update_or_create(
            slug=slug,
            defaults={
                "name": data["name"],
                "kind": data.get("kind", Workspace.Kind.CITY),
                "country_code": data.get("country_code", "DE"),
                "region": data.get("region", ""),
                "language_code": data.get("language_code", "de"),
                "timezone": data.get("timezone", "Europe/Berlin"),
                "population": data.get("population"),
                "area_km2": data.get("area_km2"),
                "description_de": data.get("description_de", ""),
                "description_en": data.get("description_en", ""),
                "is_demo": data.get("is_demo", True),
                "is_active": True,
                "bounds": bounds,
                "center": center,
                "default_zoom": data.get("default_zoom", 12),
                "scoring_weights": data.get("scoring_weights", {}),
            },
        )

        if data.get("street_contacts"):
            seed_street_contacts(ws, data["street_contacts"])

        for g in data.get("goals", []):
            WorkspaceGoal.objects.update_or_create(
                workspace=ws,
                code=g["code"],
                defaults={
                    "title_de": g.get("title_de", ""),
                    "title_en": g.get("title_en", ""),
                    "target_value": g.get("target_value"),
                    "current_value": g.get("current_value"),
                    "unit": g.get("unit", ""),
                    "direction": g.get("direction", "increase"),
                    "deadline_year": g.get("deadline_year"),
                    "rationale_de": g.get("rationale_de", ""),
                    "rationale_en": g.get("rationale_en", ""),
                    "source_url": g.get("source_url", ""),
                },
            )

        for ds in data.get("data_sources", []):
            ds_config = ds.get("config", {})
            # A manual source may keep its FeatureCollection in a sibling GeoJSON
            # file (resolved relative to the workspace config dir) instead of
            # inlining it in the YAML — useful for vendored real-data snapshots
            # that are too large to read inline. The file is baked into the
            # source config at seed time so the source stays self-contained.
            fc_file = ds_config.get("feature_collection_file")
            if fc_file:
                fc_path = config_dir / fc_file
                ds_config = {k: v for k, v in ds_config.items() if k != "feature_collection_file"}
                ds_config["feature_collection"] = json.loads(fc_path.read_text())
            source, _ = DataSource.objects.update_or_create(
                workspace=ws,
                name=ds["name"],
                defaults={
                    "source_type": ds["source_type"],
                    "layer_kind": ds.get("layer_kind", DataSource.LayerKind.CUSTOM),
                    "config": ds_config,
                    "license": ds.get("license", ""),
                    "attribution": ds.get("attribution", ""),
                    "source_url": ds.get("source_url", ""),
                    # Honest "is this real?" flag, defaulting to a live source.
                    # Demo configs mark placeholder layers as illustrative_demo
                    # and vendored official copies as official_snapshot.
                    "provenance": ds.get("provenance", DataSource.Provenance.LIVE),
                },
            )
            # Auto-sync offline (manual) sources so their data is immediately
            # available on the map without a manual sync step. These are read
            # from files shipped with the release, so they are free to repeat
            # and are deliberately NOT skipped when data already exists: that
            # is what lets an upgrade pick up corrected demo fixtures.
            if source.source_type == DataSource.SourceType.MANUAL:
                success, msg = _run_sync(source)
                style = self.style.SUCCESS if success else self.style.WARNING
                self.stdout.write(style(f"     sync {source.name}: {msg}"))
            # Also sync the live street/bike network sources the "Density lines"
            # accident view and cycling-gap analysis depend on, plus the
            # climate-readiness layers (trees, green, water, sealed surfaces)
            # that feed the climate story views and heat-vulnerability rule, so
            # the features are usable straight after seeding. These hit the
            # network (Overpass), so a failure only warns — the rest of the demo
            # still seeds fine.
            elif (
                not options.get("no_network")
                and source.source_type == DataSource.SourceType.OSM_OVERPASS
                and source.layer_kind
                in (
                    DataSource.LayerKind.STREETS,
                    DataSource.LayerKind.STREETS_WITH_SPEED,
                    DataSource.LayerKind.BIKE_NETWORK,
                    DataSource.LayerKind.DEDICATED_BIKE_NETWORK,
                    DataSource.LayerKind.TREES,
                    DataSource.LayerKind.GREEN_AREAS,
                    DataSource.LayerKind.WATER_BODIES,
                    DataSource.LayerKind.SEALED_SURFACES,
                    # The street-space layers (street_parking, car_lanes,
                    # obstacles) and the pedestrian-space ones (footways,
                    # parking_lots) are deliberately NOT in this list. They are
                    # the heaviest Overpass queries in the catalogue — car_lanes
                    # alone pulls every street in the bounding box with full
                    # geometry, and footways pulls every street carrying a
                    # sidewalk tag on top of every path — and syncing them on
                    # every container start hammered Overpass and left the
                    # workspace carrying tens of thousands of extra features
                    # nobody had asked for. The sources are still seeded; run
                    # `sync` on them, or `generate_area_plan`, when a plan or a
                    # map view actually needs them.
                )
            ):
                # Overpass is a shared, rate-limited public service and this
                # command runs on every container start. Re-fetching a layer
                # already sitting in the database bought nothing and cost a
                # great deal: the restart spent minutes on network calls before
                # gunicorn could bind — during which the site is down — and the
                # repeated requests earned 429s and 504s that wiped out layers
                # which had synced perfectly well the first time. So a source
                # that already holds features is left alone. `--resync` asks
                # for the refresh deliberately, and a source that synced zero
                # features is retried, because nothing is not data.
                already = 0 if options.get("resync") else _synced_record_count(source)
                if already:
                    self.stdout.write(
                        f"     sync {source.name}: skipped, {already} features "
                        f"already present (--resync to refresh)"
                    )
                else:
                    success, msg = _run_sync(source)
                    style = self.style.SUCCESS if success else self.style.WARNING
                    self.stdout.write(style(f"     sync {source.name}: {msg}"))

        # Optional focus areas with their targets. Generic loader — a config
        # without this block seeds exactly as before. Plans are not built here
        # because they need synced feature data; run `generate_area_plan`.
        for fa in data.get("focus_areas", []):
            geometry = fa.get("geometry")
            if not geometry:
                self.stdout.write(
                    self.style.WARNING(f"     focus area {fa.get('slug')}: no geometry, skipped")
                )
                continue
            geom = GEOSGeometry(json.dumps(geometry), srid=4326)
            if geom.geom_type == "Polygon":
                geom = MultiPolygon(geom, srid=4326)
            area, _ = FocusArea.objects.update_or_create(
                workspace=ws,
                slug=fa["slug"],
                defaults={
                    "name": fa.get("name", fa["slug"]),
                    "geometry": geom,
                    "origin": fa.get("origin", FocusArea.Origin.DRAWN),
                    "origin_ref": fa.get("origin_ref", ""),
                    "description_de": fa.get("description_de", ""),
                    "description_en": fa.get("description_en", ""),
                },
            )
            target_cfg = fa.get("target")
            if not target_cfg:
                continue
            indicator = target_cfg["indicator"]
            # AreaTarget.clean() refuses a non-zero target on an indicator that
            # counts people killed or seriously injured, so a seed config cannot
            # smuggle in a "90 % fewer deaths" goal either.
            code = target_cfg.get("code", "primary")
            target = AreaTarget.objects.filter(focus_area=area, code=code).first()
            if target is None:
                target = AreaTarget(focus_area=area, code=code)
            target.workspace = ws
            target.indicator = indicator
            default_mode = (
                AreaTarget.TargetMode.ZERO
                if is_vision_zero(indicator)
                else AreaTarget.TargetMode.ABSOLUTE
            )
            target.target_mode = target_cfg.get("target_mode", default_mode)
            target.target_value = 0 if is_vision_zero(indicator) else target_cfg.get("target_value")
            target.unit = target_cfg.get("unit", "")
            target.deadline_year = target_cfg.get("deadline_year")
            target.rationale_de = target_cfg.get("rationale_de", "")
            target.rationale_en = target_cfg.get("rationale_en", "")
            target.save()

        for m in data.get("measures", []):
            measure, _ = Measure.objects.update_or_create(
                workspace=ws,
                slug=m["slug"],
                defaults={
                    "category": m.get("category", Measure.Category.OTHER),
                    "title_de": m.get("title_de", ""),
                    "title_en": m.get("title_en", ""),
                    "summary_de": m.get("summary_de", ""),
                    "summary_en": m.get("summary_en", ""),
                    "description_de_md": m.get("description_de_md", ""),
                    "description_en_md": m.get("description_en_md", ""),
                    "effort_level": m.get("effort_level", Measure.EffortLevel.MEDIUM),
                    "status": m.get("status", Measure.Status.PROPOSED),
                    "is_auto_generated": False,
                    "evidence": m.get("evidence", {}),
                },
            )
            for dim, payload in (m.get("scores") or {}).items():
                MeasureScore.objects.update_or_create(
                    measure=measure,
                    dimension=dim,
                    defaults={
                        "raw_value": payload["raw"],
                        "display_value": payload.get("display", round(payload["raw"] * 100, 1)),
                        "confidence": payload.get("confidence", "medium"),
                        "rationale_de": payload.get("rationale_de", ""),
                        "rationale_en": payload.get("rationale_en", ""),
                        "sources": payload.get("sources", []),
                    },
                )

        self.stdout.write(self.style.SUCCESS(f"   ✓ {slug} done."))
