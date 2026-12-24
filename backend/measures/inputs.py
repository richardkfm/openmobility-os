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

from dataclasses import dataclass, field

from datasets.models import DataSource, NormalizedFeatureSet

POOLED_LAYERS = {DataSource.LayerKind.ACCIDENTS}


@dataclass
class LayerInput:
    """One layer as an analysis sees it. Quacks like a ``NormalizedFeatureSet``."""

    layer_kind: str
    feature_collection: dict
    sources: list = field(default_factory=list)
    is_demo: bool = False

    @property
    def record_count(self) -> int:
        return len(self.feature_collection.get("features") or [])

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
        real = [e for e in entries if not _is_demo(e[0])]
        chosen = real or entries
        if kind not in POOLED_LAYERS:
            chosen = [max(chosen, key=lambda entry: len(entry[1]))]
        inputs.append(
            LayerInput(
                layer_kind=kind,
                feature_collection={
                    "type": "FeatureCollection",
                    "features": [f for _source, features in chosen for f in features],
                },
                sources=[source for source, _features in chosen],
                is_demo=not real,
            )
        )
    return inputs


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
