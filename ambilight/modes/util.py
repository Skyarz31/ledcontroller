"""Fonctions de couleur communes aux modes."""
from __future__ import annotations

import numpy as np


def hex_to_rgb(value: str) -> np.ndarray:
    """'#ff8395' -> array([255, 131, 149], float32)."""
    value = value.lstrip("#")
    return np.array([int(value[i:i + 2], 16) for i in (0, 2, 4)], dtype=np.float32)


def hsv_to_rgb(h, s, v) -> np.ndarray:
    """Teinte/saturation/valeur (0-1, tableaux compatibles) -> RGB float32 0-255, forme (..., 3)."""
    h, s, v = np.broadcast_arrays(np.asarray(h, np.float32), np.asarray(s, np.float32), np.asarray(v, np.float32))
    h6 = (h % 1.0) * 6.0
    sector = np.floor(h6)
    f = h6 - sector
    i = sector.astype(int) % 6
    p = v * (1 - s)
    q = v * (1 - s * f)
    t = v * (1 - s * (1 - f))
    r = np.choose(i, [v, q, p, p, t, v])
    g = np.choose(i, [t, v, v, q, p, p])
    b = np.choose(i, [p, p, t, v, v, q])
    return (np.stack([r, g, b], axis=-1) * 255.0).astype(np.float32)
