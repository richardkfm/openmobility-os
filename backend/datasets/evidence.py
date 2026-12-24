"""One vocabulary for how well a figure is supported, used on every page.

Four words, always next to the figure they describe:

* ``measured`` — counted, surveyed or recorded in a named source;
* ``modelled`` — calculated with at least one assumption or estimate;
* ``example``  — based on made-up demonstration data, never quotable;
* ``unknown``  — nobody has recorded it.

A result is only as good as its weakest input: one example record makes the
whole result an example, one assumption makes it modelled. :func:`combine` is
the single place that rule lives, so no page can quietly be more generous than
another.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from django.urls import reverse
from django.utils.dateparse import parse_datetime
from django.utils.translation import gettext as _

from .models import DataSource

MEASURED = "measured"
MODELLED = "modelled"
EXAMPLE = "example"
UNKNOWN = "unknown"
LEVELS = (MEASURED, MODELLED, EXAMPLE, UNKNOWN)


def combine(*levels: str) -> str:
    """The level of a result built from inputs with ``levels``.

    ``unknown`` inputs do not lower a result that others support — what is
    missing is named in the text instead. With no known input there is no
    result, so the answer is ``unknown``.
    """
    for level in (EXAMPLE, MODELLED, MEASURED):
        if level in levels:
            return level
    return UNKNOWN


def level_label(level: str) -> str:
    return {
        MEASURED: _("Measured"),
        MODELLED: _("Modelled"),
        EXAMPLE: _("Example"),
    }.get(level, _("Unknown"))


def level_hint(level: str) -> str:
    return {
        MEASURED: _("Counted, surveyed or recorded in the named source."),
        MODELLED: _("Calculated with at least one assumption or estimate."),
        EXAMPLE: _("Made-up data that shows how the page works. Do not quote it."),
    }.get(level, _("Nobody has recorded this yet."))


@dataclass
class Evidence:
    """What stands behind one figure, ready for a template or the API."""

    level: str
    # How the figure came about, in one or two sentences.
    method: str = ""
    # A short remark worth showing without opening the details.
    note: str = ""
    sources: list[dict] = field(default_factory=list)
    record_count: int | None = None
    as_of: datetime | None = None
    limits: list[str] = field(default_factory=list)
    assumptions: list[str] = field(default_factory=list)
    downloads: list[dict] = field(default_factory=list)

    @property
    def label(self) -> str:
        return level_label(self.level)

    @property
    def hint(self) -> str:
        return level_hint(self.level)

    @property
    def quotable(self) -> bool:
        return self.level in (MEASURED, MODELLED)

    @property
    def has_details(self) -> bool:
        return bool(self.method or self.sources or self.limits or self.assumptions)

    def as_dict(self) -> dict:
        return {
            "level": self.level,
            "label": self.label,
            "method": self.method,
            "note": self.note,
            "record_count": self.record_count,
            "as_of": self.as_of.isoformat() if self.as_of else None,
            "sources": self.sources,
            "limits": self.limits,
            "assumptions": self.assumptions,
            "downloads": self.downloads,
        }


def layer_limits(layer_kind: str) -> list[str]:
    """What a layer of this kind cannot show, whatever its source."""
    kinds = DataSource.LayerKind
    osm = _("Recorded by volunteers in OpenStreetMap; a missing entry does not mean it is absent.")
    texts = {
        kinds.ACCIDENTS.value: [
            _("Only crashes the police recorded. Many falls and near misses are never reported."),
            _("Few crashes can also mean that people avoid the place."),
        ],
        "street_parking": [
            _("Shows where parking is allowed, not how many cars are there."),
            osm,
        ],
        "obstacles": [_("The list of obstacles is known to be incomplete.")],
        "transit_stops": [_("Shows the planned timetable, not delays or cancelled trips.")],
        "transit_coverage": [_("Straight-line distance; real walking routes are longer.")],
    }
    for kind in (
        "streets_with_speed",
        "streets",
        "car_lanes",
        "footways",
        "pedestrian_crossings",
        "dedicated_bike_network",
    ):
        texts[kind] = [osm]
    return texts.get(layer_kind, [])


def _oldest(values) -> datetime | None:
    parsed = [parse_datetime(v) if isinstance(v, str) else v for v in values if v]
    known = [v for v in parsed if v is not None]
    return min(known) if known else None


def from_inputs(
    inputs,
    *,
    workspace_slug: str = "",
    modelled: bool = False,
    method: str = "",
    note: str = "",
    limits: list[str] | None = None,
    assumptions: list[str] | None = None,
    with_layer_limits: bool = True,
) -> Evidence:
    """Evidence for a figure calculated from ``inputs``.

    Accepts ``LayerInput`` objects or the dictionaries their ``describe()``
    stores with a measure, so a page rendered months later says the same thing
    as the run that produced the number.
    """
    items = [i if isinstance(i, dict) else i.describe() for i in inputs if i]
    sources, seen = [], set()
    for item in items:
        for source in item.get("sources") or []:
            key = source.get("id") or source.get("name")
            if key not in seen:
                seen.add(key)
                sources.append(source)

    all_limits = list(limits or [])
    if with_layer_limits:
        for item in items:
            all_limits += [t for t in layer_limits(item["layer_kind"]) if t not in all_limits]

    levels = [EXAMPLE if item.get("is_demo") else MEASURED for item in items]
    if modelled and items:
        levels.append(MODELLED)
    downloads = []
    if workspace_slug:
        labels = dict(DataSource.LayerKind.choices)
        for item in items:
            url = reverse("api_workspace_layer", args=[workspace_slug, item["layer_kind"]])
            downloads.append(
                {
                    "layer_kind": item["layer_kind"],
                    "label": str(labels.get(item["layer_kind"], item["layer_kind"])),
                    "csv": f"{url}?download=csv",
                    "geojson": f"{url}?download=geojson",
                }
            )
    return Evidence(
        level=combine(*levels),
        method=method,
        note=note,
        sources=sources,
        record_count=sum(item.get("record_count") or 0 for item in items) if items else None,
        as_of=_oldest(s.get("last_synced_at") for s in sources),
        limits=all_limits,
        assumptions=list(assumptions or []),
        downloads=downloads,
    )


def provenance_level(provenance: str) -> str:
    """The evidence level of a source or layer from its stored provenance.

    Accepts both the model's value and the short badge level the map uses.
    """
    if provenance in (DataSource.Provenance.ILLUSTRATIVE_DEMO, "demo"):
        return EXAMPLE
    return MEASURED


def measure_evidence(measure, scores=None) -> Evidence:
    """How well a measure's priority is supported.

    A priority weighs nine scores against each other, so it is never more than
    modelled. Measures a demo workspace ships with were written to show the
    page, which makes their scores examples.
    """
    inputs = (measure.evidence or {}).get("data_inputs", [])
    scores = list(measure.scores.all()) if scores is None else scores
    fixed = [s for s in scores if s.is_assumption]
    method = _("Nine scores from 0 to 100, weighted as shown on the methodology page.")
    assumptions = []
    if fixed:
        assumptions.append(
            _("Fixed value, not calculated for this place: %(names)s.")
            % {"names": ", ".join(str(s.get_dimension_display()) for s in fixed)}
        )
    if inputs:
        return from_inputs(
            inputs,
            workspace_slug=measure.workspace.slug,
            modelled=True,
            method=method,
            assumptions=assumptions,
        )
    if measure.workspace.is_demo and not measure.is_auto_generated:
        return Evidence(
            level=EXAMPLE,
            method=_("Sample measure with scores entered by hand. No stored data stands behind it."),
        )
    if not scores:
        return Evidence(level=UNKNOWN)
    return Evidence(
        level=MODELLED,
        method=method,
        assumptions=assumptions,
        limits=[_("The scores were entered by hand; the page does not know what they rest on.")],
    )


def score_evidence(score, *, uses_example_data: bool = False) -> Evidence:
    """One of a measure's nine scores."""
    if score.is_assumption:
        return Evidence(level=MODELLED, note=_("fixed value"))
    if uses_example_data:
        return Evidence(level=EXAMPLE)
    if score.confidence == "high":
        return Evidence(level=MEASURED)
    return Evidence(level=MODELLED, note=_("little data") if score.confidence == "low" else "")


