"""État de l'application : mode actif, réglages de chaque mode, options système."""
from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from . import i18n, paths
from .modes import DEFAULT_MODE, MODE_BY_ID, MODES

log = logging.getLogger(__name__)

THEMES = ("vice", "system", "light", "dark")
SCHEMA = 4     # 2 : couleurs plus vives (saturation, gamma, balance) ; 3 : saturation 1,6 qui épargne les tons neutres ;
               # 4 : thèmes de Quai (les anciens « système/clair/sombre » étaient tous teintés Vice : ils passent à Vice City)


@dataclass
class AppState:
    mode: str = DEFAULT_MODE
    brightness: float = 1.0
    modes: dict = field(default_factory=dict)     # {id du mode: {clé: valeur}}

    auto_power: bool = True        # allumer les LED au lancement
    close_to_tray: bool = True     # fermer la fenêtre = réduire dans la zone de notification
    off_on_exit: bool = True       # éteindre les LED en quittant
    off_on_lock: bool = True       # éteindre quand le PC est verrouillé
    hotkeys: bool = True           # raccourcis globaux
    theme: str = "vice"
    language: str = "auto"            # « auto » = langue d'affichage de Windows, sinon un code de i18n.LANGUAGES
    expert: bool = False
    hardware_detected: bool = False   # la bande a déjà été réglée d'après le contrôleur (nombre de LED...)
    check_updates: bool = True        # chercher les nouvelles versions (au plus toutes les 4 h)
    last_update_check: float = 0.0    # secondes depuis 1970 (UTC)
    known_latest: str = ""            # dernière version stable connue à la dernière vérification
    announced_update: str = ""        # dernière version annoncée par une notification (une seule fois par version)
    last_run_version: str = ""        # dernière version lancée : sert à n'afficher les nouveautés qu'une fois
    last_calibration: float = 0.0     # secondes depuis 1970 de la dernière calibration terminée (0 = jamais)
    schema: int = SCHEMA

    def __post_init__(self) -> None:
        self.sanitize()

    def sanitize(self) -> None:
        """Remplace toute valeur invalide par une valeur par défaut ; complète les réglages des modes."""
        if self.mode not in MODE_BY_ID:
            self.mode = DEFAULT_MODE
        try:
            self.brightness = min(max(float(self.brightness), 0.0), 1.0)
        except (TypeError, ValueError):
            self.brightness = 1.0
        if self.theme not in THEMES:
            self.theme = "vice"
        if self.language != "auto" and self.language not in i18n.CODES:
            self.language = "auto"
        for name in ("auto_power", "close_to_tray", "off_on_exit", "off_on_lock", "hotkeys", "expert", "hardware_detected",
                     "check_updates"):
            setattr(self, name, bool(getattr(self, name)))
        try:
            self.last_update_check = max(0.0, float(self.last_update_check))
        except (TypeError, ValueError):
            self.last_update_check = 0.0
        try:
            self.last_calibration = max(0.0, float(self.last_calibration))
        except (TypeError, ValueError):
            self.last_calibration = 0.0
        for name in ("known_latest", "last_run_version", "announced_update"):
            value = getattr(self, name)
            setattr(self, name, value if isinstance(value, str) and len(value) <= 20 else "")
        saved = self.modes if isinstance(self.modes, dict) else {}
        # Les dictionnaires de réglages sont créés une fois : les modes en gardent la référence.
        self.modes = {m.id: m.sanitize(saved.get(m.id)) for m in MODES}

    def set_param(self, mode_id: str, key: str, value) -> None:
        self.modes[mode_id][key] = value

    # -- fichier -----------------------------------------------------------
    @classmethod
    def load(cls, path: Path | str | None = None) -> "AppState":
        path = Path(path) if path else paths.app_file()
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            known = {f.name for f in fields(cls)}
            if data.get("schema", 1) < SCHEMA:             # fichier d'une ancienne version : nouveaux défauts
                saved = data.get("modes") if isinstance(data.get("modes"), dict) else {}
                data["modes"] = {m.id: m.migrate(saved.get(m.id)) for m in MODES}
                if data.get("schema", 1) < 4:
                    data["theme"] = "vice"
            data["schema"] = SCHEMA
            return cls(**{k: v for k, v in data.items() if k in known})
        except FileNotFoundError:
            return cls()
        except (OSError, ValueError, TypeError) as exc:
            log.warning("app.json illisible (%s) : réglages par défaut", exc)
            return cls()

    def save(self, path: Path | str | None = None) -> Path:
        path = Path(path) if path else paths.app_file()
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(self), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        tmp.replace(path)      # écriture atomique : pas de fichier à moitié écrit
        return path
