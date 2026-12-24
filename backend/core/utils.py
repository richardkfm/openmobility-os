"""Shared helpers used by multiple apps.

Keep this module small — if a helper is only used by one app, it belongs there.
"""

from django.shortcuts import get_object_or_404
from django.utils.http import url_has_allowed_host_and_scheme


def safe_next_url(request, candidate, fallback: str) -> str:
    """``candidate`` when it points back at this site, otherwise ``fallback``."""
    if candidate and url_has_allowed_host_and_scheme(
        candidate, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return candidate
    return fallback


def get_active_workspace(slug: str):
    """Fetch an active workspace by slug or 404.

    Imported lazily so this module stays free of cross-app import cycles
    during Django startup.
    """
    from workspaces.models import Workspace

    return get_object_or_404(Workspace, slug=slug, is_active=True)
