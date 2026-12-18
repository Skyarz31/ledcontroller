"""Mode Ambilight : les couleurs des bords de l'écran."""
from __future__ import annotations

from dataclasses import replace

import numpy as np

from ..capture import SampleOptions, ScreenSampler
from ..colors import Smoother, correct
from .base import Mode, Param


class AmbilightMode(Mode):
    id = "ambilight"
    title = "Ambilight"
    summary = "Prolonge l'image de l'écran sur les bords"
    icon = ""
    params = (
        Param("preset", "Style", "choice", "balanced",
              desc="Un réglage de départ pour le lissage et les couleurs",
              options=(("cinema", "Cinéma"), ("balanced", "Équilibré"), ("game", "Jeu")),
              applies={
                  "cinema": {"smoothing": 0.6, "saturation": 1.3, "reactivity": 0.5, "edge": 0.4},
                  "balanced": {"smoothing": 0.4, "saturation": 1.6, "reactivity": 0.7, "edge": 0.5},
                  "game": {"smoothing": 0.15, "saturation": 2.0, "reactivity": 0.9, "edge": 0.7},
              }),
        Param("smoothing", "Lissage", "slider", 0.4, "Haut : transitions douces. Bas : réaction immédiate",
              min=0.0, max=0.95, old_defaults=(0.5,)),
        Param("saturation", "Saturation", "slider", 1.6, "Intensité des couleurs : monte-la pour des couleurs plus vives "
              "(les gris et les blancs ne sont pas touchés)", min=0.0, max=3.5, old_defaults=(1.35, 2.0)),
        Param("reactivity", "Réaction aux changements", "slider", 0.7, "Haut : un changement de scène est suivi tout de suite, "
              "le lissage ne sert qu'à calmer les petites variations", min=0.0, max=1.0),
        Param("edge", "Précision au bord", "slider", 0.5, "Haut : seule la frange au bord de l'écran compte "
              "(les LED suivent ce qui touche le bord). Bas : toute la bande est moyennée", min=0.0, max=1.0),
        Param("vivid", "Couleurs franches", "slider", 0.5, "Haut : une couleur franche (un rouge, un bleu) l'emporte "
              "sur les tons ternes de la zone au lieu de se mélanger en brun", min=0.0, max=1.0),
        Param("bars", "Ignorer les bandes noires", "toggle", True, "Films en 21:9 ou 4:3 : les LED suivent l'image "
              "et pas les bandes noires"),
        Param("wb_r", "Balance — rouge", "slider", 1.0, "Chaque canal est un gain : 1 = rien de modifié", min=0.0, max=1.0),
        Param("wb_g", "Balance — vert", "slider", 1.0, min=0.0, max=1.0, old_defaults=(0.92,)),
        Param("wb_b", "Balance — bleu", "slider", 1.0, "Baisse-le si le blanc des LED est trop froid", min=0.0, max=1.0,
              old_defaults=(0.70,)),
        Param("gamma", "Gamma", "slider", 1.0, "1 = couleurs franches. Plus haut : tons moyens plus sombres et ternes",
              min=1.0, max=3.0, expert=True, old_defaults=(2.2,)),
        Param("linear", "Moyenne en lumière réelle", "toggle", True, "Mélange les pixels comme la lumière se mélange vraiment "
              "(plus fidèle et plus lumineux que la moyenne des valeurs)", expert=True),
        Param("steady", "Stabilité", "slider", 3.0, "Variation minimale (sur 255) pour qu'une LED change : "
              "évite qu'elles tremblent quand presque rien ne bouge", min=0.0, max=12.0, fmt="{:.0f}", expert=True),
        Param("black_below", "Noir en dessous de", "slider", 10.0, "Sous ce niveau (sur 255), la LED reste éteinte : "
              "évite le scintillement des scènes sombres", min=0.0, max=40.0, fmt="{:.0f}", expert=True),
    )

    def open(self) -> None:
        self._held: np.ndarray | None = None
        self._smoother = Smoother()
        self._sampler = ScreenSampler(self.ctx.settings, self.ctx.grab, self.ctx.screen_size)
        self._sampler.__enter__()

    def close(self) -> None:
        sampler, self._sampler = getattr(self, "_sampler", None), None
        if sampler is not None:
            sampler.__exit__(None, None, None)

    def render(self, dt: float) -> np.ndarray:
        p = self.p
        colors = replace(
            self.ctx.settings, smoothing=p["smoothing"], saturation=p["saturation"], gamma=p["gamma"],
            white_balance=(p["wb_r"], p["wb_g"], p["wb_b"]), brightness=1.0,
        )
        self._sampler.options = SampleOptions(linear=p["linear"], vivid=p["vivid"], edge_focus=p["edge"],
                                              black_bars=p["bars"])
        raw = self._sampler.sample()
        horizontal, vertical = self._sampler.bars_percent
        self.status = (f"Bandes noires ignorées : {horizontal} % en haut et en bas" if horizontal >= 3 else
                       f"Bandes noires ignorées : {vertical} % sur les côtés" if vertical >= 3 else "")
        smoothed = self._smoother.update(raw, colors.smoothing, dt, p["reactivity"])
        return self._stabilize(correct(smoothed, colors), p["steady"], p["black_below"])

    def _stabilize(self, frame: np.ndarray, steady: float, black_below: float) -> np.ndarray:
        """Anti-scintillement : le quasi-noir reste noir, et une LED ne bouge pas pour une variation infime."""
        out = frame.astype(np.int16)
        if black_below > 0:
            out[out.max(axis=1) <= black_below] = 0
        held = self._held
        if steady > 0 and held is not None and held.shape == out.shape:
            still = np.abs(out - held).max(axis=1) < steady
            still &= out.any(axis=1) == held.any(axis=1)      # un passage au noir (ou du noir) n'est jamais retenu
            out[still] = held[still]
        self._held = out
        return out.astype(np.uint8)


