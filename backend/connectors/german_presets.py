"""German federal data-source presets.

Thin wrappers over the generic CSV and REST connectors that encode the
format-specific quirks (column names, encodings, JSON paths, geometry
mappings) of four important German open-data APIs. Operators only need to
supply the download URL; the connector handles the rest.

All four are "sugar" — the same results are achievable with the generic
``csv`` or ``rest`` connector plus the right config. These presets exist
purely to lower the onboarding barrier for German municipalities.
"""

from __future__ import annotations

import re

from .base import BaseConnector, ConnectorTestResult, FetchResult
from .csv_connector import CSVConnector
from .rest_connector import RESTConnector


# ============================================================================
# Bundesnetzagentur Ladesäulenregister
# ============================================================================


class BNetzAChargingConnector(BaseConnector):
    """Bundesnetzagentur Ladesäulenregister — every public EV charger in Germany.

    Published as a semicolon-delimited CSV with columns ``Breitengrad`` /
    ``Längengrad``. Encoding and the number of explanatory lines above the
    header have both changed between releases, so neither is assumed. The file
    is nationwide; only chargers inside the workspace are kept.
    License: DL-DE BY 2.0.
    """

    id = "bnetza_charging"
    display_name_de = "Bundesnetzagentur — Ladesäulenregister"
    display_name_en = "Bundesnetzagentur — EV charging register"
    description_de = (
        "Jeder öffentliche Ladepunkt in Deutschland (BNetzA, wöchentlich "
        "aktualisiert, DL-DE BY 2.0). Nur Download-URL angeben — "
        "Spalten, Trennzeichen und Encoding sind vorausgefüllt."
    )
    description_en = (
        "Every public EV charger in Germany (BNetzA, updated weekly, "
        "DL-DE BY 2.0). Just supply the download URL — columns, "
        "delimiter, and encoding are pre-filled."
    )

    config_schema = {
        "url": {
            "type": "string",
            "required": True,
            "label": "CSV download URL (from bundesnetzagentur.de)",
        },
    }

    def validate_config(self, config):
        if not config.get("url"):
            return ["url is required."]
        return []

    def _inner_config(self, config):
        return {
            "url": config["url"],
            "delimiter": ";",
            "encoding": "auto",
            "header_marker": "Breitengrad",
            "lat_col": "Breitengrad",
            "lon_col": "Längengrad",
        }

    def test_connection(self, config, workspace=None):
        errors = self.validate_config(config)
        if errors:
            return ConnectorTestResult(False, "; ".join(errors))
        return CSVConnector().test_connection(self._inner_config(config), workspace)

    def fetch(self, config, workspace=None):
        result = CSVConnector().fetch(self._inner_config(config), workspace)
        features = _inside_workspace(result.feature_collection["features"], workspace)
        return FetchResult(
            feature_collection={"type": "FeatureCollection", "features": features},
            record_count=len(features),
        )


def _inside_workspace(point_features, workspace):
    """Drop points outside the workspace bounds; keep all if it has none."""
    bounds = getattr(workspace, "bounds", None)
    if not bounds:
        return point_features
    west, south, east, north = bounds.extent
    return [
        f
        for f in point_features
        if west <= f["geometry"]["coordinates"][0] <= east
        and south <= f["geometry"]["coordinates"][1] <= north
    ]


# ============================================================================
# Umweltbundesamt (UBA) Luftqualität
# ============================================================================

UBA_STATIONS_URL = "https://www.umweltbundesamt.de/api/air_data/v3/stations/json"


# Output property → column name in the UBA v3 station list.
_UBA_PROPERTIES = {
    "name": "station name",
    "station_code": "station code",
    "station_city": "station city",
    "station_type": "station type name",
    "station_setting": "station setting name",
    "network_name": "network name",
    "active_since": "station active from",
}


class UBAAirQualityConnector(BaseConnector):
    """Umweltbundesamt Luftqualität — official air-quality monitoring stations.

    Returns station metadata (location, active components, network) from the
    UBA REST API. The default URL points at the public station list; operators
    can override it with a more specific endpoint.
    License: DL-DE BY 2.0.
    """

    id = "uba_air"
    display_name_de = "Umweltbundesamt — Luftqualitätsstationen"
    display_name_en = "Umweltbundesamt — air quality stations"
    description_de = (
        "Offizielle Luftqualitäts-Messstationen (UBA REST API, DL-DE BY 2.0). "
        "Standard-URL ist vorausgefüllt — nur bei Bedarf ändern."
    )
    description_en = (
        "Official air-quality monitoring stations (UBA REST API, DL-DE BY 2.0). "
        "Default URL is pre-filled — change only if needed."
    )

    config_schema = {
        "url": {
            "type": "string",
            "default": UBA_STATIONS_URL,
            "label": "UBA API URL (default: station list)",
        },
    }

    def validate_config(self, config):
        return []

    def _inner_config(self, config):
        return {
            "url": config.get("url") or UBA_STATIONS_URL,
            # v3 sends column names once ("indices") and stations as bare rows.
            "columns_path": "indices",
            "json_path": "data",
            "geometry_mapping": {"lat": "station latitude", "lon": "station longitude"},
        }

    def test_connection(self, config, workspace=None):
        try:
            result = self.fetch(config, workspace)
        except Exception as exc:  # noqa: BLE001
            return ConnectorTestResult(False, f"UBA call failed: {exc}")
        return ConnectorTestResult(
            True,
            f"UBA OK. {result.record_count} active stations in the workspace area.",
            result.feature_collection["features"][:3],
        )

    def fetch(self, config, workspace=None):
        """Stations still measuring, inside the workspace when it has bounds.

        The list is nationwide and historical: most entries are stations closed
        decades ago. Drawing those would show a city with far better monitoring
        than it has.
        """
        result = RESTConnector().fetch(self._inner_config(config), workspace)
        features = []
        for feature in _inside_workspace(result.feature_collection["features"], workspace):
            raw = feature["properties"]
            # UBA parks discontinued series under names such as "zDDR_…" or
            # "z_GUAN…" without giving them an end date.
            name = str(raw.get("station name") or "")
            if raw.get("station active to") or re.match(r"z[A-Z_]", name):
                continue
            feature["properties"] = {
                key: raw.get(source) for key, source in _UBA_PROPERTIES.items()
            }
            features.append(feature)
        return FetchResult(
            feature_collection={"type": "FeatureCollection", "features": features},
            record_count=len(features),
        )


