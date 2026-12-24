"""Which stored data an analysis may use, decided in one place.

The map can show anything an operator enables. A published number cannot: a
recommendation, a KPI or an area baseline has to come from data that is switched
on, that describes this city, and that means what the calculation assumes. The
rules for that live here so the dashboard, the API, the measures engine and the
area plans cannot drift apart:

* disabled sources are ignored;
* illustrative demo data is only used while a layer has nothing real, and is
  flagged so every page showing the result can say so;
* accident sources are pooled, because one source per year is the normal setup.
  Every other layer uses its richest single source — two sources of the same thing (stops
  from OpenStreetMap and from GTFS) describe the same objects twice;
* crowdsourced reports are not counted as recorded accidents. Near misses are
  valuable, but pooled with police records they would inflate the figures and
  duplicate the collisions both know about.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from django.db import connection

from datasets.models import DataSource, NormalizedFeatureSet

POOLED_LAYERS = {DataSource.LayerKind.ACCIDENTS}


@dataclass
class LayerInput:
    """One layer as an analysis sees it. Quacks like a ``NormalizedFeatureSet``."""

    layer_kind: str
    feature_collection: dict
    sources: list = field(default_factory=list)
    is_demo: bool = False
    # Set when only a part of the layer was loaded: how many records it has in all.
    total: int | None = None

    @property
    def features(self) -> list:
        return self.feature_collection.get("features") or []

    @property
    def record_count(self) -> int:
        return self.total if self.total is not None else len(self.features)

    def describe(self) -> dict:
        """JSON-safe record of where the numbers came from."""
        return {
            "layer_kind": self.layer_kind,
            "record_count": self.record_count,
            "is_demo": self.is_demo,
            "sources": [
                {
                    "id": s.pk,
                    "name": s.name,
                    "license": s.license,
                    "attribution": s.attribution,
                    "source_url": s.source_url,
                    "last_synced_at": s.last_synced_at.isoformat() if s.last_synced_at else None,
                }
                for s in self.sources
            ],
        }


class AnalysisInputs(list):
    """The workspace's layers, remembering which ones a rule actually asked for."""

    def __init__(self, items=()):
        super().__init__(items)
        self.used: set[str] = set()


def is_crowdsourced(feature) -> bool:
    return (feature.get("properties") or {}).get("data_origin") == "crowdsourced"


def _is_demo(source) -> bool:
    return source.provenance == DataSource.Provenance.ILLUSTRATIVE_DEMO


def _usable_features(feature_set) -> list:
    features = (feature_set.feature_collection or {}).get("features") or []
    if feature_set.layer_kind == DataSource.LayerKind.ACCIDENTS:
        features = [f for f in features if not is_crowdsourced(f)]
    return features


def _choose(layer_kind, entries, *, demo, size):
    """Which of a layer's sources count, and whether that leaves only demo data."""
    real = [e for e in entries if not demo(e)]
    chosen = real or entries
    if layer_kind not in POOLED_LAYERS:
        chosen = [max(chosen, key=size)]
    return chosen, not real


def analysis_inputs(workspace, layer_kinds=None) -> AnalysisInputs:
    """The layers an analysis of ``workspace`` may use, one entry per layer kind."""
    qs = (
        NormalizedFeatureSet.objects.filter(workspace=workspace, source__is_enabled=True)
        .select_related("source")
        .order_by("source_id")
    )
    if layer_kinds is not None:
        qs = qs.filter(layer_kind__in=list(layer_kinds))

    by_kind: dict[str, list] = {}
    for fs in qs:
        features = _usable_features(fs)
        if features:
            by_kind.setdefault(fs.layer_kind, []).append((fs.source, features))

    inputs = AnalysisInputs()
    for kind, entries in by_kind.items():
        chosen, is_demo = _choose(
            kind, entries, demo=lambda e: _is_demo(e[0]), size=lambda e: len(e[1])
        )
        inputs.append(
            LayerInput(
                layer_kind=kind,
                feature_collection={
                    "type": "FeatureCollection",
                    "features": [f for _source, features in chosen for f in features],
                },
                sources=[source for source, _features in chosen],
                is_demo=is_demo,
            )
        )
    return inputs


# Every position of a feature, tested against the box. Runs inside PostgreSQL so
# that one street does not pull a whole city's network into memory.
_NEAR_PATH = (
    '$.geometry.coordinates.** ? (@.type() == "array" && @[0].type() == "number" '
    "&& @[0] >= $west && @[0] <= $east && @[1] >= $south && @[1] <= $north)"
)
_NEAR_SQL = f"""
    SELECT fs.source_id, fs.layer_kind,
           jsonb_array_length(fs.feature_collection -> 'features'),
           (SELECT jsonb_agg(f)
              FROM jsonb_array_elements(fs.feature_collection -> 'features') f
             WHERE jsonb_path_exists(f, '{_NEAR_PATH}', %s::jsonb))
      FROM datasets_normalizedfeatureset fs
      JOIN datasets_datasource ds ON ds.id = fs.source_id
     WHERE fs.workspace_id = %s AND ds.is_enabled AND fs.layer_kind = ANY(%s)
       AND jsonb_typeof(fs.feature_collection -> 'features') = 'array'
     ORDER BY fs.source_id
"""


