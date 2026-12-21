"""Mode Ambilight : les couleurs des bords de l'écran."""
from __future__ import annotations

from dataclasses import replace

import numpy as np

from .. import system
from ..capture import SampleOptions, ScreenSampler
from ..colors import Smoother, correct
from ..protected import BLACK_SHARE, ProtectedDetector
from .base import Mode, Param
from ..i18n import later, tr

GLOW = (150, 85, 40)        # lueur d'ambiance chaude (avant corrections) quand la vidéo est protégée


class AmbilightMode(Mode):
    id = "ambilight"
    title = later("Ambilight")
    summary = later("Prolonge l'image de l'écran sur les bords")
    icon = ""
    params = (
        Param("preset", later("Style"), "choice", "balanced",
              desc=later("Un réglage de départ pour le lissage et les couleurs"),
              options=(("cinema", later("Cinéma")), ("balanced", later("Équilibré")), ("game", later("Jeu"))),
              applies={
                  "cinema": {"smoothing": 0.6, "saturation": 1.3, "reactivity": 0.5, "edge": 0.4, "dark": 0.75},
                  "balanced": {"smoothing": 0.4, "saturation": 1.6, "reactivity": 0.7, "edge": 0.5, "dark": 0.6},
                  "game": {"smoothing": 0.15, "saturation": 2.0, "reactivity": 0.9, "edge": 0.7, "dark": 0.45},
              }),
        Param("smoothing", later("Lissage"), "slider", 0.4, later("Haut : transitions douces. Bas : réaction immédiate"),
              min=0.0, max=0.95, old_defaults=(0.5,)),
        Param("saturation", later("Saturation"), "slider", 1.6, later("Intensité des couleurs : monte-la pour des couleurs plus vives "
              "(les gris et les blancs ne sont pas touchés)"), min=0.0, max=3.5, old_defaults=(1.35, 2.0)),
        Param("reactivity", later("Réaction aux changements"), "slider", 0.7, later("Haut : un changement de scène est suivi tout de suite, "
              "le lissage ne sert qu'à calmer les petites variations"), min=0.0, max=1.0),
        Param("edge", later("Précision au bord"), "slider", 0.5, later("Haut : seule la frange au bord de l'écran compte "
              "(les LED suivent ce qui touche le bord). Bas : toute la bande est moyennée"), min=0.0, max=1.0),
        Param("vivid", later("Couleurs franches"), "slider", 0.5, later("Haut : une couleur franche (un rouge, un bleu) l'emporte "
              "sur les tons ternes de la zone au lieu de se mélanger en brun"), min=0.0, max=1.0),
        Param("dark", later("Scènes sombres"), "slider", 0.6, later("Haut : une scène sombre reste sombre sur les LED, comme à "
              "l'écran. Bas : les LED gardent une lueur même quand l'image est sombre (les tons clairs et les couleurs "
              "vives ne changent pas)"), min=0.0, max=1.0),
        Param("protected", later("Vidéo protégée (Netflix, Disney+…)"), "choice", "glow",
              desc=later("Ces services empêchent toute capture de leurs vidéos : l'app ne voit que du noir. "
                   "Ce que font alors les LED"),
              options=(("glow", later("Lueur d'ambiance")), ("off", later("Éteintes")))),
        Param("bars", later("Ignorer les bandes noires"), "toggle", True, later("Films en 21:9 ou 4:3 : les LED suivent l'image "
              "et pas les bandes noires")),
        Param("wb_r", later("Balance — rouge"), "slider", 1.0, later("Chaque canal est un gain : 1 = rien de modifié"), min=0.0, max=1.0),
        Param("wb_g", later("Balance — vert"), "slider", 1.0, min=0.0, max=1.0, old_defaults=(0.92,)),
        Param("wb_b", later("Balance — bleu"), "slider", 1.0, later("Baisse-le si le blanc des LED est trop froid"), min=0.0, max=1.0,
              old_defaults=(0.70,)),
        Param("gamma", later("Gamma"), "slider", 1.0, later("1 = couleurs franches. Plus haut : tons moyens plus sombres et ternes"),
              min=1.0, max=3.0, expert=True, old_defaults=(2.2,)),
        Param("linear", later("Moyenne en lumière réelle"), "toggle", True, later("Mélange les pixels comme la lumière se mélange vraiment "
              "(plus fidèle et plus lumineux que la moyenne des valeurs)"), expert=True),
        Param("steady", later("Stabilité"), "slider", 3.0, later("Variation minimale (sur 255) pour qu'une LED change : "
              "évite qu'elles tremblent quand presque rien ne bouge"), min=0.0, max=12.0, fmt="{:.0f}", expert=True),
        Param("black_below", later("Noir en dessous de"), "slider", 10.0, later("Quand l'écran est sous ce niveau (sur 255), la LED reste éteinte : "
              "évite le scintillement des scènes sombres"), min=0.0, max=40.0, fmt="{:.0f}", expert=True),
    )

    def open(self) -> None:
        self._held: np.ndarray | None = None
        self._held_screen: np.ndarray | None = None
        self._smoother = Smoother()
        self._sampler = ScreenSampler(self.ctx.settings, self.ctx.grab, self.ctx.screen_size)
        self._sampler.__enter__()
        foreground = self.ctx.foreground if self.ctx.grab is not None else system.foreground_window
        self._protected = ProtectedDetector(foreground, self._sampler.monitor_rect)
        self._clock = 0.0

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
        self._clock += max(dt, 0.0)
        service = self._protected.update(self._sampler.lit < BLACK_SHARE, self._clock)
        horizontal, vertical = self._sampler.bars_percent
        self.status = (tr("Bandes noires ignorées : {} % en haut et en bas", horizontal) if horizontal >= 3 else
                       tr("Bandes noires ignorées : {} % sur les côtés", vertical) if vertical >= 3 else "")
        self.alert = ""
        if service:
            glow = p["protected"] == "glow"
            self.status = (tr("{} protège ses vidéos contre la copie : l'app ne voit que du noir.", service) + " "
                           + (tr("Lueur d'ambiance à la place.") if glow else tr("LED éteintes (réglage « Vidéo protégée »).")))
            self.alert = (tr("{} bloque la capture de ses vidéos (protection anti-copie).", service) + " "
                          + (tr("Les LED passent en lueur d'ambiance.") if glow else tr("Les LED restent éteintes.")))
            raw = np.tile(np.asarray(GLOW if glow else (0, 0, 0), np.float32), (len(raw), 1))
        smoothed = self._smoother.update(raw, colors.smoothing, dt, p["reactivity"])
        black = smoothed.max(axis=1) <= p["black_below"] if p["black_below"] > 0 else None
        return self._stabilize(correct(smoothed, colors, p["dark"]), smoothed, p["steady"], black)

    def _stabilize(self, frame: np.ndarray, screen: np.ndarray, steady: float, black: np.ndarray | None) -> np.ndarray:
        """Anti-scintillement : le quasi-noir reste noir, et une LED ne bouge pas pour une variation infime.

        Les deux seuils se lisent sur l'écran (`screen`, avant les corrections), pas sur la valeur envoyée : la courbe
        des scènes sombres écrase les tons foncés et étire un peu les tons moyens, elle ne doit changer ni ce qui
        compte comme noir ni ce qui compte comme une variation infime.
        `black` : LED dont la zone de l'écran est sous le seuil « Noir en dessous de ».
        """
        out = frame.astype(np.int16)
        screen = np.asarray(screen, dtype=np.float32)
        if black is not None:
            out[black] = 0
        held, held_screen = self._held, self._held_screen
        if steady > 0 and held is not None and held.shape == out.shape:
            still = np.abs(screen - held_screen).max(axis=1) < steady
            still &= out.any(axis=1) == held.any(axis=1)      # un passage au noir (ou du noir) n'est jamais retenu
            out[still] = held[still]
            screen = screen.copy()
            screen[still] = held_screen[still]                # une lente dérive finit par compter : on compare à l'ancienne
        self._held, self._held_screen = out, screen
        return out.astype(np.uint8)
