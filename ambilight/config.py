"""Configuration de l'ambilight.

Modifie les constantes de la section CONFIGURATION ci-dessous : ce sont les
valeurs par défaut. Un fichier JSON (config.json, écrit par l'interface)
les surcharge ensuite.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, fields
from pathlib import Path

from . import paths

# ============================================================================
# CONFIGURATION
# ============================================================================

# --- Bande LED -------------------------------------------------------------
# Nombre de LED par côté de l'écran (0 si le côté n'a pas de LED).
# Par défaut : le PC SYNC Backlight de 63 LED (haut, gauche, droite) sur un écran de 27". L'application
# relit le vrai nombre dans le contrôleur et le reprend toute seule (page Matériel > Détecter).
LEDS_TOP = 29
LEDS_RIGHT = 17
LEDS_BOTTOM = 0
LEDS_LEFT = 17

# Ordre dans lequel la bande passe par les côtés, en partant de la LED 1.
# Chaque côté est parcouru dans le sens horaire (haut : gauche -> droite,
# droite : haut -> bas, bas : droite -> gauche, gauche : bas -> haut).
# Bande qui démarre en bas à gauche et monte : ("left", "top", "right", "bottom").
# Bande qui démarre en bas à droite et monte (sens anti-horaire, comme DX Light) : voir REVERSE_STRIP.
SIDE_ORDER = ("bottom", "left", "top", "right")

# True : inverse toute la bande (sens anti-horaire). Appliqué APRES SIDE_ORDER.
REVERSE_STRIP = True

# Ordre des couleurs attendu par les LED : "RGB", "GRB", "BRG", ...
COLOR_ORDER = "RGB"

# --- Capture ---------------------------------------------------------------
MONITOR = "primary"  # "primary" = écran principal, ou numéro mss : 1, 2... (0 = tous les écrans)
FPS = 40             # images par seconde visées (la capture de l'écran limite à ~35-40)
BAND_DEPTH = 0.12    # profondeur des bandes analysées, en fraction de l'écran
PIXEL_STEP = 4       # un pixel sur N est lu, dans les deux directions

# --- Couleurs --------------------------------------------------------------
SMOOTHING = 0.4               # lissage EMA par 1/30 s : 0 = aucun, 0.95 = très lent
SATURATION = 1.6              # 1.0 = inchangé
GAMMA = 1.0                   # 1.0 = inchangé ; 2.2 assombrit les tons moyens (couleurs ternes)
WHITE_BALANCE = (1.0, 1.0, 1.0)     # gains R, G, B (baisse le bleu si le blanc est trop froid)
BRIGHTNESS = 1.0              # 0.0 à 1.0

# --- Liaison USB -----------------------------------------------------------
TRANSPORT = "auto"            # "auto", "serial" ou "hid"
SERIAL_PORT = None            # ex. "COM5" ; None = détection automatique
BAUDRATE = 115200
PACKET_DELAY = 0.004          # pause entre deux paquets, en secondes
SEND_ONLY_CHANGES = True      # n'envoie que les LED dont la couleur a changé
KEEPALIVE = 1.0               # renvoi complet au moins toutes les N secondes
FRAME_FORMAT = "auto"         # "auto" : trame groupée si le contrôleur la gère ; "sync" ou "sections" pour forcer

# ============================================================================

SIDES = ("top", "right", "bottom", "left")
TRANSPORTS = ("auto", "serial", "hid")
FRAME_FORMATS = ("auto", "sync", "sections")
MAX_LEDS = 254  # numéros de LED valides : 1 à 254 (le protocole s'arrête là)



@dataclass
class Settings:
    leds_top: int = LEDS_TOP
    leds_right: int = LEDS_RIGHT
    leds_bottom: int = LEDS_BOTTOM
    leds_left: int = LEDS_LEFT
    side_order: tuple = tuple(SIDE_ORDER)
    reverse_strip: bool = REVERSE_STRIP
    color_order: str = COLOR_ORDER

    monitor: int | str = MONITOR
    fps: float = FPS
    band_depth: float = BAND_DEPTH
    pixel_step: int = PIXEL_STEP

    smoothing: float = SMOOTHING
    saturation: float = SATURATION
    gamma: float = GAMMA
    white_balance: tuple = tuple(WHITE_BALANCE)
    brightness: float = BRIGHTNESS

    transport: str = TRANSPORT
    serial_port: str | None = SERIAL_PORT
    baudrate: int = BAUDRATE
    packet_delay: float = PACKET_DELAY
    send_only_changes: bool = SEND_ONLY_CHANGES
    keepalive: float = KEEPALIVE
    frame_format: str = FRAME_FORMAT

    # -- accès pratiques ----------------------------------------------------
    def leds_on(self, side: str) -> int:
        return getattr(self, f"leds_{side}")

    @property
    def total_leds(self) -> int:
        return sum(self.leds_on(side) for side in SIDES)

    # -- validation ---------------------------------------------------------
    def validate(self) -> "Settings":
        for side in SIDES:
            if self.leds_on(side) < 0:
                raise ValueError(f"leds_{side} doit être >= 0")
        if not 1 <= self.total_leds <= MAX_LEDS:
            raise ValueError(f"le total de LED doit être entre 1 et {MAX_LEDS}")
        if sorted(self.side_order) != sorted(SIDES):
            raise ValueError(f"side_order doit contenir exactement {SIDES}")
        if sorted(self.color_order.upper()) != ["B", "G", "R"]:
            raise ValueError("color_order doit être une permutation de RGB (ex. GRB)")
        if self.monitor != "primary" and not (isinstance(self.monitor, int) and self.monitor >= 0):
            raise ValueError('monitor doit être "primary" ou un entier >= 0')
        if not 1 <= self.fps <= 240:
            raise ValueError("fps doit être entre 1 et 240")
        if not 0 < self.band_depth <= 0.5:
            raise ValueError("band_depth doit être dans ]0, 0.5]")
        if self.pixel_step < 1:
            raise ValueError("pixel_step doit être >= 1")
        if not 0 <= self.smoothing < 1:
            raise ValueError("smoothing doit être dans [0, 1[")
        if self.saturation < 0:
            raise ValueError("saturation doit être >= 0")
        if self.gamma <= 0:
            raise ValueError("gamma doit être > 0")
        if len(self.white_balance) != 3 or any(g < 0 for g in self.white_balance):
            raise ValueError("white_balance doit être trois gains >= 0 (R, G, B)")
        if not 0 <= self.brightness <= 1:
            raise ValueError("brightness doit être dans [0, 1]")
        if self.transport not in TRANSPORTS:
            raise ValueError(f"transport doit être l'un de {TRANSPORTS}")
        if self.frame_format not in FRAME_FORMATS:
            raise ValueError(f"frame_format doit être l'un de {FRAME_FORMATS}")
        if self.packet_delay < 0 or self.keepalive <= 0:
            raise ValueError("packet_delay doit être >= 0 et keepalive > 0")
        return self

    # -- JSON ---------------------------------------------------------------
    @classmethod
    def from_dict(cls, data: dict) -> "Settings":
        known = {f.name for f in fields(cls)}
        unknown = set(data) - known
        if unknown:
            raise ValueError(f"clés inconnues dans la configuration : {sorted(unknown)}")
        data = dict(data)
        if "side_order" in data:
            data["side_order"] = tuple(data["side_order"])
        if "white_balance" in data:
            data["white_balance"] = tuple(float(g) for g in data["white_balance"])
        if "color_order" in data:
            data["color_order"] = str(data["color_order"]).upper()
        return cls(**data).validate()

    @classmethod
    def load(cls, path: Path | str | None = None) -> "Settings":
        """Charge le JSON s'il existe, sinon renvoie les valeurs par défaut."""
        path = Path(path) if path else paths.config_file()
        if not path.exists():
            return cls().validate()
        return cls.from_dict(json.loads(path.read_text(encoding="utf-8")))

    def save(self, path: Path | str | None = None) -> Path:
        path = Path(path) if path else paths.config_file()
        path.write_text(
            json.dumps(asdict(self), indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        return path
