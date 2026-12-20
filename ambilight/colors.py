"""Traitement des couleurs : lissage, saturation, gamma, balance des blancs, luminosité.

Il n'y a volontairement PAS de normalisation « canal max = 255 » : elle
délave les couleurs.
"""
from __future__ import annotations

import numpy as np

from .config import Settings

_LUMA = np.array([0.299, 0.587, 0.114], dtype=np.float32)


ADAPT_RANGE = 70.0          # écart (sur 255) à partir duquel un changement n'est plus lissé du tout
NEUTRAL_RAMP = 0.22         # écart max-min (0-1) à partir duquel la saturation s'applique en entier
REFERENCE_DT = 1 / 30       # le réglage de lissage se lit « par image à 30 images/s »
DARK_MAX = 1.5              # « Scènes sombres » à 1 : exposant 2,5 sur le quasi-noir (un écran est vers 2,2)


class Smoother:
    """Moyenne mobile exponentielle : état = s * état + (1 - s) * image.

    Avec `dt`, le lissage dure le même temps quelle que soit la cadence (s^(dt*30) par image) :
    plus d'images par seconde ne rend pas les LED plus lentes ni plus brusques.
    """

    def __init__(self) -> None:
        self._state: np.ndarray | None = None

    def reset(self) -> None:
        self._state = None

    def update(self, frame: np.ndarray, smoothing: float, dt: float | None = None,
               reactivity: float = 0.0) -> np.ndarray:
        """`reactivity` (0-1) : plus un changement est grand, moins il est lissé. Un changement de plan est suivi
        presque tout de suite ; le lissage ne sert qu'à calmer les petites variations (bruit, scintillement)."""
        frame = np.asarray(frame, dtype=np.float32)
        if dt is not None and 0 < smoothing < 1:
            smoothing = smoothing ** (min(max(dt, 1e-3), 0.25) / REFERENCE_DT)
        if self._state is None or self._state.shape != frame.shape or smoothing <= 0:
            self._state = frame.copy()
        elif reactivity > 0 and smoothing > 0:
            jump = np.abs(frame - self._state).max(axis=1, keepdims=True)
            factor = smoothing * (1.0 - reactivity * np.clip(jump / ADAPT_RANGE, 0.0, 1.0))
            self._state *= factor
            self._state += (1.0 - factor) * frame
        else:
            self._state *= smoothing
            self._state += (1.0 - smoothing) * frame
        return self._state


def dark_curve(x: np.ndarray, strength: float) -> np.ndarray:
    """Assombrit les tons foncés comme le fait un écran, sans toucher aux tons clairs ni aux teintes.

    Une LED émet une lumière proportionnelle à la valeur reçue ; un écran, lui, rend une valeur de 25 sur 255
    environ 10 fois plus sombre que ça (gamma ~2,2). Sans correction, une scène sombre éclaire donc la pièce
    bien plus que l'image. La courbe agit sur l'intensité (canal le plus fort) avec un exposant qui va de
    1 + 1,5 × `strength` sur le noir à 1 sur le blanc : les couleurs vives et les tons clairs restent tels quels,
    et le rapport entre canaux (la teinte, la saturation) est conservé.
    """
    if strength <= 0:
        return x
    v = x.max(axis=1, keepdims=True)
    safe = np.maximum(v, np.float32(1e-6))
    exponent = 1.0 + np.float32(strength * DARK_MAX) * (1.0 - v) ** 2
    return x * (safe ** exponent / safe)


def correct(rgb: np.ndarray, settings: Settings, dark: float = 0.0) -> np.ndarray:
    """RGB flottant 0-255, forme (N, 3) -> RGB uint8 corrigé.

    Ordre : saturation, scènes sombres (`dark`, 0-1), gamma, balance des blancs, luminosité.
    """
    x = np.clip(np.asarray(rgb, dtype=np.float32) / 255.0, 0.0, 1.0)

    gray = (x @ _LUMA)[:, None]
    # Le gain monte avec la « couleur » déjà présente : un blanc, un gris ou un beige à peine teinté
    # ne doit pas virer au jaune ou à l'orange sous prétexte qu'on veut des couleurs vives.
    chroma = (x.max(axis=1) - x.min(axis=1))[:, None]
    ramp = np.clip(chroma / np.float32(NEUTRAL_RAMP), 0.0, 1.0)
    ramp = ramp * ramp * (3.0 - 2.0 * ramp)
    gain = 1.0 + (np.float32(settings.saturation) - 1.0) * ramp
    x = np.clip(gray + (x - gray) * gain, 0.0, 1.0)

    x = dark_curve(x, dark)
    x = x ** np.float32(settings.gamma)
    x = x * np.asarray(settings.white_balance, dtype=np.float32)
    x = x * np.float32(settings.brightness)

    return np.clip(np.rint(x * 255.0), 0, 255).astype(np.uint8)


def reorder_channels(rgb: np.ndarray, color_order: str) -> np.ndarray:
    """Réordonne les canaux RGB selon l'ordre attendu par les LED (ex. « GRB »)."""
    indices = ["RGB".index(c) for c in color_order.upper()]
    return np.ascontiguousarray(rgb[:, indices])
