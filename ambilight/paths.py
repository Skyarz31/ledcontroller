"""Emplacements des fichiers de l'application."""
from __future__ import annotations

import os
import sys
from pathlib import Path

APP_NAME = "LedController"
APP_TITLE = "LED Controller"
VERSION = "1.1.1"


def data_dir() -> Path:
    """Dossier des réglages et du journal : %LocalAppData%\\LedController.

    La variable LEDCONTROLLER_HOME le remplace (tests, essais).
    """
    override = os.environ.get("LEDCONTROLLER_HOME")
    if override:
        base = Path(override)
    else:
        local = os.environ.get("LOCALAPPDATA")
        base = (Path(local) if local else Path.home()) / APP_NAME
    base.mkdir(parents=True, exist_ok=True)
    return base


def config_file() -> Path:
    """Matériel et réglages de capture (Settings)."""
    return data_dir() / "config.json"


def app_file() -> Path:
    """État de l'application : mode, réglages de chaque mode, options système."""
    return data_dir() / "app.json"


def log_file() -> Path:
    return data_dir() / "log.txt"


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def launch_command() -> str:
    """Commande enregistrée pour le démarrage avec Windows."""
    if is_frozen():
        return f'"{sys.executable}" --background'
    exe = Path(sys.executable)
    pythonw = exe.with_name("pythonw.exe")
    return f'"{pythonw if pythonw.exists() else exe}" -m ambilight --gui --background'
