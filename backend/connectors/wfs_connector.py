"""OGC WFS (Web Feature Service) connector.

Fetches a layer from any OGC-compliant WFS endpoint as GeoJSON. Works
with every German state geoportal (Geoportal Sachsen, Geoportal NRW,
Geoportal Bayern, …), the federal BKG WFS, BBSR, road-noise (Umgebungslärm)
WFS layers, and any other WFS 1.1+ server that supports
``outputFormat=application/json``.

When a workspace with bounds is supplied, the workspace bbox is sent as
a BBOX filter so the request stays small.

Many servers cap a response (PDOK at 1,000 features) without saying so. The
connector pages until nothing new arrives, and warns when it still ends up with
fewer features than the server announced.
"""

from __future__ import annotations

import json

import requests
from django.conf import settings

from .base import BaseConnector, ConnectorTestResult, FetchResult

DEFAULT_VERSION = "2.0.0"
DEFAULT_SRS = "EPSG:4326"
DEFAULT_OUTPUT = "application/json"
MAX_PAGES = 200


class WFSConnector(BaseConnector):
    id = "wfs"
    display_name_de = "OGC WFS-Dienst"
    display_name_en = "OGC WFS service"
    description_de = (
        "Bezieht Layer von OGC-WFS-Diensten (z. B. BKG, Geoportal Sachsen, "
        "Geoportal NRW, Umgebungslärm). Liefert GeoJSON; nutzt automatisch "
        "die Workspace-Bounding-Box als BBOX-Filter, sofern vorhanden."
    )
    description_en = (
        "Fetches a layer from any OGC WFS service (BKG, Geoportal Sachsen, "
        "Geoportal NRW, road-noise maps, …). Returns GeoJSON; if a "
        "workspace with bounds is supplied, its bbox is added as a BBOX "
        "filter automatically."
    )

    config_schema = {
        "url": {"type": "string", "required": True, "label": "WFS endpoint URL"},
        "layer_name": {
            "type": "string",
            "required": True,
            "label": "typeName / layer name",
        },
        "version": {
            "type": "string",
            "default": DEFAULT_VERSION,
            "label": "WFS version (default 2.0.0)",
        },
        "srsname": {
            "type": "string",
            "default": DEFAULT_SRS,
            "label": "Output CRS",
        },
        "output_format": {
            "type": "string",
            "default": DEFAULT_OUTPUT,
            "label": "outputFormat (default application/json)",
        },
        "cql_filter": {
            "type": "string",
            "label": "CQL filter (optional, GeoServer-style)",
        },
        "max_features": {
            "type": "integer",
            "label": "Maximum feature count (optional safety limit)",
        },
        "use_workspace_bbox": {
            "type": "boolean",
            "default": True,
            "label": "Restrict to workspace bbox when available",
        },
        "bbox_axis_order": {
            "type": "string",
            "default": "xy",
            "label": (
                "BBOX axis order: 'xy' (lon/lat, default, most GeoServer) or "
                "'yx' (lat/lon, many EPSG:4326 / ArcGIS servers)"
            ),
        },
        "keep_properties": {
            "type": "array",
            "label": (
                "Keep only these properties (original names). Use this when a layer "
                "carries contact details or other personal data"
            ),
        },
        "property_rename": {"type": "object", "label": "Rename properties (old → new)"},
        "null_values": {
            "type": "array",
            "label": "Values that mean 'missing' (e.g. -99997) and become empty",
        },
    }

    def validate_config(self, config):
        errors = []
        if not config.get("url"):
            errors.append("WFS endpoint URL is required.")
        if not config.get("layer_name"):
            errors.append("layer_name (typeName) is required.")
        return errors

    def _build_params(self, config: dict, workspace) -> dict:
        version = config.get("version") or DEFAULT_VERSION
        srsname = config.get("srsname") or DEFAULT_SRS
        # WFS 2.0.0 uses TYPENAMES; 1.x uses TYPENAME. We send both — servers
        # ignore the one they don't recognize.
        params = {
            "service": "WFS",
            "version": version,
            "request": "GetFeature",
            "typeNames": config["layer_name"],
            "typeName": config["layer_name"],
            "srsName": srsname,
            "outputFormat": config.get("output_format") or DEFAULT_OUTPUT,
        }
        if config.get("cql_filter"):
            params["CQL_FILTER"] = config["cql_filter"]
        max_features = config.get("max_features")
        if max_features:
            # WFS 2.0 uses count, 1.x uses maxFeatures.
            params["count"] = int(max_features)
            params["maxFeatures"] = int(max_features)
        if (
            config.get("use_workspace_bbox", True)
            and workspace is not None
            and getattr(workspace, "bounds", None) is not None
            and not config.get("cql_filter")
        ):
            b = workspace.bounds.extent  # (minx, miny, maxx, maxy) = (W, S, E, N)
            # Some WFS servers (notably ArcGIS with EPSG:4326 / urn CRS) expect
            # the BBOX in lat/lon (Y,X) order rather than lon/lat — sending the
            # wrong order silently returns zero features. Allow opting into the
            # swap without changing the lon/lat default most GeoServers use.
            if str(config.get("bbox_axis_order", "xy")).lower() == "yx":
                params["bbox"] = f"{b[1]},{b[0]},{b[3]},{b[2]},{srsname}"
            else:
                params["bbox"] = f"{b[0]},{b[1]},{b[2]},{b[3]},{srsname}"
        return params

    def _headers(self) -> dict:
        version = getattr(settings, "PLATFORM_VERSION", "0.0.0")
        repo_url = getattr(
            settings, "PROJECT_REPO_URL", "https://github.com/richardkfm/openmobility-os"
        )
        return {
            "User-Agent": f"OpenMobilityOS/{version} (+{repo_url})",
            "Accept": "application/json",
        }

    def _call(self, config, workspace, extra=None) -> dict:
        response = requests.get(
            config["url"],
            params={**self._build_params(config, workspace), **(extra or {})},
            headers=self._headers(),
            timeout=120,
        )
        response.raise_for_status()
        ctype = (response.headers.get("Content-Type") or "").lower()
        if "json" not in ctype and not response.text.lstrip().startswith("{"):
            raise RuntimeError(
                "Server did not return JSON. Set output_format to a value the "
                f"server supports (got Content-Type='{ctype}')."
            )
        return response.json()

    def _fetch_all(self, config, workspace) -> tuple[list, int | None]:
        """All features, following pages, plus the count the server announced."""
        data = self._call(config, workspace)
        features = list(data.get("features") or [])
        matched = _matched(data)
        limit = int(config.get("max_features") or 0)
        target = min(matched, limit) if matched and limit else matched
        paged = str(config.get("version") or DEFAULT_VERSION).startswith("2")
        if not paged or not features or (limit and len(features) >= limit):
            return features, target

        # The announced total only ever triggers the warning. Whether there is
        # more is found out by asking: PDOK reports the size of the page it cut
        # off as the total, so trusting it would lose three quarters of a layer.
        page_size = len(features)
        seen = {_identity(f) for f in features}
        start = page_size
        for _page in range(MAX_PAGES):
            if limit and start >= limit:
                break
            count = min(page_size, limit - start) if limit else page_size
            page = self._call(
                config, workspace, {"startIndex": start, "count": count}
            ).get("features") or []
            # Pages may overlap, and a server that ignores startIndex sends the
            # first one again; both are handled by identity.
            fresh = [f for f in page if _identity(f) not in seen]
            if not fresh:
                break
            seen.update(_identity(f) for f in fresh)
            features.extend(fresh)
            start += len(page)
        return features, target

    @staticmethod
    def _clean(feature: dict, config: dict) -> dict:
        props = feature.get("properties") or {}
        keep = set(config.get("keep_properties") or [])
        rename = config.get("property_rename") or {}
        nulls = {str(v) for v in config.get("null_values") or []}
        return {
            **feature,
            "properties": {
                rename.get(k, k): None if str(v) in nulls else v
                for k, v in props.items()
                if not keep or k in keep
            },
        }

    def test_connection(self, config, workspace=None):
        errors = self.validate_config(config)
        if errors:
            return ConnectorTestResult(False, "; ".join(errors))
        try:
            data = self._call(config, workspace)
        except Exception as exc:  # noqa: BLE001
            return ConnectorTestResult(False, f"WFS call failed: {exc}")
        features = data.get("features") or []
        matched = _matched(data)
        found = max(matched or 0, len(features))
        return ConnectorTestResult(
            True,
            f"WFS OK. Found {found} features.",
            [self._clean(f, config) for f in features[:3]],
        )

    def fetch(self, config, workspace=None):
        features, announced = self._fetch_all(config, workspace)
        warnings = []
        if announced and len(features) < announced:
            warnings.append(
                f"The server announced {announced} features but delivered "
                f"{len(features)}. The layer is incomplete."
            )
        return FetchResult(
            feature_collection={
                "type": "FeatureCollection",
                "features": [self._clean(f, config) for f in features],
            },
            record_count=len(features),
            warnings=warnings,
        )


def _identity(feature: dict) -> str:
    return feature.get("id") or json.dumps(
        [feature.get("geometry"), feature.get("properties")], sort_keys=True
    )


def _matched(data: dict) -> int | None:
    """Total hits as announced by the server; ``None`` when it does not say."""
    for key in ("numberMatched", "totalFeatures"):
        try:
            return int(data[key])
        except (KeyError, TypeError, ValueError):
            continue
    return None
