"""GeoJSON feature API consumed by MapLibre on the workspace map page."""

import json
from datetime import timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.http import Http404, JsonResponse
from django.utils import timezone
from django.views.decorators.cache import cache_page
from django.views.decorators.http import require_GET

from core.utils import get_active_workspace
from goals.indicators import label_for as indicator_label
from datasets.evidence import layer_evidence_map, measure_evidence
from datasets.mobility_gaps import compute_gap_grid
from datasets.models import DataSource, MobilitySnapshot, NormalizedFeatureSet
from measures.accident_density import compute_density_lines
from measures import parking_estimate
from measures import street_space
from measures import walkability
from measures.inputs import analysis_features, displaced_demo_sources
from measures.models import MeasureScore
from measures.scoring import compute_priority_score

from .exports import layer_download


def _features_for_kind(ws, layer_kind):
    """Aggregate features across all enabled sources of a layer kind."""
    feature_sets = NormalizedFeatureSet.objects.filter(
        workspace=ws, layer_kind=layer_kind, source__is_enabled=True
    ).exclude(source_id__in=displaced_demo_sources(ws, layer_kind))
    features: list = []
    for fs in feature_sets:
        fc = fs.feature_collection or {}
        features.extend(fc.get("features") or [])
    return features


def _synced_features_for_kind(ws, layer_kind):
    """Features for a layer kind, or ``None`` when the workspace has not synced it.

    ``_features_for_kind`` cannot tell "no source configured" from "a source
    that returned nothing", and for the walking score that difference decides
    whether a factor is silence or a reading. Checking for an enabled source
    first is what keeps the two apart.
    """
    exists = NormalizedFeatureSet.objects.filter(
        workspace=ws, layer_kind=layer_kind, source__is_enabled=True
    ).exists()
    if not exists:
        return None
    return _features_for_kind(ws, layer_kind)


def _csv_param(request, name):
    """Parse a comma-separated query param into a list (empty → None)."""
    raw = (request.GET.get(name) or "").strip()
    if not raw:
        return None
    return [v.strip() for v in raw.split(",") if v.strip()]


@require_GET
@cache_page(30)
def workspace_layer(request, workspace_slug: str, layer_kind: str):
    ws = get_active_workspace(workspace_slug)
    download = request.GET.get("download")
    if download in ("csv", "geojson"):
        # Downloadable files carry source and licence; ``source`` narrows the
        # file to one data source of the layer.
        sets = NormalizedFeatureSet.objects.filter(
            workspace=ws, layer_kind=layer_kind, source__is_enabled=True
        ).select_related("source")
        source_id = request.GET.get("source", "")
        if source_id:
            sets = sets.filter(source_id=source_id) if source_id.isdigit() else sets.none()
        sets = list(sets)
        if not sets:
            raise Http404
        return layer_download(ws, layer_kind, sets, download)
    # Multiple data sources can publish into the same layer kind (e.g. one
    # Unfallatlas datasource per year). Aggregate across all feature sets so
    # the map sees a single FeatureCollection per layer.
    # Disabled sources (is_enabled=False) are excluded from map rendering.
    features = _features_for_kind(ws, layer_kind)
    basis = layer_evidence_map(ws).get(layer_kind)
    return JsonResponse(
        {
            "type": "FeatureCollection",
            "evidence_level": basis.level if basis else "unknown",
            "features": features,
        }
    )


@require_GET
@cache_page(300)
def accident_density_view(request, workspace_slug: str):
    """Streets coloured by severity-weighted accident density (Unfallatlas-style).

    Snaps accident points to the workspace street network and returns one
    coloured LineString per street that received matching accidents. The
    aggregation depends on the active filters, so unlike the circle/heatmap
    layers this is recomputed server-side per filter combination (cached for
    5 minutes, keyed on the querystring). Filters: ``years``, ``severity``,
    ``modes`` — all comma-separated; empty means "all". The ``modes`` filter
    (e.g. ``cyclist``) drives the aggregation here, which is what powers the
    cycling-infrastructure-gap workflow.
    """
    ws = get_active_workspace(workspace_slug)
    accidents = analysis_features(ws, "accidents")
    streets = _features_for_kind(ws, "streets_with_speed") or _features_for_kind(
        ws, "streets"
    )

    center = ws.center
    center_lonlat = (center.x, center.y) if center else (0.0, 0.0)

    fc = compute_density_lines(
        accidents,
        streets,
        center_lonlat=center_lonlat,
        years=[y for y in _csv_param(request, "years") or [] if y.isdecimal()] or None,
        severities=_csv_param(request, "severity"),
        modes=_csv_param(request, "modes"),
    )
    return JsonResponse(fc)


