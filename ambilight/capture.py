"""Capture de l'écran : bandes sur les bords, une zone par LED."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

import numpy as np

from . import layout
from .config import Settings
from .protected import lit_share

# grab((gauche, haut, largeur, hauteur)) -> tableau BGRA uint8 (hauteur, largeur, 4)
# Les coordonnées sont relatives à l'écran choisi.
GrabFn = Callable[[tuple[int, int, int, int]], np.ndarray]


def band_regions(width: int, height: int, depth: float) -> dict[str, tuple[int, int, int, int]]:
    """Rectangle (gauche, haut, largeur, hauteur) de la bande de chaque côté."""
    band_h = max(1, round(height * depth))
    band_w = max(1, round(width * depth))
    return {
        "top": (0, 0, width, band_h),
        "bottom": (0, height - band_h, width, band_h),
        "left": (0, 0, band_w, height),
        "right": (width - band_w, 0, band_w, height),
    }


def bgra_to_rgb(bgra: np.ndarray, step: int) -> np.ndarray:
    """Sous-échantillonne (1 pixel sur `step`) et convertit BGRA -> RGB explicitement."""
    return bgra[::step, ::step][..., [2, 1, 0]]


def zone_edges(length: int, count: int) -> tuple[np.ndarray, np.ndarray]:
    """Bornes [début, fin[ de `count` zones égales sur `length` pixels (>= 1 pixel chacune)."""
    i = np.arange(count)
    starts = np.minimum((i * length) // count, length - 1)
    ends = np.minimum(np.maximum(((i + 1) * length) // count, starts + 1), length)
    return starts, ends


def zone_means(rgb: np.ndarray, count: int, along_width: bool) -> np.ndarray:
    """Couleur moyenne (float32, forme (count, 3)) de `count` zones côte à côte.

    Les moyennes sont calculées en float32, jamais en uint8 (pas de débordement).
    Toutes les colonnes (ou lignes) ont la même hauteur (largeur) : la moyenne
    d'une zone est donc la moyenne des moyennes de ses colonnes (lignes).
    """
    profile = rgb.mean(axis=0 if along_width else 1, dtype=np.float32)  # (longueur, 3)
    sums = np.zeros((len(profile) + 1, 3), dtype=np.float32)
    np.cumsum(profile, axis=0, out=sums[1:])
    starts, ends = zone_edges(len(profile), count)
    return (sums[ends] - sums[starts]) / (ends - starts)[:, None].astype(np.float32)


def _srgb_table() -> np.ndarray:
    """Valeur sRGB 0-255 -> lumière réelle 0-1 (c'est elle que les LED émettent et que l'œil additionne)."""
    c = np.arange(256, dtype=np.float32) / 255.0
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4).astype(np.float32)


_TO_LINEAR = _srgb_table()


def linear_to_srgb(lin: np.ndarray) -> np.ndarray:
    """Lumière réelle 0-1 -> sRGB 0-255 (float32)."""
    lin = np.clip(lin, 0.0, 1.0)
    return (np.where(lin <= 0.0031308, lin * 12.92, 1.055 * lin ** (1 / 2.4) - 0.055) * 255.0).astype(np.float32)


@dataclass
class SampleOptions:
    """Comment une zone devient une couleur. Les valeurs par défaut = moyenne simple, comme avant."""
    linear: bool = False        # moyenne en lumière réelle (et non sur les valeurs sRGB)
    vivid: float = 0.0          # 0-1 : poids des couleurs franches face aux tons ternes
    edge_focus: float = 0.0     # 0-1 : poids de la frange au bord de l'écran face au fond de la bande
    black_bars: bool = False    # ignorer les bandes noires des films

    @property
    def plain(self) -> bool:
        return not self.linear and self.vivid <= 0 and self.edge_focus <= 0


def zone_colors(rgb: np.ndarray, count: int, along_width: bool, options: SampleOptions,
                edge_first: bool = True) -> np.ndarray:
    """Couleur (float32 0-255, forme (count, 3)) de `count` zones côte à côte, selon `options`.

    `edge_first` : le bord de l'écran est la première ligne (haut) ou colonne (gauche) de `rgb`,
    sinon la dernière (bas, droite).
    """
    if options.plain:
        return zone_means(rgb, count, along_width)
    depth_axis = 0 if along_width else 1
    x = _TO_LINEAR[rgb] if options.linear else rgb.astype(np.float32) / 255.0
    weight = np.ones(rgb.shape[:2], dtype=np.float32)
    if options.vivid > 0:
        chroma = (rgb.max(axis=2).astype(np.float32) - rgb.min(axis=2)) / 255.0
        weight += np.float32(options.vivid * 6.0) * chroma
    if options.edge_focus > 0:
        depth = rgb.shape[depth_axis]
        t = np.linspace(0.0, 1.0, depth, dtype=np.float32)            # 0 au bord de l'écran, 1 au fond de la bande
        if not edge_first:
            t = t[::-1]
        falloff = np.exp(-np.float32(options.edge_focus * 3.0) * t)
        weight *= falloff[:, None] if along_width else falloff[None, :]
    num = (x * weight[..., None]).sum(axis=depth_axis, dtype=np.float32)      # (longueur, 3)
    den = weight.sum(axis=depth_axis, dtype=np.float32)                       # (longueur,)
    cum_n = np.zeros((len(den) + 1, 3), dtype=np.float32)
    cum_d = np.zeros(len(den) + 1, dtype=np.float32)
    np.cumsum(num, axis=0, out=cum_n[1:])
    np.cumsum(den, out=cum_d[1:])
    starts, ends = zone_edges(len(den), count)
    mean = (cum_n[ends] - cum_n[starts]) / (cum_d[ends] - cum_d[starts])[:, None]
    return linear_to_srgb(mean) if options.linear else np.clip(mean * 255.0, 0, 255).astype(np.float32)


class BarDetector:
    """Repère les bandes noires (films 21:9 ou 4:3) sur une vignette de l'écran.

    Une bande n'est adoptée qu'après `CONFIRM` images identiques (une scène sombre ne doit pas la déclencher)
    et lâchée au bout de `RELEASE` images dès que du contenu y apparaît (changement de film, menu...).
    Les sous-titres dans la bande ne la font pas disparaître : on tolère quelques pixels allumés par ligne.
    """
    STEP = 8                # vignette : 1 pixel sur 8
    BLACK = 14              # sur 255 : sous ce niveau, un pixel est noir
    TOLERANCE = 0.03        # part de pixels allumés tolérée dans une ligne « noire »
    MAX_BAR = 0.35          # jamais plus de 35 % de l'écran par côté
    CONFIRM = 24
    RELEASE = 4

    def __init__(self) -> None:
        self.bars = (0, 0, 0, 0)                 # haut, bas, gauche, droite, en pixels de la vignette
        self._pending = [0, 0, 0, 0]
        self._agree = [0, 0, 0, 0]

    @classmethod
    def measure(cls, thumb: np.ndarray) -> tuple[int, int, int, int]:
        lit = thumb > cls.BLACK
        h, w = lit.shape
        rows = lit.mean(axis=1) <= cls.TOLERANCE
        cols = lit.mean(axis=0) <= cls.TOLERANCE
        if rows.all() or cols.all():
            return (0, 0, 0, 0)                  # écran noir : pas de bandes, rien à en déduire

        def run(flags: np.ndarray, limit: int) -> int:
            n = 0
            for f in flags[:limit]:
                if not f:
                    break
                n += 1
            return n
        vertical_limit, horizontal_limit = int(h * cls.MAX_BAR), int(w * cls.MAX_BAR)
        return (run(rows, vertical_limit), run(rows[::-1], vertical_limit),
                run(cols, horizontal_limit), run(cols[::-1], horizontal_limit))

    def update(self, frame_bgra: np.ndarray) -> tuple[int, int, int, int]:
        step = self.STEP
        thumb = frame_bgra[::step, ::step, :3].max(axis=2)
        seen = self.measure(thumb)
        bars = list(self.bars)
        for i in range(4):
            if abs(seen[i] - self._pending[i]) <= 1:
                self._agree[i] += 1
                self._pending[i] = min(self._pending[i], seen[i]) if self._agree[i] > 1 else seen[i]
            else:
                self._pending[i], self._agree[i] = seen[i], 1
            shrinking = self._pending[i] < bars[i]
            if self._agree[i] >= (self.RELEASE if shrinking else self.CONFIRM):
                bars[i] = self._pending[i]
        self.bars = tuple(bars)
        return self.bars

    def content(self, width: int, height: int) -> tuple[int, int, int, int]:
        """(gauche, haut, largeur, hauteur) de l'image sans les bandes, en pixels de l'écran."""
        top, bottom, left, right = (b * self.STEP for b in self.bars)
        x, y = min(left, width // 2), min(top, height // 2)
        return x, y, max(1, width - x - min(right, width // 2)), max(1, height - y - min(bottom, height // 2))


class ScreenSampler:
    """Lit les bandes de l'écran et renvoie une couleur RGB (float32) par LED, dans l'ordre de la bande.

    `grab` et `screen_size` permettent d'injecter un faux écran pour les tests.
    À utiliser dans le thread qui capture (mss garde des ressources par thread).
    """

    def __init__(self, settings: Settings, grab: GrabFn | None = None,
                 screen_size: tuple[int, int] | None = None) -> None:
        self.settings = settings
        self._grab = grab
        self._size = screen_size
        self._sct = None
        self.options = SampleOptions()
        self._bars = BarDetector()
        self.lit = 1.0                          # part des pixels non noirs de la dernière image (0-1)
        self.monitor_rect: tuple[int, int, int, int] | None = None   # écran capturé, en coordonnées du bureau
        if (grab is None) != (screen_size is None):
            raise ValueError("grab et screen_size vont ensemble")

    def __enter__(self) -> "ScreenSampler":
        if self._grab is None:
            import mss  # import ici : inutile pour les tests et pour --list

            self._sct = (getattr(mss, "MSS", None) or mss.mss)()  # mss.MSS dans les versions récentes
            try:
                mon = self._pick_monitor(self._sct.monitors)
            except ValueError:
                self._sct.close()
                raise
            self._size = (mon["width"], mon["height"])
            self.monitor_rect = (mon["left"], mon["top"], mon["width"], mon["height"])
            self._grab = self._mss_grab(mon)
        return self

    def _pick_monitor(self, monitors: list[dict]) -> dict:
        wanted = self.settings.monitor
        if wanted == "primary":
            return next((m for m in monitors[1:] if m.get("is_primary")), monitors[1])
        if not 0 <= wanted < len(monitors):
            raise ValueError(
                f"écran {wanted} introuvable : {len(monitors) - 1} écran(s) détecté(s) "
                f"(0 = tous, 1 à {len(monitors) - 1}, ou \"primary\")"
            )
        return monitors[wanted]

    def __exit__(self, *exc) -> None:
        if self._sct is not None:
            self._sct.close()
            self._sct = None

    def _mss_grab(self, mon: dict) -> GrabFn:
        sct = self._sct

        def grab(region: tuple[int, int, int, int]) -> np.ndarray:
            left, top, width, height = region
            shot = sct.grab({"left": mon["left"] + left, "top": mon["top"] + top,
                             "width": width, "height": height})
            return np.frombuffer(shot.raw, dtype=np.uint8).reshape(shot.height, shot.width, 4)  # BGRA, sans copie

        return grab

    @property
    def bars_percent(self) -> tuple[int, int]:
        """Bandes noires ignorées : (haut + bas, gauche + droite) en % de l'écran."""
        width, height = self._size or (1, 1)
        top, bottom, left, right = (b * BarDetector.STEP for b in self._bars.bars)
        return round(100 * (top + bottom) / height), round(100 * (left + right) / width)

    def sample(self) -> np.ndarray:
        s = self.settings
        width, height = self._size
        # Une seule capture de tout l'écran : chaque appel à mss coûte ~5 ms fixes,
        # quatre captures de bandes seraient plus lentes. Les bandes sont des vues.
        frame = self._grab((0, 0, width, height))
        self.lit = lit_share(frame)
        ox = oy = 0
        if self.options.black_bars:
            self._bars.update(frame)
            ox, oy, cw, ch = self._bars.content(width, height)
        else:
            cw, ch = width, height
            self._bars = BarDetector()
        regions = band_regions(cw, ch, s.band_depth)
        side_colors: dict[str, np.ndarray] = {}
        for side in layout.SIDES:
            count = s.leds_on(side)
            if not count:
                continue
            x, y, w, h = regions[side]
            rgb = bgra_to_rgb(frame[oy + y:oy + y + h, ox + x:ox + x + w], s.pixel_step)
            means = zone_colors(rgb, count, side in ("top", "bottom"), self.options,
                                edge_first=side in ("top", "left"))
            # sens naturel : bas et gauche se lisent de droite à gauche / de bas en haut
            side_colors[side] = means[::-1] if side in ("bottom", "left") else means
        return layout.assemble(side_colors, s)
