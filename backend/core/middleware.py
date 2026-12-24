"""
Admin-token middleware.

Write actions on OpenMobility OS are protected by a shared ADMIN_TOKEN defined
in the environment. See CLAUDE.md for rationale.

The token may be supplied via:
 - HTTP header: `Authorization: Bearer <token>`
 - Session cookie (after POST to /admin-login/)
"""

from django.conf import settings
from django.utils.crypto import constant_time_compare, salted_hmac

SESSION_KEY = "omos_admin_authenticated"


def token_matches(candidate: str) -> bool:
    return bool(settings.ADMIN_TOKEN) and constant_time_compare(
        candidate, settings.ADMIN_TOKEN
    )


def session_fingerprint() -> str:
    """Value stored in admin sessions; changes when ADMIN_TOKEN is rotated."""
    return salted_hmac(
        "omos-admin-session", settings.ADMIN_TOKEN, algorithm="sha256"
    ).hexdigest()


def is_admin_authenticated(request) -> bool:
    if not settings.ADMIN_TOKEN:
        # No token configured means no admin features enabled.
        return False

    header = request.META.get("HTTP_AUTHORIZATION", "")
    if header.startswith("Bearer ") and token_matches(header[7:]):
        return True

    return constant_time_compare(
        str(request.session.get(SESSION_KEY) or ""), session_fingerprint()
    )


class AdminTokenMiddleware:
    """Attaches `request.is_admin` for use in views and templates."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.is_admin = is_admin_authenticated(request)
        return self.get_response(request)
