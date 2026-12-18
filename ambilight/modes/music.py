"""Mode Musique : les LED réagissent au son que joue le PC."""
from __future__ import annotations

import numpy as np

from ..audio import LoopbackAnalyzer
from .base import Mode, Param
from .effects import SWATCHES
from .util import hex_to_rgb, hsv_to_rgb

BANDS = 24


class MusicMode(Mode):
    id = "music"
    title = "Musique"
    summary = "Réagit au son joué par le PC"
    icon = ""
    params = (
        Param("style", "Style", "choice", "spectrum",
              options=(("spectrum", "Spectre"), ("pulse", "Pulsation"))),
        Param("color", "Couleur", "color", "#ff8395", "Couleur des pulsations", options=SWATCHES,
              visible_if=("style", "pulse")),
        Param("sensitivity", "Sensibilité", "slider", 1.0, "Monte-la si les LED restent timides",
              min=0.3, max=3.0, fmt="{:.1f}"),
        Param("decay", "Retombée", "slider", 0.6, "Haut : les barres retombent lentement", min=0.0, max=0.95),
    )

    def open(self) -> None:
        self._audio = LoopbackAnalyzer(BANDS)
        self._smooth = np.zeros(BANDS, dtype=np.float32)
        if not self._audio.start():
            self.status = self._audio.error

    def close(self) -> None:
        audio = getattr(self, "_audio", None)
        if audio is not None:
            audio.stop()

    def render(self, dt: float) -> np.ndarray:
        p = self.p
        levels = np.clip(self._audio.levels() * p["sensitivity"], 0.0, 1.0) ** 1.5
        # montée immédiate, retombée progressive
        decayed = self._smooth * p["decay"]
        self._smooth = np.maximum(levels, decayed)
        n = self.ctx.n

        if p["style"] == "pulse":
            bass = float(self._smooth[:4].mean())
            return np.tile(hex_to_rgb(p["color"]) * np.float32(bass), (n, 1))

        # Spectre : les graves au début de la bande, les aigus à la fin, teinte selon la fréquence.
        pos = np.linspace(0.0, 1.0, n, dtype=np.float32)
        level = np.interp(pos * (BANDS - 1), np.arange(BANDS), self._smooth)
        hue = 0.62 + (1.0 - pos) * 0.38                              # bleu (aigus) -> rose (graves)
        return hsv_to_rgb(hue, 0.85, 1.0) * level[:, None]
