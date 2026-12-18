"""Disposition de la bande : quelle LED regarde quelle zone de l'écran.

Chaque côté est d'abord décrit dans son sens « naturel » (horaire) :
  top    : gauche -> droite      right : haut -> bas
  bottom : droite -> gauche      left  : bas -> haut
La bande suit ensuite `side_order`, puis est retournée si `reverse_strip`.
"""
from __future__ import annotations

import numpy as np

from .config import SIDES, Settings

# Coins de départ possibles : le côté par lequel une bande horaire commence quand elle démarre à ce coin.
CORNERS = ("top-left", "top-right", "bottom-right", "bottom-left")
_FIRST_SIDE_CLOCKWISE = {"top-left": "top", "top-right": "right", "bottom-right": "bottom", "bottom-left": "left"}
# Coin où se termine chaque côté dans le sens horaire.
_CLOCKWISE_END = {"top": "top-right", "right": "bottom-right", "bottom": "bottom-left", "left": "top-left"}


def led_map(settings: Settings) -> list[tuple[str, int]]:
    """Pour chaque LED, dans l'ordre de la bande : (côté, rang dans le sens horaire)."""
    leds = [(side, k) for side in settings.side_order for k in range(settings.leds_on(side))]
    return leds[::-1] if settings.reverse_strip else leds


def assemble(side_colors: dict[str, np.ndarray], settings: Settings) -> np.ndarray:
    """Met bout à bout les couleurs de chaque côté (sens horaire) dans l'ordre de la bande."""
    parts = [side_colors[side] for side in settings.side_order if settings.leds_on(side)]
    strip = np.concatenate(parts, axis=0)
    return strip[::-1].copy() if settings.reverse_strip else strip


def _natural_position(side: str, k: int, n: int) -> tuple[float, float]:
    t = (k + 0.5) / n
    return {
        "top": (t, 0.0),
        "right": (1.0, t),
        "bottom": (1.0 - t, 1.0),
        "left": (0.0, 1.0 - t),
    }[side]


def led_positions(settings: Settings) -> list[tuple[float, float]]:
    """Position (x, y) de chaque LED sur le pourtour de l'écran, entre 0 et 1."""
    return [_natural_position(side, k, settings.leds_on(side)) for side, k in led_map(settings)]


def strip_from_start(corner: str, clockwise: bool) -> tuple[tuple[str, ...], bool]:
    """(side_order, reverse_strip) d'une bande qui démarre à `corner`, dans le sens horaire ou non."""
    sides = ("top", "right", "bottom", "left")
    if clockwise:
        first = sides.index(_FIRST_SIDE_CLOCKWISE[corner])
        return sides[first:] + sides[:first], False
    # Sens inverse : c'est la bande horaire qui FINIT à ce coin, parcourue à l'envers.
    last = next(side for side, end in _CLOCKWISE_END.items() if end == corner)
    last_index = sides.index(last)
    return sides[last_index + 1:] + sides[:last_index + 1], True


def describe_start(settings: Settings) -> tuple[str, bool] | None:
    """(coin de départ, sens horaire) correspondant aux réglages, ou None si l'ordre est personnalisé."""
    for corner in CORNERS:
        for clockwise in (True, False):
            if strip_from_start(corner, clockwise) == (tuple(settings.side_order), settings.reverse_strip):
                return corner, clockwise
    return None
