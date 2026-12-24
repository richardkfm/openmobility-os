"""Layer downloads: the same features the map draws, as a file someone can keep.

A journalist or council officer checking a claim needs the rows behind it, with
their origin and licence attached, in something a spreadsheet opens.
"""

from __future__ import annotations

import csv
import io
import json

from django.http import HttpResponse, JsonResponse
from django.utils.text import slugify

# A cell starting with one of these is run as a formula by spreadsheet software.
_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")
_FIXED_COLUMNS = ["source", "license", "geometry_type", "lon", "lat", "geometry_geojson"]


def _cell(value):
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        value = json.dumps(value, ensure_ascii=False)
    if isinstance(value, str) and value.startswith(_FORMULA_START):
        try:
            float(value)  # a negative number is data, not a formula
        except ValueError:
            return "'" + value
    return value


def layer_download(workspace, layer_kind, feature_sets, file_format):
    """Build the attachment for ``feature_sets`` (each with ``source`` loaded)."""
    filename = f"{workspace.slug}-{slugify(layer_kind)}"

    if file_format == "geojson":
        features = [
            f for fs in feature_sets for f in (fs.feature_collection or {}).get("features") or []
        ]
        response = JsonResponse(
            {
                "type": "FeatureCollection",
                "metadata": {
                    "workspace": workspace.slug,
                    "layer_kind": layer_kind,
                    "sources": [
                        {
                            "name": fs.source.name,
                            "attribution": fs.source.attribution,
                            "license": fs.source.license,
                            "source_url": fs.source.source_url,
                            "provenance": fs.source.provenance,
                            "last_synced_at": fs.source.last_synced_at,
                        }
                        for fs in feature_sets
                    ],
                },
                "features": features,
            },
            content_type="application/geo+json",
        )
        response["Content-Disposition"] = f'attachment; filename="{filename}.geojson"'
        return response

    rows = []
    prop_names: dict[str, None] = {}  # insertion-ordered set
    for fs in feature_sets:
        for feature in (fs.feature_collection or {}).get("features") or []:
            props = feature.get("properties") or {}
            geometry = feature.get("geometry") or {}
            prop_names.update(dict.fromkeys(props))
            is_point = geometry.get("type") == "Point"
            coords = geometry.get("coordinates") if is_point else [None, None]
            fixed = [
                _cell(fs.source.name),
                _cell(fs.source.license),
                geometry.get("type") or "",
                coords[0],
                coords[1],
                "" if is_point or not geometry else json.dumps(geometry),
            ]
            rows.append((fixed, props))

    # Source attributes may share a name with a fixed column; keep them apart.
    header = _FIXED_COLUMNS + [f"attr_{n}" if n in _FIXED_COLUMNS else n for n in prop_names]
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow([_cell(h) for h in header])
    for fixed, props in rows:
        writer.writerow(fixed + [_cell(props.get(n)) for n in prop_names])
    # The byte-order mark is what makes Excel read umlauts correctly.
    response = HttpResponse(
        buffer.getvalue().encode("utf-8-sig"), content_type="text/csv; charset=utf-8"
    )
    response["Content-Disposition"] = f'attachment; filename="{filename}.csv"'
    return response