@require_GET
@cache_page(300)
def parked_cars_view(request, workspace_slug: str):
    """Estimated parked cars — the space the city gives to cars at rest.

    Fills kerbside parking and off-street car parks with individual car
    positions, so a claim about how much room parking takes can be counted
    rather than asserted. Surveyed and modelled cars are returned in the same
    collection but are labelled apart on every feature and counted apart in
    ``counts``: a guess is never passed off as a survey.

    Query parameters (all optional):
        ``include``  — comma list of ``surveyed`` / ``modelled``; default both.
        ``access``   — comma list of car-park access classes
                       (``public``, ``customers``, ``private``, ``unknown``);
                       default all. Kerbside parking is public by definition
                       and is unaffected by this filter.
        ``format``   — ``density`` keeps the source geometry: each kerb as
                       its street with the side and orientation of its bays,
                       each car park as its footprint, with cars per 100 m of
                       kerb / per 1000 m2 of car park and a ``drawing`` block
                       giving the bay geometry. This is what the map draws, as
                       bands of cars at true scale, at every zoom.
                       ``symbols`` (default) draws one point per car instead,
                       for API consumers that want individual positions.

    Above ``MAX_SYMBOLS`` points the symbol output is thinned and every
    remaining point carries how many cars it stands for, with the same figure
    repeated at collection level so a consumer can say so. A thinned map that
    claims one symbol per car would be a lie, which is one reason the map
    itself draws the density form.
    """
    ws = get_active_workspace(workspace_slug)

    kerb = _features_for_kind(ws, "street_parking")
    lots = _features_for_kind(ws, "parking_lots")
    # Whichever street network this workspace has synced. `streets_with_speed`
    # and `streets` are the light, auto-synced ones; `car_lanes` is the heavy
    # street-space layer and is only reached for if neither is present.
    streets = (
        _features_for_kind(ws, "streets_with_speed")
        or _features_for_kind(ws, "streets")
        or _features_for_kind(ws, "car_lanes")
    )

    include = _csv_param(request, "include") or list(parking_estimate.BASES)
    include = [
        v for v in include if v in parking_estimate.BASES
    ] or list(parking_estimate.BASES)
    access = _csv_param(request, "access")
    if access:
        access = [v for v in access if v in parking_estimate.ACCESS_CLASSES] or None

    params = parking_estimate.params_for(ws)
    street_params = street_space.params_for(ws)

    if (request.GET.get("format") or "").strip() == "density":
        fc = parking_estimate.build_parking_density(
            kerb_features=kerb,
            lot_features=lots,
            street_features=streets,
            params=params,
            street_params=street_params,
            include=include,
            access=access,
        )
        fc["format"] = "density"
        return JsonResponse(fc)

    center = ws.center
    fc = parking_estimate.build_parked_cars(
        center_lonlat=(center.x, center.y) if center else (0.0, 0.0),
        kerb_features=kerb,
        lot_features=lots,
        street_features=streets,
        params=params,
        street_params=street_params,
        include=include,
        access=access,
    )
    fc["format"] = "symbols"
    return JsonResponse(fc)


