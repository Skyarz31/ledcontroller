"""Envoi des couleurs au contrôleur : sections, paquets, pauses."""
from __future__ import annotations

import time
from typing import Callable

import numpy as np

from . import protocol
from .transport import Transport


SYNC_REFRESH = 0.25       # en trame groupée, l'image est renvoyée au moins toutes les 250 ms


class LedDriver:
    """Transforme un tableau (N, 3) de couleurs en trames pour le contrôleur.

    Deux façons d'envoyer :
      - trame groupée (`sync_frames`, ce que fait DX Light) : toute l'image dans UNE trame « SC », les LED
        voisines de même couleur partageant une section. Rien n'est laissé à l'état précédent, donc un
        paquet perdu ne laisse jamais une LED fausse plus d'une image ;
      - sections (`setSectionLED`) : une section par LED, 11 par paquet, `packet_delay` entre deux paquets,
        en n'envoyant que ce qui a changé si `only_changes`.
    `lamps` : nombre de LED du contrôleur. Si l'image en a moins, le reste est éteint au lieu de rester figé.
    Les couleurs sont déjà dans l'ordre des canaux attendu par les LED (voir colors.reorder_channels).
    """

    def __init__(
        self,
        transport: Transport,
        packet_delay: float = 0.004,
        only_changes: bool = True,
        keepalive: float = 1.0,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        sync_frames: bool = False,
        lamps: int = 0,
        tolerance: int = 0,
    ) -> None:
        self.transport = transport
        self.packet_delay = packet_delay
        self.only_changes = only_changes
        self.keepalive = keepalive
        self._clock = clock
        self._sleep = sleep
        self.sync_frames = sync_frames
        self.lamps = lamps
        self.tolerance = tolerance
        self._ids = protocol.IdCounter()
        self._last: np.ndarray | None = None
        self._last_full = 0.0

    @property
    def ids(self) -> protocol.IdCounter:
        return self._ids

    def invalidate(self) -> None:
        """Le prochain envoi sera complet."""
        self._last = None

    def send(self, colors: np.ndarray, force: bool = False) -> int:
        """Envoie les LED à mettre à jour ; renvoie le nombre de sections envoyées."""
        colors = np.ascontiguousarray(colors, dtype=np.uint8)
        if len(colors) < self.lamps:
            padded = np.zeros((self.lamps, 3), dtype=np.uint8)
            padded[:len(colors)] = colors
            colors = padded
        now = self._clock()
        if self.sync_frames:
            return self._send_sync(colors, force, now)
        incremental = (
            self.only_changes and not force
            and self._last is not None and self._last.shape == colors.shape
            and now - self._last_full < self.keepalive
        )
        if incremental:
            indices = np.flatnonzero((colors != self._last).any(axis=1))
        else:
            indices = np.arange(len(colors))
            self._last_full = now
        if indices.size == 0:
            return 0

        sections = [protocol.led_section(int(i) + 1, colors[i]) for i in indices]
        try:
            self._write_sections(sections)
        except Exception:
            self._last = None  # état inconnu : le prochain envoi sera complet
            raise
        self._last = colors.copy()
        return len(sections)

    def _send_sync(self, colors: np.ndarray, force: bool, now: float) -> int:
        same = self._last is not None and self._last.shape == colors.shape and np.array_equal(colors, self._last)
        if same and not force and now - self._last_full < SYNC_REFRESH:
            return 0
        sections = protocol.merge_runs(colors, self.tolerance)
        try:
            self.transport.write(protocol.build_sync_screen(self._ids.next(), sections))
        except Exception:
            self._last = None
            raise
        self._last, self._last_full = colors.copy(), now
        return len(sections)

    def fill(self, rgb: tuple[int, int, int], count: int) -> None:
        """Toutes les LED de la même couleur (ordre des canaux du matériel)."""
        self.send(np.tile(np.array(rgb, dtype=np.uint8), (count, 1)), force=True)

    def off(self) -> None:
        self.transport.write(protocol.off_frame(self._ids.next()))
        self._last = None

    def _write_sections(self, sections: list) -> None:
        packets = protocol.chunk_sections(sections)
        for n, packet in enumerate(packets):
            if n and self.packet_delay > 0:
                self._sleep(self.packet_delay)
            self.transport.write(protocol.build_set_section_led(self._ids.next(), packet))