# ============================================================================
# Deutscher Wetterdienst (DWD) climate stations
# ============================================================================


class DWDClimateConnector(BaseConnector):
    """DWD OpenData — climate stations with temperature / heat-day indicators.

    Reads station metadata + annual climate indicators from DWD's open-data
    CSV files (semicolon-separated, latin-1). The operator supplies the URL
    to the specific product file (e.g. annual hot-days count per station).
    License: free reuse per DWD "Geschäftsbedingungen".
    """

    id = "dwd_climate"
    display_name_de = "DWD — Klimastationen"
    display_name_en = "DWD — climate stations"
    description_de = (
        "DWD-Open-Data-Klimastationen (Hitzetage, Sommertage, Temperatur). "
        "URL zum gewünschten Produktfile angeben — Trennzeichen und "
        "Encoding sind vorausgefüllt."
    )
    description_en = (
        "DWD open-data climate stations (hot days, summer days, temperature). "
        "Supply the URL to the desired product file — delimiter and encoding "
        "are pre-filled."
    )

    config_schema = {
        "url": {
            "type": "string",
            "required": True,
            "label": "DWD product CSV URL",
        },
        "lat_col": {
            "type": "string",
            "default": "geoBreite",
            "label": "Latitude column",
        },
        "lon_col": {
            "type": "string",
            "default": "geoLaenge",
            "label": "Longitude column",
        },
    }

    def validate_config(self, config):
        if not config.get("url"):
            return ["url is required."]
        return []

    def _inner_config(self, config):
        return {
            "url": config["url"],
            "delimiter": ";",
            "encoding": "latin-1",
            "lat_col": config.get("lat_col") or "geoBreite",
            "lon_col": config.get("lon_col") or "geoLaenge",
        }

    def test_connection(self, config, workspace=None):
        errors = self.validate_config(config)
        if errors:
            return ConnectorTestResult(False, "; ".join(errors))
        return CSVConnector().test_connection(self._inner_config(config), workspace)

    def fetch(self, config, workspace=None):
        return CSVConnector().fetch(self._inner_config(config), workspace)


# ============================================================================
# BASt Dauerzählstellen (automatic traffic counts)
# ============================================================================


class BASTCountsConnector(BaseConnector):
    """BASt Dauerzählstellen — automatic traffic count stations (federal roads).

    Reads the annual aggregate CSV published by the Bundesanstalt für
    Straßenwesen. Semicolon-delimited, latin-1, with columns ``Breite``
    and ``Laenge`` for coordinates.
    License: DL-DE BY 2.0.
    """

    id = "bast_counts"
    display_name_de = "BASt — Dauerzählstellen (Verkehrszählung)"
    display_name_en = "BASt — permanent count stations (traffic)"
    description_de = (
        "Automatische Verkehrszählstellen auf Bundesstraßen und Autobahnen "
        "(BASt, jährliche Aggregate, DL-DE BY 2.0). Nur Download-URL angeben."
    )
    description_en = (
        "Automatic traffic count stations on federal roads (BASt, annual "
        "aggregates, DL-DE BY 2.0). Just supply the download URL."
    )

    config_schema = {
        "url": {
            "type": "string",
            "required": True,
            "label": "BASt CSV download URL",
        },
    }

    def validate_config(self, config):
        if not config.get("url"):
            return ["url is required."]
        return []

    def _inner_config(self, config):
        return {
            "url": config["url"],
            "delimiter": ";",
            "encoding": "latin-1",
            "lat_col": "Breite",
            "lon_col": "Laenge",
        }

    def test_connection(self, config, workspace=None):
        errors = self.validate_config(config)
        if errors:
            return ConnectorTestResult(False, "; ".join(errors))
        return CSVConnector().test_connection(self._inner_config(config), workspace)

    def fetch(self, config, workspace=None):
        return CSVConnector().fetch(self._inner_config(config), workspace)
