"""Page « Vérifications » : l'état de ce dont le programme a besoin, sans interface (donc testable)."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from . import paths, system
from .config import Settings
from .controller import Status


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
        checks.append(Check("device", "Contrôleur LED", f"Connecté — {status.device}", "ok"))
    elif "démo" in status.device:
        checks.append(Check("device", "Contrôleur LED", "Mode démo : aucun matériel n'est utilisé", "info"))
    else:
        detail = status.message or "Introuvable. Branche le contrôleur en USB."
        checks.append(Check("device", "Contrôleur LED", detail, "danger"))

    if status.connected and info is not None:
        if info.lamps == settings.total_leds:
            checks.append(Check("leds", "Nombre de LED", f"{info.lamps} LED, comme le contrôleur", "ok"))
        else:
            checks.append(Check(
                "leds", "Nombre de LED",
                f"Le contrôleur a {info.lamps} LED, la bande est réglée sur {settings.total_leds} : les autres restent "
                "éteintes ou mal placées", "warn", "detect", "Corriger"))
    elif status.connected:
        checks.append(Check("leds", "Nombre de LED", f"{settings.total_leds} LED (le contrôleur ne l'indique pas)", "info"))

    dx = dx_fn()
    if dx:
        names = ", ".join(sorted({name for _, name in dx}))
        checks.append(Check("dx", "DX Light", f"{names} est ouvert : il occupe le contrôleur", "danger",
                            "close_dx", "Fermer DX Light"))
    else:
        checks.append(Check("dx", "DX Light", "Fermé", "ok"))

    startup = startup_fn()
    if startup == "ok":
        checks.append(Check("startup", "Lancement avec Windows", "Activé", "ok"))
    elif startup == "stale":
        checks.append(Check("startup", "Lancement avec Windows",
                            "Activé, mais le programme a été déplacé : l'ancien chemin ne marchera plus", "warn",
                            "fix_startup", "Corriger"))
    else:
        checks.append(Check("startup", "Lancement avec Windows", "Désactivé", "info",
                            "enable_startup", "Activer"))

    if monitors:
        wanted = settings.monitor
        real = [m for m in monitors[1:]] or monitors
        if wanted == "primary" or (isinstance(wanted, int) and 0 <= wanted < len(monitors)):
            main = next((m for m in real if m.get("is_primary")), real[0]) if wanted == "primary" else monitors[wanted]
            checks.append(Check("screen", "Écran capturé", f"{main['width']}×{main['height']}", "ok"))
        else:
            checks.append(Check("screen", "Écran capturé",
                                f"L'écran {wanted} n'existe plus ({len(monitors) - 1} détecté(s))", "danger"))
    else:
        checks.append(Check("screen", "Écran capturé", "Aucun écran détecté", "danger"))

    if not hotkeys_wanted:
        checks.append(Check("hotkeys", "Raccourcis globaux", "Désactivés dans les réglages", "info"))
    elif hotkeys_registered:
        checks.append(Check("hotkeys", "Raccourcis globaux", "Actifs (Ctrl + Alt + L, M, ↑, ↓)", "ok"))
    else:
        checks.append(Check("hotkeys", "Raccourcis globaux", "Au moins un raccourci est déjà pris par une autre application",
                            "warn"))

    checks.append(Check("data", "Dossier de données", str(paths.data_dir()), "info", "open_data", "Ouvrir"))
    return checks
