"""Écoute de ce que joue le PC (boucle WASAPI) et analyse en bandes de fréquences."""
from __future__ import annotations

import threading
import time

import numpy as np

from .i18n import tr

try:
    import pyaudiowpatch as pyaudio  # PyAudio avec la boucle WASAPI de Windows
except ImportError:
    pyaudio = None

WINDOW = 2048           # échantillons analysés à chaque image
F_MIN, F_MAX = 40.0, 14000.0


def band_edges(rate: int, bands: int) -> np.ndarray:
    """Indices FFT des bornes de `bands` bandes espacées en logarithme."""
    freqs = np.geomspace(F_MIN, min(F_MAX, rate / 2 - 1), bands + 1)
    idx = np.round(freqs * WINDOW / rate).astype(int)
    for i in range(1, len(idx)):          # au moins un bin par bande
        idx[i] = max(idx[i], idx[i - 1] + 1)
    return idx


def spectrum_bands(samples: np.ndarray, rate: int, bands: int) -> np.ndarray:
    """Énergie (échelle dB, 0 à ~1) de `bands` bandes pour un bloc mono de WINDOW échantillons."""
    if len(samples) < WINDOW:
        samples = np.pad(samples, (WINDOW - len(samples), 0))
    block = samples[-WINDOW:].astype(np.float32) * np.hanning(WINDOW).astype(np.float32)
    mags = np.abs(np.fft.rfft(block)) / (WINDOW / 4)
    edges = band_edges(rate, bands)
    levels = np.array([mags[a:b].max() for a, b in zip(edges[:-1], edges[1:])], dtype=np.float32)
    db = 20 * np.log10(levels + 1e-6)
    return np.clip((db + 70.0) / 70.0, 0.0, 1.0)   # -70 dB -> 0, 0 dB -> 1


class LoopbackAnalyzer:
    """Lit la sortie audio par défaut et fournit des niveaux par bande, normalisés (gain automatique)."""

    def __init__(self, bands: int = 24) -> None:
        self.bands = bands
        self.error = ""
        self._pa = None
        self._stream = None
        self._lock = threading.Lock()
        self._buffer = np.zeros(WINDOW * 2, dtype=np.float32)
        self._last_data = 0.0
        self._rate = 48000
        self._peak = 0.2

    def start(self) -> bool:
        if pyaudio is None:
            self.error = tr("Son indisponible : module pyaudiowpatch absent")
            return False
        try:
            self._pa = pyaudio.PyAudio()
            device = self._pa.get_default_wasapi_loopback()
            channels = max(1, int(device["maxInputChannels"]))
            self._rate = int(device["defaultSampleRate"])
            self._stream = self._pa.open(
                format=pyaudio.paFloat32, channels=channels, rate=self._rate, input=True,
                input_device_index=device["index"], frames_per_buffer=1024,
                stream_callback=self._callback,
            )
            self._channels = channels
            return True
        except Exception as exc:  # pas de sortie audio, pilote absent...
            self.error = tr("Son indisponible ({})", exc)
            self.stop()
            return False

    def _callback(self, data, frames, time_info, status):
        mono = np.frombuffer(data, dtype=np.float32).reshape(-1, self._channels).mean(axis=1)
        with self._lock:
            self._buffer = np.concatenate([self._buffer, mono])[-WINDOW * 2:]
            self._last_data = time.monotonic()
        return (None, pyaudio.paContinue)

    def stop(self) -> None:
        try:
            if self._stream is not None:
                self._stream.stop_stream()
                self._stream.close()
        except Exception:
            pass
        try:
            if self._pa is not None:
                self._pa.terminate()
        except Exception:
            pass
        self._stream = self._pa = None

    def levels(self) -> np.ndarray:
        """Niveaux 0-1 par bande, avec gain automatique.

        Silence : zéros (WASAPI n'envoie rien quand rien ne joue).
        """
        with self._lock:
            block = self._buffer.copy()
            fresh = time.monotonic() - self._last_data < 0.25
        if self._stream is None or not fresh:
            self._peak = max(self._peak * 0.98, 0.3)
            return np.zeros(self.bands, dtype=np.float32)
        raw = spectrum_bands(block, self._rate, self.bands)
        # Gain automatique : la crête retombe lentement, le plancher évite d'amplifier le bruit.
        self._peak = max(self._peak * 0.997, float(raw.max()), 0.3)
        return np.clip(raw / self._peak, 0.0, 1.0)