@require_GET
@cache_page(300)
def walkability_view(request, workspace_slug: str):
    """Every street scored for walking, with the working shown.

    Each street comes back with a named class — comfortable, usable, tight,
    hostile, or ``unknown`` — plus the two component bands the popup reads out,
    the coverage the class rests on, and a ``unknowns`` list naming every factor
    the data could not speak to. The 0-100 numbers travel with it because
    CLAUDE.md principle 3 requires the calculation to be auditable; the map
    never draws them.

    A workspace with only a street network still gets a full collection back,
    every street classed ``unknown``. That is the honest answer and an argument
    for syncing the pedestrian layers — an error would just hide the gap.

    Query parameters (all optional):
        ``mode``     — ``classes`` (default) or ``space_split``, which reports
                       how each street's width divides between parked cars and
                       people on foot.
        ``classes``  — comma list of classes to return. The collection's
                       ``counts`` still describe the whole network, so a legend
                       can say how much the filter is hiding.
    """
    ws = get_active_workspace(workspace_slug)

    # The same street-network fallback chain the parked-car view uses, so both
    # halves of the Parking vs Walking view describe the same streets.
    streets = (
        _features_for_kind(ws, "streets_with_speed")
        or _features_for_kind(ws, "streets")
        or _features_for_kind(ws, "car_lanes")
    )

    mode = (request.GET.get("mode") or "").strip() or "classes"
    wanted = _csv_param(request, "classes")
    if wanted:
        valid = (*walkability.WALK_CLASSES, walkability.UNKNOWN_CLASS)
        wanted = [c for c in wanted if c in valid] or None

    center = ws.center
    fc = walkability.build_walkability(
        center_lonlat=(center.x, center.y) if center else (0.0, 0.0),
        street_features=streets,
        # `None` where the layer is not synced at all — the scorer reads that
        # as silence rather than as a surveyed absence.
        footway_features=_synced_features_for_kind(ws, "footways"),
        crossing_features=_synced_features_for_kind(ws, "pedestrian_crossings"),
        obstacle_features=_synced_features_for_kind(ws, "obstacles"),
        parking_features=_synced_features_for_kind(ws, "street_parking"),
        params=walkability.params_for(ws),
        street_params=street_space.params_for(ws),
        mode=mode,
        classes=wanted,
    )
    return JsonResponse(fc)


@require_GET
def workspace_measures_geojson(request, workspace_slug: str):
    ws = get_active_workspace(workspace_slug)
    lang = getattr(request, "LANGUAGE_CODE", "de")
    weights = ws.scoring_weights or {}
    features = []
    measures = ws.measures.exclude(geometry__isnull=True).select_related("workspace")
    for m in measures.prefetch_related("scores"):
        features.append(
            {
                "type": "Feature",
                "geometry": json.loads(m.geometry.geojson),
                "properties": {
                    "slug": m.slug,
                    "title": m.title_localized(lang),
                    "summary": m.summary_localized(lang),
                    "category": m.category,
                    "effort_level": m.effort_level,
                    "status": m.status,
                    "priority_score": compute_priority_score(m, weights),
                    "evidence_level": measure_evidence(m).level,
                },
            }
        )
    return JsonResponse({"type": "FeatureCollection", "features": features})


def _parse_int_range(raw: str | None, lo: int, hi: int) -> set[int] | None:
    """Parse ``"7-9"`` or ``"1,3,5"`` into a set of ints within ``[lo, hi]``.

    Returns ``None`` for an empty/absent value (meaning "no filter").
    """
    raw = (raw or "").strip()
    if not raw:
        return None
    out: set[int] = set()
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            a, _, b = part.partition("-")
            try:
                start, end = int(a), int(b)
            except ValueError:
                continue
            out.update(range(max(min(start, end), lo), min(max(start, end), hi) + 1))
        else:
            try:
                v = int(part)
            except ValueError:
                continue
            if lo <= v <= hi:
                out.add(v)
    return out or None


