"""The street card as a page, and the list of responsible offices behind it."""

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.http import Http404
from django.shortcuts import redirect, render
from django.utils.translation import gettext as _
from django.views.decorators.http import require_GET

from core.decorators import admin_required
from core.utils import get_active_workspace
from datasets.evidence import EXAMPLE
from measures.street_card import build_street_card, road_type_label

from . import street_contacts as contacts

EMPTY_ROWS = 1


@require_GET
def street_detail(request, workspace_slug, osm_id):
    """One street section. ``?card=1`` returns only the card, for the map's drawer."""
    ws = get_active_workspace(workspace_slug)
    card = build_street_card(ws, osm_id)
    if card is None:
        raise Http404
    in_map = request.GET.get("card") == "1"
    title = card["name"] or _("Unnamed street")
    return render(
        request,
        "workspaces/_street_card.html" if in_map else "workspaces/street.html",
        {
            "workspace": ws,
            "card": card,
            "in_map": in_map,
            "title": title,
            "example_rows": [r["label"] for r in card["rows"] if r["evidence"].level == EXAMPLE],
            "page_title": f"{title} — {ws.name}",
        },
    )


@admin_required
def street_contacts(request, workspace_slug):
    """Enter which office is responsible for which roads."""
    ws = get_active_workspace(workspace_slug)
    rows = contacts.contacts_for(ws)
    if request.method == "POST":
        rows = _rows_from_post(request.POST)
        try:
            contacts.store(ws, rows, origin=contacts.ORIGIN_ADMIN)
        except ValidationError as exc:
            messages.error(request, " ".join(exc.messages))
        else:
            messages.success(request, _("Offices saved."))
            return redirect("street_contacts", workspace_slug=ws.slug)

    rows = [*rows, *({} for _i in range(EMPTY_ROWS))]
    return render(
        request,
        "workspaces/street_contacts.html",
        {
            "workspace": ws,
            "rows": [
                {**row, "ref_prefixes_text": _joined(row.get("ref_prefixes"))} for row in rows
            ],
            "road_types": [(kind, road_type_label(kind)) for kind in contacts.ROAD_TYPES],
            "page_title": _("Responsible offices — %(name)s") % {"name": ws.name},
        },
    )


def _joined(value) -> str:
    return value if isinstance(value, str) else ", ".join(value or [])


def _rows_from_post(post) -> list[dict]:
    """The submitted rows in order, leaving out those that were left empty."""
    fields = ("office", "url", "report_url", "ref_prefixes", "note_de", "note_en", "checked_on")
    rows = []
    for index in range(min(int(post.get("rows") or 0) if post.get("rows", "").isdigit() else 0, 50)):
        row = {name: post.get(f"{name}-{index}", "").strip() for name in fields}
        row["road_types"] = post.getlist(f"road_types-{index}")
        if post.get(f"remove-{index}") or not any(row.values()):
            continue
        rows.append(row)
    return rows
