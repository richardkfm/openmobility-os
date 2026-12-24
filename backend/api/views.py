"""Public JSON API for programmatic consumption of OpenMobility OS data."""

from django.conf import settings
from django.http import Http404, JsonResponse
from django.utils import translation
from django.views.decorators.cache import cache_page
from django.views.decorators.http import require_GET

from core.utils import get_active_workspace
from datasets.evidence import measure_evidence
from measures.accident_kpis import accident_evidence, compute_accident_kpis
from measures.inputs import analysis_inputs
from measures.street_card import as_json, build_street_card, nearest_section
from measures.transit_kpis import compute_transit_kpis, transit_evidence
from workspaces.models import Workspace


@require_GET
def meta_view(request):
    return JsonResponse(
        {
            "platform": "OpenMobility OS",
            "version": settings.PLATFORM_VERSION,
            "deployment_mode": settings.DEPLOYMENT_MODE,
            "repo_url": settings.PROJECT_REPO_URL,
            "release_url": settings.PROJECT_RELEASE_URL,
            "workspaces_count": Workspace.objects.filter(is_active=True).count(),
        }
    )


@require_GET
def workspace_list(request):
    data = [
        {
            "slug": w.slug,
            "name": w.name,
            "country_code": w.country_code,
            "kind": w.kind,
            "is_demo": w.is_demo,
            "population": w.population,
        }
        for w in Workspace.objects.filter(is_active=True)
    ]
    return JsonResponse({"results": data, "count": len(data)})


@require_GET
def workspace_detail(request, slug):
    w = get_active_workspace(slug)
    inputs = analysis_inputs(w, ["accidents", "transit_stops", "transit_coverage"])
    transit_kpis = compute_transit_kpis(w, inputs)
    accident_kpis = compute_accident_kpis(w, inputs)
    kpi_evidence = {
        "transit_kpis": transit_evidence(w, inputs, transit_kpis),
        "accident_kpis": accident_evidence(w, inputs, accident_kpis),
    }
    return JsonResponse(
        {
            "slug": w.slug,
            "name": w.name,
            "country_code": w.country_code,
            "region": w.region,
            "kind": w.kind,
            "language_code": w.language_code,
            "timezone": w.timezone,
            "population": w.population,
            "area_km2": float(w.area_km2) if w.area_km2 else None,
            "is_demo": w.is_demo,
            "description_de": w.description_de,
            "description_en": w.description_en,
            "default_zoom": w.default_zoom,
            "center": (
                [w.center.x, w.center.y] if w.center else None
            ),
            "bounds": list(w.bounds.extent) if w.bounds else None,
            "goals_count": w.goals.count(),
            "measures_count": w.measures.count(),
            "data_sources_count": w.data_sources.count(),
            "transit_kpis": transit_kpis,
            "accident_kpis": accident_kpis,
            "evidence": {k: e.as_dict() if e else None for k, e in kpi_evidence.items()},
        }
    )


@require_GET
def measures_list(request, slug):
    w = get_active_workspace(slug)
    data = [
        {
            "slug": m.slug,
            "title_de": m.title_de,
            "title_en": m.title_en,
            "category": m.category,
            "effort_level": m.effort_level,
            "status": m.status,
            "evidence_level": measure_evidence(m).level,
            "url": f"/{w.slug}/measures/{m.slug}/",
        }
        for m in w.measures.select_related("workspace").prefetch_related("scores")
    ]
    return JsonResponse({"results": data, "count": len(data)})


@require_GET
@cache_page(300)
def street_card(request, slug, osm_id):
    """Everything stored about one street section, each figure with its evidence.

    ``osm_id`` is the OpenStreetMap way id. Only this section is described, not
    the whole street of the same name. ``?lang=en`` picks the language of the
    texts; it is part of the address so that a cached answer cannot be the wrong
    one.
    """
    w = get_active_workspace(slug)
    lang = request.GET.get("lang")
    if lang not in dict(settings.LANGUAGES):
        lang = settings.LANGUAGE_CODE
    with translation.override(lang):
        card = build_street_card(w, osm_id)
        if card is None:
            raise Http404
        return JsonResponse(as_json(card))


@require_GET
def nearest_street(request, slug):
    """The street section closest to ``lon``/``lat``, at most ``radius`` metres away."""
    w = get_active_workspace(slug)
    try:
        lon, lat = float(request.GET["lon"]), float(request.GET["lat"])
        radius = float(request.GET.get("radius", 25))
    except (KeyError, ValueError):
        return JsonResponse({"error": "lon and lat must be numbers"}, status=400)
    # Written so that "nan" fails too: every comparison with it is false.
    if not (-180 <= lon <= 180 and -90 <= lat <= 90 and radius > 0):
        return JsonResponse({"error": "lon, lat or radius out of range"}, status=400)
    radius = min(radius, 100.0)
    # "No street here" is an ordinary answer to a tap, not an error.
    return JsonResponse({"osm_id": nearest_section(w, lon, lat, radius)})