def nearby_inputs(workspace, layer_kinds, bbox) -> dict[str, LayerInput]:
    """Like :func:`analysis_inputs`, but only the features with a point in ``bbox``.

    ``bbox`` is ``(west, south, east, north)``. The same sources are chosen as
    for the whole layer, and ``record_count`` still describes the whole layer.
    A layer that is stored but empty here is present with no features; one that
    was never synced is absent.
    """
    pooled = [k for k in layer_kinds if k in POOLED_LAYERS]
    rest = [k for k in layer_kinds if k not in POOLED_LAYERS]
    west, south, east, north = bbox
    box = json.dumps({"west": west, "south": south, "east": east, "north": north})

    by_kind: dict[str, list] = {}
    with connection.cursor() as cursor:
        cursor.execute(_NEAR_SQL, [box, workspace.pk, rest])
        for source_id, kind, total, features in cursor.fetchall():
            if isinstance(features, str):
                features = json.loads(features)
            by_kind.setdefault(kind, []).append((source_id, total, features or []))

    sources = DataSource.objects.in_bulk({e[0] for es in by_kind.values() for e in es})
    out: dict[str, LayerInput] = {}
    for kind, entries in by_kind.items():
        # An empty source must not outrank one that has data, demo data included.
        chosen, is_demo = _choose(
            kind,
            [e for e in entries if e[1]] or entries,
            demo=lambda e: _is_demo(sources[e[0]]),
            size=lambda e: e[1],
        )
        out[kind] = LayerInput(
            layer_kind=kind,
            feature_collection={
                "type": "FeatureCollection",
                "features": [f for entry in chosen for f in entry[2]],
            },
            sources=[sources[entry[0]] for entry in chosen],
            is_demo=is_demo,
            total=sum(entry[1] for entry in chosen),
        )
    # Pooled layers need every record anyway: their period is part of the answer.
    if pooled:
        out.update({item.layer_kind: item for item in analysis_inputs(workspace, pooled)})
    return out


_FIND_SQL = """
    SELECT fs.source_id, fs.layer_kind,
           jsonb_array_length(fs.feature_collection -> 'features'),
           jsonb_path_query_first(
               fs.feature_collection,
               '$.features[*] ? (@.properties.osm_id == $num || @.properties.osm_id == $text)',
               %s::jsonb)
      FROM datasets_normalizedfeatureset fs
      JOIN datasets_datasource ds ON ds.id = fs.source_id
     WHERE fs.workspace_id = %s AND ds.is_enabled AND fs.layer_kind = ANY(%s)
       AND jsonb_typeof(fs.feature_collection -> 'features') = 'array'
     ORDER BY fs.source_id
"""


def find_by_osm_id(workspace, layer_kinds, osm_id: int) -> LayerInput | None:
    """The feature with this OpenStreetMap id, from the first kind that has it.

    Returns the layer it came from holding just that feature, or ``None``.
    """
    ids = json.dumps({"num": osm_id, "text": str(osm_id)})
    with connection.cursor() as cursor:
        cursor.execute(_FIND_SQL, [ids, workspace.pk, list(layer_kinds)])
        rows = [row for row in cursor.fetchall() if row[2]]
    sources = DataSource.objects.in_bulk({row[0] for row in rows})
    for kind in layer_kinds:
        entries = [row for row in rows if row[1] == kind]
        if not entries:
            continue
        (source_id, _kind, total, feature), *_rest = _choose(
            kind, entries, demo=lambda e: _is_demo(sources[e[0]]), size=lambda e: e[2]
        )[0]
        if feature is None:
            continue
        feature = json.loads(feature) if isinstance(feature, str) else feature
        return LayerInput(
            layer_kind=kind,
            feature_collection={"type": "FeatureCollection", "features": [feature]},
            sources=[sources[source_id]],
            is_demo=_is_demo(sources[source_id]),
            total=total,
        )
    return None


def displaced_demo_sources(workspace, layer_kind=None) -> set[int]:
    """Demo sources whose layer has real data by now, so nothing should show them.

    Decided by the same rule as the calculations: otherwise the map would keep
    drawing invented accidents next to the real ones the figures are based on.
    """
    enabled = NormalizedFeatureSet.objects.filter(workspace=workspace, source__is_enabled=True)
    if layer_kind is not None:
        enabled = enabled.filter(layer_kind=layer_kind)
    demo_value = DataSource.Provenance.ILLUSTRATIVE_DEMO
    demo = list(
        enabled.filter(source__provenance=demo_value).values_list("layer_kind", "source_id")
    )
    if not demo:
        return set()
    # Only the layers that have demo data are loaded; the others can be large.
    others = enabled.exclude(source__provenance=demo_value).filter(
        layer_kind__in={kind for kind, _pk in demo}
    )
    real = {fs.layer_kind for fs in others if _usable_features(fs)}
    return {pk for kind, pk in demo if kind in real}


def analysis_features(workspace, layer_kind) -> list:
    """Features of a single layer, under the same rules as :func:`analysis_inputs`."""
    for item in analysis_inputs(workspace, [layer_kind]):
        return item.feature_collection["features"]
    return []
