"""Page « Vérifications » : l'état de ce dont le programme a besoin, sans interface (donc testable)."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from . import paths, system
from .config import Settings
from .controller import Status
from .i18n import tr


@dataclass
class Check:
    key: str
    title: str
    detail: str
    level: str                      # "ok", "warn", "danger", "info"
    action: str | None = None       # identifiant de l'action proposée
    action_label: str = ""


def run_checks(
    settings: Settings,
    status: Status,
    hotkeys_wanted: bool,
    hotkeys_registered: bool,
    monitors: list[dict],
    dx_fn: Callable[[], list] = system.find_dx_light,
    startup_fn: Callable[[], str] = system.launch_at_login_status,
    info=None,
) -> list[Check]:
    checks: list[Check] = []

    if status.connected:
        checks.append(Check("device", tr("Contrôleur LED"), tr("Connecté — {}", status.device), "ok"))
    elif "démo" in status.device:
        checks.append(Check("device", tr("Contrôleur LED"), tr("Mode démo : aucun matériel n'est utilisé"), "info"))
    else:
        detail = status.message or tr("Introuvable. Branche le contrôleur en USB.")
        checks.append(Check("device", tr("Contrôleur LED"), detail, "danger"))

    if status.connected and info is not None:
        if info.lamps == settings.total_leds:
            checks.append(Check("leds", tr("Nombre de LED"), tr("{} LED, comme le contrôleur", info.lamps), "ok"))
        else:
            checks.append(Check(
                "leds", tr("Nombre de LED"),
                tr("Le contrôleur a {} LED, la bande est réglée sur {} : les autres restent éteintes ou mal placées", info.lamps, settings.total_leds), "warn", "detect", tr("Corriger")))
    elif status.connected:
        checks.append(Check("leds", tr("Nombre de LED"), tr("{} LED (le contrôleur ne l'indique pas)", settings.total_leds), "info"))

    dx = dx_fn()
    if dx:
        names = ", ".join(sorted({name for _, name in dx}))
        checks.append(Check("dx", tr("DX Light"), tr("{} est ouvert : il occupe le contrôleur", names), "danger",
                            "close_dx", tr("Fermer DX Light")))
    else:
        checks.append(Check("dx", tr("DX Light"), tr("Fermé"), "ok"))

    startup = startup_fn()
    if startup == "ok":
        checks.append(Check("startup", tr("Lancement avec Windows"), tr("Activé"), "ok"))
    elif startup == "stale":
        checks.append(Check("startup", tr("Lancement avec Windows"),
                            tr("Activé, mais le programme a été déplacé : l'ancien chemin ne marchera plus"), "warn",
                            "fix_startup", tr("Corriger")))
    else:
        checks.append(Check("startup", tr("Lancement avec Windows"), tr("Désactivé"), "info",
                            "enable_startup", tr("Activer")))

    if monitors:
        wanted = settings.monitor
        real = [m for m in monitors[1:]] or monitors
        if wanted == "primary" or (isinstance(wanted, int) and 0 <= wanted < len(monitors)):
            main = next((m for m in real if m.get("is_primary")), real[0]) if wanted == "primary" else monitors[wanted]
            checks.append(Check("screen", tr("Écran capturé"), f"{main['width']}×{main['height']}", "ok"))
        else:
            checks.append(Check("screen", tr("Écran capturé"),
                                tr("L'écran {} n'existe plus ({} détecté(s))", wanted, len(monitors) - 1), "danger"))
    else:
        checks.append(Check("screen", tr("Écran capturé"), tr("Aucun écran détecté"), "danger"))

    if not hotkeys_wanted:
        checks.append(Check("hotkeys", tr("Raccourcis globaux"), tr("Désactivés dans les réglages"), "info"))
    elif hotkeys_registered:
        checks.append(Check("hotkeys", tr("Raccourcis globaux"), tr("Actifs (Ctrl + Alt + L, M, ↑, ↓)"), "ok"))
    else:
        checks.append(Check("hotkeys", tr("Raccourcis globaux"), tr("Au moins un raccourci est déjà pris par une autre application"),
                            "warn"))

    checks.append(Check("data", tr("Dossier de données"), str(paths.data_dir()), "info", "open_data", tr("Ouvrir")))
    return checks