@require_GET
@cache_page(120)
def shared_mobility_gaps_view(request, workspace_slug: str):
    """Temporal availability / gap grid for a shared-mobility source.

    Aggregates the :class:`MobilitySnapshot` history recorded by the
    ``collect_mobility_snapshots`` command into a grid of cells, each carrying
    a ``gap_rate`` (fraction of the time window the cell had no available
    vehicle) plus mean/peak counts. Colour the result by ``gap_rate`` to see
    where shared vehicles are reliably available versus where the persistent
    pick-up gaps are.

    Query parameters (all optional):
        ``source``        — DataSource pk; defaults to the most recently
                            sampled shared-mobility source in the workspace.
        ``days``          — look-back window in days (default 7, max 90).
        ``hours``         — hour-of-day filter in workspace local time,
                            e.g. ``7-9`` (morning peak) or ``0,1,2``.
        ``weekdays``      — ISO weekday filter, 1=Mon … 7=Sun, e.g. ``1-5``.
        ``form_factors``  — comma list, e.g. ``car`` or ``bicycle,scooter``.
    """
    ws = get_active_workspace(workspace_slug)

    shared_kinds = [
        DataSource.LayerKind.SHARED_VEHICLES,
        DataSource.LayerKind.SHARED_STATIONS,
    ]

    source = None
    source_id = (request.GET.get("source") or "").strip()
    if source_id.isdigit():
        source = ws.data_sources.filter(
            pk=int(source_id), layer_kind__in=shared_kinds
        ).first()
    if source is None:
        latest = (
            MobilitySnapshot.objects.filter(
                workspace=ws, source__layer_kind__in=shared_kinds
            )
            .order_by("-captured_at")
            .first()
        )
        source = latest.source if latest else None

    empty = {"type": "FeatureCollection", "features": [], "samples": 0}
    if source is None:
        return JsonResponse({**empty, "message": "No shared-mobility snapshots yet."})

    try:
        days = max(1, min(int(request.GET.get("days", 7)), 90))
    except ValueError:
        days = 7
    since = timezone.now() - timedelta(days=days)

    hours = _parse_int_range(request.GET.get("hours"), 0, 23)
    weekdays = _parse_int_range(request.GET.get("weekdays"), 1, 7)
    factors_raw = (request.GET.get("form_factors") or "").strip()
    form_factors = (
        [f.strip() for f in factors_raw.split(",") if f.strip()] or None
    )

    try:
        tz = ZoneInfo(ws.timezone) if ws.timezone else timezone.get_current_timezone()
    except (ZoneInfoNotFoundError, ValueError):
        tz = timezone.get_current_timezone()

    snapshots = list(
        MobilitySnapshot.objects.filter(
            source=source, captured_at__gte=since
        ).order_by("-captured_at")
    )
    if not snapshots:
        return JsonResponse({**empty, "source": source.pk})

    # Cell keys only line up across snapshots that share a grid resolution.
    # Pin to the most recent snapshot's grid and drop any with a different one
    # (e.g. taken before the operator changed --cell-size).
    lon_step = snapshots[0].lon_step
    lat_step = snapshots[0].lat_step

    grids = []
    for snap in snapshots:
        if snap.lon_step != lon_step or snap.lat_step != lat_step:
            continue
        local = snap.captured_at.astimezone(tz)
        if hours is not None and local.hour not in hours:
            continue
        if weekdays is not None and local.isoweekday() not in weekdays:
            continue
        grids.append(snap.cell_counts or {})

    fc = compute_gap_grid(grids, lon_step, lat_step, form_factors=form_factors)
    fc["source"] = source.pk
    fc["source_name"] = source.name
    fc["window_days"] = days
    return JsonResponse(fc)


@require_GET
@cache_page(60)
def district_scores_view(request, workspace_slug: str):
    """Districts coloured by aggregate measure priority.

    The ``dimension`` query parameter selects a single scoring dimension
    (e.g. ``safety``, ``climate``). Omit it or pass an unknown value to use
    the workspace-weighted overall priority score.
    """
    ws = get_active_workspace(workspace_slug)
    dimension = (request.GET.get("dimension") or "").strip()
    valid_dims = {d for d, _ in MeasureScore.Dimension.choices}
    if dimension not in valid_dims:
        dimension = ""

    weights = ws.scoring_weights or {}
    features = []

    for district in ws.districts.all():
        if district.geometry is None:
            continue

        measures = list(district.measures.prefetch_related("scores").all())

        # ``None`` means "nothing known here", which is not the same as a low score.
        if not measures:
            score = None
            measure_count = 0
        elif dimension:
            vals = []
            for m in measures:
                for s in m.scores.all():
                    if s.dimension == dimension:
                        vals.append(s.display_value)
                        break
            score = round(sum(vals) / len(vals), 1) if vals else None
            measure_count = len(measures)
        else:
            scores_list = [compute_priority_score(m, weights) for m in measures]
            score = round(sum(scores_list) / len(scores_list), 1) if scores_list else None
            measure_count = len(measures)

        features.append(
            {
                "type": "Feature",
                "geometry": json.loads(district.geometry.geojson),
                "properties": {
                    "district_name": district.name,
                    "score": score,
                    "measure_count": measure_count,
                },
            }
        )

    return JsonResponse({"type": "FeatureCollection", "features": features})


