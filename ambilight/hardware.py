"""Ce que le contrôleur sait de lui-même, et la disposition de bande qu'on en déduit.

Le contrôleur mémorise son nombre de LED : DX Light le lit à chaque connexion (commande 130) et
construit tout son ambilight dessus. L'ignorer, c'est laisser des LED figées au bout de la bande.
Ce que le contrôleur ne dit pas (nombre de côtés équipés, sens de pose, ordre des couleurs) est
réglé dans DX Light et enregistré dans son fichier de configuration : on peut le reprendre.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

from . import protocol
from .i18n import tr
from .config import MAX_LEDS
from .layout import strip_from_start

# LED par côté (horizontal, vertical) selon la taille d'écran, pour les produits qui les publient dans DX Light.
MONITOR_TABLE: dict[str, dict[int, tuple[int, int]]] = {
    "000603": {24: (26, 14), 27: (29, 17), 32: (35, 20), 34: (41, 17)},
    "000606": {24: (26, 14), 27: (26, 14), 32: (26, 14), 34: (26, 14)},
}
DEFAULT_ASPECT = 16 / 9
DX_LIGHT_CONFIG_ENV = "LEDCONTROLLER_DXLIGHT_CONFIG"


@dataclass(frozen=True)
class ControllerInfo:
    product: str                      # ex. "000603" (PC SYNC Backlight)
    display_size: int                 # pouces, réglé dans DX Light (0 = inconnu)
    lamps: int                        # nombre de LED du contrôleur
    uuid: str
    version: tuple[int, int, int]

    @property
    def version_text(self) -> str:
        return ".".join(str(v) for v in self.version)

    @property
    def sync_frames(self) -> bool:
        """Le micrologiciel accepte la trame groupée (DX Light l'utilise dès la version 1.0.3)."""
        return self.version > (1, 0, 2)

    @property
    def summary(self) -> str:
        size = " · " + tr("écran {}\"", self.display_size) if self.display_size else ""
        return tr("{} LED · micrologiciel {}", self.lamps, self.version_text) + size


def read_controller_info(transport, frame_id: int = 1) -> ControllerInfo | None:
    """Interroge le contrôleur (lecture seule). None s'il ne répond pas ou répond bizarrement."""
    try:
        report = transport.request(protocol.build_read_device_info(frame_id))
    except Exception:
        return None
    info = protocol.parse_device_info(report) if report else None
    if not info or not 0 < info["lamps"] <= MAX_LEDS:
        return None
    return ControllerInfo(info["product"], info["display_size"], info["lamps"], info["uuid"], info["version"])


# ---------------------------------------------------------------------------
# Réglages de DX Light
# ---------------------------------------------------------------------------
def dx_light_config_path() -> Path:
    override = os.environ.get(DX_LIGHT_CONFIG_ENV)
    if override:
        return Path(override)
    return Path(os.environ.get("APPDATA", "")) / "quiklight-desktop" / "config.json"


def dx_light_profile(path: Path | None = None) -> dict | None:
    """Réglages du premier contrôleur USB enregistré par DX Light (lecture seule), ou None."""
    path = path or dx_light_config_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    for device in data.get("devices") or []:
        if device.get("type") in ("hid", "serialport") and device.get("productType", "light") == "light":
            return {
                "product": str(device.get("id", "")),
                "lamps": int(device.get("lampsAmount") or 0),
                "edges": int(device.get("edgeNumber") or 3),
                "method": int(device.get("installationMethod") or 0),
                "wire_map": str(device.get("wireMap") or "").upper(),
                "display_size": int(device.get("displaySize") or 0),
            }
    return None


# ---------------------------------------------------------------------------
# Répartition des LED
# ---------------------------------------------------------------------------
def split_leds(lamps: int, edges: int = 3, display_size: int = 0, product: str = "",
               aspect: float = DEFAULT_ASPECT) -> dict[str, int]:
    """LED par côté pour `lamps` LED sur 3 côtés (haut, gauche, droite) ou 4. La somme vaut toujours `lamps`."""
    edges = 4 if edges >= 4 else 3
    aspect = max(aspect, 1 / aspect) if aspect > 0 else DEFAULT_ASPECT
    horizontal = vertical = None

    published = MONITOR_TABLE.get(product, {}).get(display_size)
    if published:
        h, v = published
        if (h + 2 * v if edges == 3 else 2 * (h + v)) == lamps:
            horizontal, vertical = h, v
    if horizontal is None:
        if edges == 3:
            horizontal = round(lamps * aspect / (aspect + 2))
            vertical = (lamps - horizontal) // 2
        else:
            horizontal = round(lamps * aspect / (2 * (1 + aspect)))
            vertical = (lamps - 2 * horizontal) // 2

    bottom = horizontal if edges == 4 else 0
    top = lamps - bottom - 2 * vertical          # le reste éventuel va en haut
    return {"top": top, "right": vertical, "bottom": bottom, "left": vertical}


def suggest_settings(info: ControllerInfo | None, profile: dict | None = None,
                     aspect: float = DEFAULT_ASPECT) -> dict | None:
    """Réglages de bande (nombre de LED, côtés, sens, ordre des couleurs) déduits du contrôleur et de DX Light.

    Le contrôleur ne connaît pas l'ordre des couleurs : sans indication valide de DX Light, `color_order` est
    absent du résultat, pour ne pas écraser celui que l'utilisateur a choisi.
    """
    lamps = info.lamps if info else (profile or {}).get("lamps", 0)
    if not lamps:
        return None
    profile = profile or {}
    product = info.product if info else profile.get("product", "")
    size = (info.display_size if info and info.display_size else profile.get("display_size", 0))
    sides = split_leds(lamps, profile.get("edges", 3), size, product, aspect)

    # DX Light numérote la bande depuis le coin bas-droit en remontant (méthode 1) ou depuis le bas-gauche (méthode 0)
    if profile.get("method", 0) == 1:
        order, reverse = strip_from_start("bottom-right", clockwise=False)
    else:
        order, reverse = strip_from_start("bottom-left", clockwise=True)
    suggestion = {
        "leds_top": sides["top"], "leds_right": sides["right"],
        "leds_bottom": sides["bottom"], "leds_left": sides["left"],
        "side_order": order, "reverse_strip": reverse,
    }
    wire = profile.get("wire_map", "")
    if sorted(wire) == ["B", "G", "R"]:
        suggestion["color_order"] = wire
    return suggestion
