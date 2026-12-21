"""Vidéos protégées (Netflix, Disney+...) : les reconnaître quand la capture ne voit plus que du noir.

Les services de streaming protègent leurs vidéos contre la copie (DRM). Quand une telle vidéo est affichée,
Windows remplit de noir la zone de la vidéo dans toute capture d'écran, celle de l'Ambilight comprise :
les LED s'éteignent alors que l'écran montre le film. Il n'y a rien à contourner ici (et rien ne doit l'être) :
on se contente de reconnaître la situation pour l'expliquer et éclairer autrement.

Signe retenu : l'image capturée est noire depuis un moment ET la fenêtre au premier plan, sur l'écran capturé,
est celle d'un service connu (titre de l'onglet du navigateur ou de l'application).
"""
from __future__ import annotations

import re
from typing import Callable

# (motif dans le titre de la fenêtre, nom affiché)
SERVICES = (
    (re.compile(r"netflix", re.I), "Netflix"),
    (re.compile(r"disney\s*\+|disneyplus|disney plus", re.I), "Disney+"),
    (re.compile(r"prime\s*video|amazon\s*prime", re.I), "Prime Video"),
    (re.compile(r"canal\s*\+|mycanal", re.I), "Canal+"),
    (re.compile(r"apple\s*tv", re.I), "Apple TV"),
    (re.compile(r"paramount\s*\+", re.I), "Paramount+"),
    (re.compile(r"\bhbo\b|^max\b", re.I), "Max"),
)

LIT_LEVEL = 20          # sur 255 : au-dessus, un pixel n'est pas noir
BLACK_SHARE = 0.02      # image « noire » : moins de 2 % de pixels allumés (les sous-titres restent visibles)
DELAY = 1.5             # secondes de noir avant de conclure (un fondu au noir d'un film ne suffit pas)
RECHECK = 0.5           # la fenêtre au premier plan est relue au plus toutes les 0,5 s

# () -> (titre, (gauche, haut, droite, bas)) de la fenêtre au premier plan, ou None
ForegroundFn = Callable[[], "tuple[str, tuple[int, int, int, int]] | None"]


def service_in(title: str) -> str | None:
    """Nom du service de streaming reconnu dans un titre de fenêtre, sinon None."""
    for pattern, name in SERVICES:
        if pattern.search(title or ""):
            return name
    return None


def lit_share(frame_bgra, step: int = 16) -> float:
    """Part des pixels non noirs d'une image BGRA (vignette 1 pixel sur `step`)."""
    thumb = frame_bgra[::step, ::step, :3].max(axis=2)
    return float((thumb > LIT_LEVEL).mean()) if thumb.size else 0.0


class ProtectedDetector:
    """Suit l'image capturée et dit quel service bloque la capture (ou None).

    `monitor` : (gauche, haut, largeur, hauteur) de l'écran capturé en coordonnées du bureau, ou None pour ne pas
    vérifier que la fenêtre est dessus.
    """

    def __init__(self, foreground: ForegroundFn | None, monitor: tuple[int, int, int, int] | None = None) -> None:
        self.foreground = foreground
        self.monitor = monitor
        self.service: str | None = None
        self._black_since: float | None = None
        self._checked_at = float("-inf")

    def reset(self) -> None:
        self.service, self._black_since, self._checked_at = None, None, float("-inf")

    def _on_monitor(self, rect: tuple[int, int, int, int]) -> bool:
        if self.monitor is None:
            return True
        left, top, right, bottom = rect
        cx, cy = (left + right) / 2, (top + bottom) / 2
        mx, my, mw, mh = self.monitor
        return mx <= cx < mx + mw and my <= cy < my + mh

    def update(self, black: bool, now: float) -> str | None:
        if not black:
            self.reset()
            return None
        if self._black_since is None:
            self._black_since = now
        if now - self._black_since < DELAY or self.foreground is None:
            return self.service
        if now - self._checked_at >= RECHECK:
            self._checked_at = now
            try:
                window = self.foreground()
            except Exception:     # une API Windows qui échoue ne doit jamais arrêter l'Ambilight
                window = None
            name = service_in(window[0]) if window else None
            self.service = name if name and self._on_monitor(window[1]) else None
        return self.service