@require_GET
@cache_page(60)
def focus_areas_view(request, workspace_slug: str):
    """Focus areas of a workspace as GeoJSON, with their target status.

    Public, like every read endpoint. ``residual_absolute`` is exposed next to
    the percentage so a consumer of this API cannot render progress without the
    number of people still expected to be harmed.
    """
    ws = get_active_workspace(workspace_slug)
    lang = getattr(request, "LANGUAGE_CODE", "de")

    features = []
    for area in ws.focus_areas.prefetch_related("targets__plans"):
        target = area.current_target
        plan = target.plans.first() if target else None
        projection = (plan.projection or {}) if plan else {}
        features.append(
            {
                "type": "Feature",
                "geometry": json.loads(area.geometry.geojson),
                "properties": {
                    "slug": area.slug,
                    "name": area.name,
                    "origin": area.origin,
                    "indicator": target.indicator if target else None,
                    "indicator_label": (
                        indicator_label(target.indicator, lang) if target else None
                    ),
                    "baseline": projection.get("baseline"),
                    "target_value": target.target_value if target else None,
                    "is_vision_zero": target.is_vision_zero if target else False,
                    "residual_absolute": projection.get("residual_absolute"),
                    "goal_attainment_pct": projection.get("goal_attainment_pct"),
                    "meets_target": projection.get("meets_target", False),
                    "item_count": plan.items.count() if plan else 0,
                },
            }
        )
    return JsonResponse({"type": "FeatureCollection", "features": features})


@require_GET
@cache_page(60)
def area_plan_view(request, workspace_slug: str, area_slug: str):
    """One area's plan: the proposed segments plus the numbers behind them.

    The ``plan`` block carries the baseline, the projection band, the space
    budget and every source used, so the whole argument travels with the data
    instead of only living in the HTML page.
    """
    ws = get_active_workspace(workspace_slug)
    area = ws.focus_areas.filter(slug=area_slug).first()
    if area is None:
        raise Http404("No such focus area in this workspace")

    target = area.current_target
    plan = target.plans.first() if target else None
    if plan is None:
        return JsonResponse(
            {
                "type": "FeatureCollection",
                "features": [],
                "plan": None,
                "message": "No plan generated for this area yet.",
            }
        )

    features = []
    for item in plan.items.select_related("measure").order_by("rank"):
        measure = item.measure
        features.append(
            {
                "type": "Feature",
                "geometry": (
                    json.loads(measure.geometry.geojson) if measure.geometry else None
                ),
                "properties": {
                    "rank": item.rank,
                    "measure_slug": measure.slug,
                    "intervention": item.intervention,
                    "quantity": item.quantity,
                    "unit": item.unit,
                    "width_required_m": item.width_required_m,
                    "width_available_m": item.width_available_m,
                    "width_confidence": item.width_confidence,
                    "space_source": item.space_source,
                    "parking_spaces_removed": item.parking_spaces_removed,
                    "car_lanes_reallocated": item.car_lanes_reallocated,
                    "obstacles": item.obstacles,
                    "share_of_baseline": item.affected_baseline,
                    "affected_severity": item.affected_severity,
                    "effect_low": item.effect_low,
                    "effect_central": item.effect_central,
                    "effect_high": item.effect_high,
                    "confidence": item.confidence,
                    "sources": item.sources,
                },
            }
        )

    return JsonResponse(
        {
            "type": "FeatureCollection",
            "features": features,
            "plan": {
                "area": area.slug,
                "indicator": target.indicator,
                "is_vision_zero": target.is_vision_zero,
                "target_value": target.target_value,
                "deadline_year": target.deadline_year,
                "baseline": plan.baseline,
                "projection": plan.projection,
                "space_budget": plan.space_budget,
                "assumptions": plan.assumptions,
                "sources": plan.sources,
                "generated_at": plan.generated_at.isoformat(),
            },
        }
    )
