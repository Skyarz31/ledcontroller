"""Les modes d'éclairage disponibles."""
from __future__ import annotations

from .ambilight_mode import AmbilightMode
from .base import Mode, ModeContext, Param
from .effects import BreathingMode, CometMode, FireMode, GradientMode, RainbowMode, SolidMode
from .music import MusicMode

MODES: tuple[type[Mode], ...] = (
    AmbilightMode, MusicMode, SolidMode, RainbowMode, BreathingMode, GradientMode, CometMode, FireMode,
)
MODE_BY_ID = {m.id: m for m in MODES}
DEFAULT_MODE = AmbilightMode.id

__all__ = ["MODES", "MODE_BY_ID", "DEFAULT_MODE", "Mode", "ModeContext", "Param"]
