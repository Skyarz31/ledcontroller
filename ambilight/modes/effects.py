"""Modes sans capture d'écran : couleur, arc-en-ciel, respiration, dégradé, comète, feu."""
from __future__ import annotations

import numpy as np

from .. import layout
from .base import Mode, Param
from .util import hex_to_rgb, hsv_to_rgb
from ..i18n import later

# Couleurs proposées en pastilles (valeur, nom)
SWATCHES = (
    ("#ff8395", later("Rose")), ("#395fce", later("Bleu")), ("#ff3b30", later("Rouge")), ("#ff9500", later("Orange")),
    ("#ffd60a", later("Jaune")), ("#34c759", later("Vert")), ("#00c7be", later("Turquoise")), ("#af52de", later("Violet")),
    ("#ffb36b", later("Blanc chaud")), ("#ffffff", later("Blanc")),
)


class SolidMode(Mode):
    id = "solid"
    title = later("Couleur")
    summary = later("Une couleur unie, comme une veilleuse")
    icon = ""
    params = (
        Param("color", later("Couleur"), "color", "#ffb36b", later("« Blanc chaud » pour une lumière douce"), options=SWATCHES),
    )

    def render(self, dt: float) -> np.ndarray:
        return np.tile(hex_to_rgb(self.p["color"]), (self.ctx.n, 1))


class RainbowMode(Mode):
    id = "rainbow"
    title = later("Arc-en-ciel")
    summary = later("Un dégradé de teintes qui défile")
    icon = ""
    params = (
        Param("speed", later("Vitesse"), "slider", 0.12, later("Tours complets par seconde"), min=0.0, max=1.0, fmt="{:.2f}"),
        Param("scale", later("Nombre d'arcs"), "slider", 1.0, later("Combien de fois les couleurs se répètent sur la bande"),
              min=0.25, max=4.0, fmt="{:.1f}"),
        Param("saturation", later("Saturation"), "slider", 1.0, min=0.0, max=1.0),
        Param("direction", later("Sens"), "choice", "forward", options=(("forward", later("Avant")), ("backward", later("Arrière")))),
    )

    def open(self) -> None:
        self._t = 0.0

    def render(self, dt: float) -> np.ndarray:
        p = self.p
        self._t += dt
        sign = 1.0 if p["direction"] == "forward" else -1.0
        pos = np.arange(self.ctx.n, dtype=np.float32) / self.ctx.n
        hue = pos * p["scale"] * sign + self._t * p["speed"] * sign
        return hsv_to_rgb(hue, p["saturation"], 1.0)


class BreathingMode(Mode):
    id = "breathing"
    title = later("Respiration")
    summary = later("La couleur monte et descend doucement")
    icon = ""
    params = (
        Param("color", later("Couleur"), "color", "#ff8395", options=SWATCHES, visible_if=("rainbow", False)),
        Param("rainbow", later("Changer de couleur"), "toggle", False, later("Une nouvelle teinte à chaque respiration")),
        Param("rate", later("Rythme"), "slider", 12.0, later("Respirations par minute"), min=4.0, max=40.0, fmt="{:.0f}"),
        Param("floor", later("Niveau minimum"), "slider", 0.04, later("Luminosité au creux de la respiration"), min=0.0, max=0.5),
    )

    def open(self) -> None:
        self._phase = 0.0
        self._cycle = 0

    def render(self, dt: float) -> np.ndarray:
        p = self.p
        self._phase += dt * p["rate"] / 60.0
        if self._phase >= 1.0:
            self._phase -= int(self._phase)
            self._cycle += 1
        wave = 0.5 - 0.5 * np.cos(2 * np.pi * self._phase)          # 0 -> 1 -> 0
        level = p["floor"] + (1.0 - p["floor"]) * wave ** 1.6
        if p["rainbow"]:
            color = hsv_to_rgb((self._cycle * 0.137) % 1.0, 1.0, 1.0)
        else:
            color = hex_to_rgb(p["color"])
        return np.tile(color * np.float32(level), (self.ctx.n, 1))


