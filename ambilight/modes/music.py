"""Mode Musique : les LED réagissent au son que joue le PC."""
from __future__ import annotations

import numpy as np

from ..audio import LoopbackAnalyzer
from .base import Mode, Param
from .effects import SWATCHES
from .util import hex_to_rgb, hsv_to_rgb
from ..i18n import later

BANDS = 24


class MusicMode(Mode):
    id = "music"
    title = later("Musique")
    summary = later("Réagit au son joué par le PC")
    icon = ""
    params = (
        Param("style", later("Style"), "choice", "spectrum",
              options=(("spectrum", later("Spectre")), ("pulse", later("Pulsation")))),
        Param("color", later("Couleur"), "color", "#ff8395", later("Couleur des pulsations"), options=SWATCHES,
              visible_if=("style", "pulse")),
        Param("sensitivity", later("Sensibilité"), "slider", 1.0, later("Monte-la si les LED restent timides"),
              min=0.3, max=3.0, fmt="{:.1f}"),
        Param("decay", later("Retombée"), "slider", 0.6, later("Haut : les barres retombent lentement"), min=0.0, max=0.95),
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
