"""Which office is usually responsible for a street, as the city entered it.

Stored in ``Workspace.settings["street_contacts"]``, because every country
divides this differently: the list says for which road types or road numbers an
office applies, and the first match wins. Road type is only a proxy for legal
responsibility, so the result is always presented as "usually responsible".

Offices only, never the names of people who work there.
"""

from __future__ import annotations

import re
from datetime import date

from django.core.exceptions import ValidationError
from django.core.validators import URLValidator
from django.utils.dateparse import parse_date
from django.utils.translation import gettext as _

SETTINGS_KEY = "street_contacts"
ORIGIN_CONFIG = "config"
ORIGIN_ADMIN = "admin"

# Road types an administrator can choose from, as OpenStreetMap names them.
ROAD_TYPES = (
    "motorway",
    "trunk",
    "primary",
    "secondary",
    "tertiary",
    "unclassified",
    "residential",
    "living_street",
    "pedestrian",
    "service",
)

_validate_url = URLValidator(schemes=["http", "https"])


def contacts_for(workspace) -> list[dict]:
    stored = (workspace.settings or {}).get(SETTINGS_KEY) or {}
    return list(stored.get("entries") or [])


def road_type(highway: str | None) -> str:
    """``motorway_link`` belongs to the same office as ``motorway``."""
    return str(highway or "").lower().removesuffix("_link")


def _ref_matches(ref: str | None, prefixes) -> bool:
    """True when one of the road's numbers starts with one of ``prefixes``.

    ``"A 14"`` and ``"A14;B6"`` both match ``A``; ``"AB 3"`` does not.
    """
    numbers = [part.strip().upper() for part in str(ref or "").split(";")]
    return any(
        re.match(rf"{re.escape(str(prefix).upper())}\s*\d", number)
        for prefix in prefixes
        for number in numbers
    )


def contact_for_street(workspace, *, highway=None, ref=None) -> dict | None:
    """The first office whose road types or road numbers fit this street.

    An entry that names neither is the city's default. It is used when nothing
    else fits, wherever it stands in the list.
    """
    kind = road_type(highway)
    default = None
    for entry in contacts_for(workspace):
        types = entry.get("road_types") or []
        prefixes = entry.get("ref_prefixes") or []
        if not types and not prefixes:
            default = default or entry
        elif kind in types or _ref_matches(ref, prefixes):
            return entry
    return default


def clean_entry(raw: dict) -> dict:
    """Validate one entry. Raises ``ValidationError`` with a readable message."""
    office = str(raw.get("office") or "").strip()
    if not office:
        raise ValidationError(_("Each entry needs the name of an office."))
    entry = {"office": office[:200]}
    for key in ("url", "report_url"):
        value = str(raw.get(key) or "").strip()
        if value:
            try:
                _validate_url(value)
            except ValidationError as exc:
                raise ValidationError(
                    _("“%(value)s” is not a web address starting with http:// or https://.")
                    % {"value": value}
                ) from exc
        entry[key] = value
    for key in ("note_de", "note_en"):
        entry[key] = str(raw.get(key) or "").strip()[:500]
    entry["road_types"] = [t for t in (raw.get("road_types") or []) if t in ROAD_TYPES]
    prefixes = raw.get("ref_prefixes") or []
    if isinstance(prefixes, str):
        prefixes = re.split(r"[,;\s]+", prefixes)
    entry["ref_prefixes"] = [str(p).strip().upper()[:10] for p in prefixes if str(p).strip()]
    checked = raw.get("checked_on") or ""
    if isinstance(checked, str) and checked:
        try:
            parsed = parse_date(checked)
        except ValueError:
            parsed = None
        if parsed is None:
            raise ValidationError(_("“%(value)s” is not a valid date.") % {"value": checked})
        checked = parsed
    entry["checked_on"] = checked.isoformat() if isinstance(checked, date) else ""
    return entry


def store(workspace, entries, *, origin: str) -> None:
    settings = dict(workspace.settings or {})
    settings[SETTINGS_KEY] = {"origin": origin, "entries": [clean_entry(e) for e in entries]}
    workspace.settings = settings
    workspace.save(update_fields=["settings", "updated_at"])


def seed(workspace, entries) -> None:
    """Load the entries from the workspace file, unless someone has edited them."""
    stored = (workspace.settings or {}).get(SETTINGS_KEY) or {}
    if stored.get("origin") != ORIGIN_ADMIN:
        store(workspace, entries, origin=ORIGIN_CONFIG)