class GradientMode(Mode):
    id = "gradient"
    title = later("Dégradé")
    summary = later("Deux couleurs qui se fondent, fixes ou en mouvement")
    icon = ""
    params = (
        Param("color_a", later("Première couleur"), "color", "#395fce", options=SWATCHES),
        Param("color_b", later("Seconde couleur"), "color", "#ff8395", options=SWATCHES),
        Param("animated", later("Animé"), "toggle", True),
        Param("speed", later("Vitesse"), "slider", 0.08, later("Tours par seconde"), min=0.01, max=0.6,
              visible_if=("animated", True)),
    )

    def open(self) -> None:
        self._t = 0.0

    def render(self, dt: float) -> np.ndarray:
        p = self.p
        if p["animated"]:
            self._t += dt * p["speed"]
        pos = (np.arange(self.ctx.n, dtype=np.float32) / self.ctx.n + self._t) % 1.0
        mix = (1.0 - np.abs(2.0 * pos - 1.0))[:, None]               # va de A à B puis revient à A : sans coupure
        return hex_to_rgb(p["color_a"]) * (1 - mix) + hex_to_rgb(p["color_b"]) * mix


class CometMode(Mode):
    id = "comet"
    title = later("Comète")
    summary = later("Un point lumineux qui court sur la bande")
    icon = "\uE945"
    params = (
        Param("color", later("Couleur"), "color", "#5b84f0", options=SWATCHES),
        Param("speed", later("Vitesse"), "slider", 0.3, later("Tours par seconde"), min=0.05, max=1.5),
        Param("tail", later("Longueur de la traîne"), "slider", 0.25, min=0.03, max=0.8),
        Param("path", later("Trajet"), "choice", "loop", options=(("loop", later("En boucle")), ("bounce", later("Va-et-vient")))),
    )

    def open(self) -> None:
        self._t = 0.0

    def render(self, dt: float) -> np.ndarray:
        p = self.p
        n = self.ctx.n
        self._t += dt * p["speed"]
        phase = self._t % 1.0
        idx = np.arange(n)
        if p["path"] == "bounce":
            head = (1.0 - abs(2.0 * phase - 1.0)) * (n - 1)          # 0 -> n-1 -> 0
            behind = (head - idx) if phase < 0.5 else (idx - head)   # la traîne reste derrière la tête
        else:
            behind = (phase * n - idx) % n
        length = max(1.0, p["tail"] * n)
        level = np.where(behind >= 0, np.exp(-behind / (length / 3.0)), 0.0)
        level = np.where(behind > length, 0.0, level).astype(np.float32)
        return hex_to_rgb(p["color"]) * level[:, None]


class FireMode(Mode):
    id = "fire"
    title = later("Feu")
    summary = later("Des flammes plus vives vers le bas de l'écran")
    icon = "\uEB42"
    params = (
        Param("intensity", later("Intensité"), "slider", 1.0, later("Hauteur et éclat des flammes"), min=0.3, max=1.5),
        Param("speed", later("Agitation"), "slider", 1.0, min=0.3, max=3.0, fmt="{:.1f}"),
    )
    STEP = 1.0 / 30.0

    def open(self) -> None:
        n = self.ctx.n
        positions = np.array(layout.led_positions(self.ctx.settings), dtype=np.float32).reshape(-1, 2)
        height = positions[:, 1]                                       # y = 0 en haut, 1 en bas
        self._base = (0.3 + 0.7 * height ** 1.3).astype(np.float32)
        self._rng = np.random.default_rng()
        self._flicker = self._rng.random(n).astype(np.float32)
        self._acc = 0.0

    def render(self, dt: float) -> np.ndarray:
        p = self.p
        self._acc += dt * p["speed"]
        while self._acc >= self.STEP:
            self._acc -= self.STEP
            target = self._rng.random(self.ctx.n).astype(np.float32)
            self._flicker = 0.78 * self._flicker + 0.22 * target
            padded = np.pad(self._flicker, 1, mode="edge")             # les voisines vacillent ensemble
            self._flicker = 0.25 * padded[:-2] + 0.5 * padded[1:-1] + 0.25 * padded[2:]
        heat = np.clip(self._base * (0.35 + 1.1 * self._flicker) * p["intensity"], 0.0, 1.0)
        r = np.clip(heat * 3.0, 0.0, 1.0)
        g = np.clip(heat * 3.0 - 1.0, 0.0, 1.0) ** 1.4
        b = np.clip(heat * 3.0 - 2.4, 0.0, 1.0) * 0.6
        return np.stack([r, g, b], axis=1) * 255.0