def goal_evidence(goal) -> Evidence:
    """Today's value of a goal, which someone typed in rather than calculated."""
    if goal.current_value is None:
        return Evidence(level=UNKNOWN)
    if goal.workspace.is_demo:
        return Evidence(level=EXAMPLE, note=_("check before quoting"))
    if goal.source_url:
        return Evidence(level=MEASURED)
    return Evidence(level=UNKNOWN, note=_("no source given"))


def layer_evidence_map(workspace) -> dict[str, Evidence]:
    """Evidence per layer kind, from the sources that delivered data.

    Reads the source records only, never the features, so a page can list every
    layer without loading a city's worth of geometry. A layer drawn from several
    sources is as weak as its weakest one.
    """
    from measures.inputs import displaced_demo_sources  # noqa: PLC0415 — avoids a cycle

    from .readiness import _delivering_sources  # noqa: PLC0415 — avoids a cycle

    displaced = displaced_demo_sources(workspace)
    by_kind: dict[str, list] = {}
    for source in _delivering_sources(workspace).order_by("name"):
        if source.pk not in displaced:
            by_kind.setdefault(source.layer_kind, []).append(source)
    return {
        kind: Evidence(
            level=combine(*(provenance_level(s.provenance) for s in sources)),
            sources=[{"id": s.pk, "name": s.name} for s in sources],
            record_count=sum(s.record_count or 0 for s in sources),
            as_of=_oldest(s.last_synced_at for s in sources),
        )
        for kind, sources in by_kind.items()
    }
