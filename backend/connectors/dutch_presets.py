"""Dutch national data-source presets.

BRON (Bestand geRegistreerde Ongevallen in Nederland) is the national register
of police-recorded road accidents, published by Rijkswaterstaat as an open WFS.
This preset covers any Dutch municipality: the workspace bounds select the area.
"""

from __future__ import annotations

from .base import BaseConnector, ConnectorTestResult, FetchResult
from .wfs_connector import WFSConnector

BRON_WFS_URL = (
    "https://geo.rijkswaterstaat.nl/services/ogc/gdr/verkeersongevallen_nederland/ows"
)
BRON_DEFAULT_LAYER = "ongevallen_2022_2024"

# BRON publishes three outcomes. "Letsel" covers every injury from a bruise to a
# life-changing one, so it gets its own value instead of being passed off as minor.
_OUTCOME = {
    "dodelijk": "fatal",
    "letsel": "injury",
    "uitsluitend materiele schade": "damage_only",
}

_MODES = {
    "fiets": "cyclist",
    "e-bike": "cyclist",
    "voetganger": "pedestrian",
    "scootmobiel": "pedestrian",
    "personenauto": "car",
    "bestelauto": "car",
    "brommobiel": "car",
    "vrachtauto": "truck",
    "trekker": "truck",
    "bus": "bus",
    "motor": "motorbike",
    "bromfiets": "moped",
    "snorfiets": "moped",
    "trein/tram": "tram",
}

_LIGHT = {"daglicht": "day", "duisternis": "night", "schemer": "twilight"}


class BRONAccidentConnector(BaseConnector):
    id = "bron_nl"
    display_name_de = "BRON — Verkehrsunfälle Niederlande"
    display_name_en = "BRON — road accidents, Netherlands"
    description_de = (
        "Polizeilich registrierte Verkehrsunfälle in den Niederlanden "
        "(Rijkswaterstaat, WFS). Funktioniert für jede niederländische Gemeinde. "
        "BRON unterscheidet nur tödlich / Verletzte / Sachschaden, nicht schwer / leicht."
    )
    description_en = (
        "Police-recorded road accidents in the Netherlands (Rijkswaterstaat, WFS). "
        "Works for any Dutch municipality. BRON only separates fatal, injury and "
        "damage-only accidents; it does not say how serious an injury was."
    )

    config_schema = {
        "layer": {
            "type": "string",
            "default": BRON_DEFAULT_LAYER,
            "label": "WFS layer (one year or a range, e.g. ongevallen_2022_2024)",
        },
        "include_damage_only": {
            "type": "boolean",
            "default": False,
            "label": "Also load accidents without injuries",
        },
        "url": {"type": "string", "default": BRON_WFS_URL, "label": "WFS endpoint URL"},
    }

    def validate_config(self, config):
        return []

    @staticmethod
    def _inner_config(config):
        return {
            "url": config.get("url") or BRON_WFS_URL,
            "layer_name": config.get("layer") or BRON_DEFAULT_LAYER,
        }

    def test_connection(self, config, workspace=None):
        if getattr(workspace, "bounds", None) is None:
            return ConnectorTestResult(
                False, "The workspace needs a boundary; the register covers the whole country."
            )
        return WFSConnector().test_connection(self._inner_config(config), workspace)

    def fetch(self, config, workspace=None):
        if getattr(workspace, "bounds", None) is None:
            raise ValueError(
                "The workspace needs a boundary; the register covers the whole country."
            )
        raw = WFSConnector().fetch(self._inner_config(config), workspace)
        keep_damage = bool(config.get("include_damage_only"))
        features, damage_only, street_level = [], 0, 0
        for feature in raw.feature_collection["features"]:
            normalized = _normalize(feature)
            if normalized is None:
                continue
            props = normalized["properties"]
            if props["severity"] == "damage_only":
                damage_only += 1
                if not keep_damage:
                    continue
            street_level += props["location_precision"] == "street"
            features.append(normalized)
        return FetchResult(
            feature_collection={"type": "FeatureCollection", "features": features},
            record_count=len(features),
            warnings=list(raw.warnings),
            diagnostics={
                "damage_only_records": damage_only,
                "damage_only_included": keep_damage,
                "located_to_street_only": street_level,
            },
        )


def _normalize(feature):
    geometry = feature.get("geometry") or {}
    if geometry.get("type") != "Point":
        return None
    p = feature.get("properties") or {}
    severity = _OUTCOME.get(_text(p.get("verkeersongeval_afloop")))
    if severity is None:
        return None

    modes = []
    for key in ("partij_1_objecttype", "partij_2_objecttype"):
        mode = _MODES.get(_text(p.get(key)))
        if mode:
            modes.append(mode)

    return {
        "type": "Feature",
        "geometry": geometry,
        "properties": {
            "record_id": p.get("verkeersongeval_nummer"),
            "severity": severity,
            # BRON publishes the year only, so no date is made up.
            "date": None,
            "year": p.get("jaar_ongeval"),
            "time_of_day": _LIGHT.get(_text(p.get("lichtgesteldheid")), "unknown"),
            "weather": _weather(p.get("weersgesteldheid")),
            "involved_modes": modes,
            "vulnerable_road_user": "cyclist" in modes or "pedestrian" in modes,
            "speed_limit": p.get("maximum_snelheid"),
            "intersection_type": _intersection(p.get("wegsituatie")),
            "street_name": p.get("straatnaam"),
            "location_precision": _precision(p.get("niveau_koppelen")),
        },
    }


def _text(value) -> str:
    return str(value or "").strip().lower()


def _weather(value) -> str:
    text = _text(value)
    if "sneeuw" in text:
        return "snow"
    if "regen" in text:
        return "wet"
    return "dry" if "droog" in text else "unknown"


def _intersection(value) -> str:
    text = _text(value)
    if "rotonde" in text:
        return "roundabout"
    if "4 takken" in text:
        return "crossing"
    if "3 takken" in text:
        return "t_junction"
    return "none" if text else "unknown"


def _precision(value) -> str:
    text = _text(value)
    if "exact" in text:
        return "exact"
    return "junction" if "kruispunt" in text else "street"
