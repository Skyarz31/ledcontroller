"""Briques communes des modes : paramètres décrits par des données, classe de base."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from ..config import Settings

HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


@dataclass(frozen=True, eq=False)
class Param:
    """Un réglage d'un mode. L'interface est générée à partir de ces descriptions.

    kind :
      "slider" : min, max, fmt (format du nombre affiché)
      "toggle" : interrupteur
      "choice" : options = ((valeur, libellé), ...) ; `applies` = {valeur: {clé: valeur}}
                 règle d'autres paramètres quand on choisit cette valeur
      "color"  : #rrggbb ; options = ((#rrggbb, nom), ...) : pastilles proposées
    """
    key: str
    label: str
    kind: str
    default: Any
    desc: str = ""
    min: float = 0.0
    max: float = 1.0
    fmt: str = "{:.2f}"
    options: tuple = ()
    applies: dict = field(default_factory=dict)
    visible_if: tuple | None = None   # (clé, valeur) : affiché seulement si params[clé] == valeur
    expert: bool = False
    old_defaults: tuple = ()          # anciens défauts : un réglage resté à l'un d'eux passe au nouveau (migration)

    def coerce(self, value: Any) -> Any:
        """Ramène une valeur lue dans un JSON à une valeur valide (sinon le défaut)."""
        try:
            if self.kind == "slider":
                return min(max(float(value), self.min), self.max)
            if self.kind == "toggle":
                return bool(value) if isinstance(value, (bool, int)) else self.default
            if self.kind == "color":
                text = str(value).lower()
                return text if HEX_RE.match(text) else self.default
            if self.kind == "choice":
                return value if value in {v for v, _ in self.options} else self.default
        except (TypeError, ValueError):
            pass
        return self.default

    def is_visible(self, params: dict) -> bool:
        if self.visible_if is None:
            return True
        key, wanted = self.visible_if
        return params.get(key) == wanted


@dataclass
class ModeContext:
    settings: Settings
    params: dict                       # réglages vivants de ce mode (modifiés par l'interface)
    grab: Any = None                   # faux écran, pour les tests
    screen_size: tuple | None = None
    foreground: Any = None             # fausse fenêtre au premier plan, pour les tests (avec `grab`)

    @property
    def n(self) -> int:
        return self.settings.total_leds


class Mode:
    """Un mode d'éclairage. `render` renvoie une image (N, 3), RGB 0-255, dans l'ordre de la bande."""

    id = ""
    title = ""
    summary = ""
    icon = ""                          # glyphe Segoe Fluent Icons
    params: tuple[Param, ...] = ()

    def __init__(self, ctx: ModeContext) -> None:
        self.ctx = ctx
        self.status = ""               # message affiché dans l'interface (ex. « audio indisponible »)
        self.alert = ""                # à signaler une fois par une notification (vide : rien)

    @property
    def p(self) -> dict:
        return self.ctx.params

    @classmethod
    def defaults(cls) -> dict:
        return {p.key: p.default for p in cls.params}

    @classmethod
    def sanitize(cls, saved: dict | None) -> dict:
        """Réglages enregistrés + valeurs par défaut pour tout ce qui manque ou est invalide."""
        saved = saved if isinstance(saved, dict) else {}
        return {p.key: p.coerce(saved.get(p.key, p.default)) for p in cls.params}

    @classmethod
    def migrate(cls, saved: dict | None) -> dict | None:
        """Réglages d'une ancienne version : ceux restés à un ancien défaut prennent le nouveau défaut."""
        if not isinstance(saved, dict):
            return saved
        moved = dict(saved)
        for p in cls.params:
            if p.key in moved and any(moved[p.key] == old for old in p.old_defaults):
                moved[p.key] = p.default
        return moved

    def open(self) -> None:
        """Appelé dans le thread de rendu avant la première image."""

    def close(self) -> None:
        pass

    def render(self, dt: float) -> np.ndarray:
        raise NotImplementedError
