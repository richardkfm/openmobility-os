"""Public read-only API."""

from django.urls import path

from maps.views import (
    accident_density_view,
    area_plan_view,
    district_scores_view,
    focus_areas_view,
    parked_cars_view,
    shared_mobility_gaps_view,
    walkability_view,
    workspace_layer,
    workspace_measures_geojson,
)

from . import views

urlpatterns = [
    path("meta/", views.meta_view, name="api_meta"),
    path("workspaces/", views.workspace_list, name="api_workspace_list"),
    path("workspaces/<slug:slug>/", views.workspace_detail, name="api_workspace_detail"),
    path(
        "workspaces/<slug:slug>/measures/",
        views.measures_list,
        name="api_measures_list",
    ),
    # "nearest/" is not a number, so the two patterns cannot swallow each other.
    path(
        "workspaces/<slug:slug>/streets/nearest/",
        views.nearest_street,
        name="api_nearest_street",
    ),
    path(
        "workspaces/<slug:slug>/streets/<int:osm_id>/",
        views.street_card,
        name="api_street_card",
    ),
    path(
        "workspaces/<slug:workspace_slug>/features/<str:layer_kind>/",
        workspace_layer,
        name="api_workspace_layer",
    ),
    path(
        "workspaces/<slug:workspace_slug>/accident-density/",
        accident_density_view,
        name="api_accident_density",
    ),
    path(
        "workspaces/<slug:workspace_slug>/measures.geojson",
        workspace_measures_geojson,
        name="api_workspace_measures_geojson",
    ),
    path(
        "workspaces/<slug:workspace_slug>/district-scores/",
        district_scores_view,
        name="api_district_scores",
    ),
    path(
        "workspaces/<slug:workspace_slug>/parked-cars/",
        parked_cars_view,
        name="api_parked_cars",
    ),
    path(
        "workspaces/<slug:workspace_slug>/walkability/",
        walkability_view,
        name="api_walkability",
    ),
    path(
        "workspaces/<slug:workspace_slug>/shared-mobility-gaps/",
        shared_mobility_gaps_view,
        name="api_shared_mobility_gaps",
    ),
    path(
        "workspaces/<slug:workspace_slug>/focus-areas/",
        focus_areas_view,
        name="api_focus_areas",
    ),
    path(
        "workspaces/<slug:workspace_slug>/focus-areas/<slug:area_slug>/plan/",
        area_plan_view,
        name="api_area_plan",
    ),
]
