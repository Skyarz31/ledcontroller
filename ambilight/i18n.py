"""Langues de l'interface : les mêmes que Quai.

Pas de clés : le texte français du code est sa propre clé. `tr("Ouvrir")` renvoie le français, ou sa traduction
lue dans `ambilight/locales/<langue>.json` quand l'interface est dans une autre langue. Une traduction manquante
retombe sur le français : un nouveau texte n'apparaît jamais vide.

Les textes avec des valeurs utilisent des gabarits `{}` / `{nom}` : `tr("{n} LED réglées", n=63)`.
"""
from __future__ import annotations

import ctypes
import json
import logging
import sys
from pathlib import Path

log = logging.getLogger("ambilight")

SOURCE = "fr"

# Code et nom dans la langue elle-même (comme dans Quai). Pour en ajouter une : un fichier locales/xx.json et une ligne ici.
LANGUAGES: tuple[tuple[str, str], ...] = (
    ("en", "English"), ("fr", "Français"), ("es", "Español"), ("pt-BR", "Português (Brasil)"), ("de", "Deutsch"),
    ("it", "Italiano"), ("ru", "Русский"), ("pl", "Polski"), ("tr", "Türkçe"), ("ko", "한국어"),
    ("zh-Hans", "简体中文"), ("zh-Hant", "繁體中文"),
)
CODES = tuple(code for code, _ in LANGUAGES)

_table: dict[str, str] | None = None
current = SOURCE


def locales_dir() -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    return base / "ambilight" / "locales"


def system_culture() -> str:
    """Langue d'affichage de Windows, ex. « fr-FR », « zh-TW » (vide si inconnue)."""
    if sys.platform != "win32":
        return ""
    try:
        kernel32 = ctypes.WinDLL("kernel32")
        lang_id = kernel32.GetUserDefaultUILanguage()
        buffer = ctypes.create_unicode_buffer(85)
        if kernel32.LCIDToLocaleName(lang_id, buffer, 85, 0):
            return buffer.value
    except (OSError, AttributeError):
        pass
    return ""


def from_culture(culture: str) -> str:
    """« fr-FR » -> « fr », « zh-TW » -> « zh-Hant », « pt-PT » -> « pt-BR » (comme Quai)."""
    culture = culture or ""
    low = culture.lower()
    if low.startswith("zh"):
        return "zh-Hant" if "hant" in low or low.endswith(("-tw", "-hk", "-mo")) else "zh-Hans"
    two = low.split("-")[0]
    return "pt-BR" if two == "pt" else two


def resolve(setting: str, culture: str) -> str:
    """Langue à utiliser pour un réglage (« auto » = celle de Windows ; inconnue -> anglais, comme Quai)."""
    wanted = from_culture(culture) if not setting or setting == "auto" else setting
    for code in CODES:
        if code.lower() == wanted.lower():
            return code
    return "en"


def load(code: str) -> dict[str, str] | None:
    if code == SOURCE:
        return None
    try:
        data = json.loads((locales_dir() / f"{code}.json").read_text(encoding="utf-8"))
        return {str(k): str(v) for k, v in data.items()} if isinstance(data, dict) else None
    except (OSError, ValueError) as exc:
        log.warning("traductions %s illisibles : %s", code, exc)
        return None


def init(setting: str, culture: str | None = None) -> str:
    """À appeler une fois au démarrage, avant de construire l'interface."""
    global _table, current
    current = resolve(setting, system_culture() if culture is None else culture)
    _table = load(current)
    return current


def tr(text: str, *args, **kwargs) -> str:
    out = _table.get(text, text) if _table else text
    if args or kwargs:
        try:
            return out.format(*args, **kwargs)
        except (IndexError, KeyError, ValueError):
            return text.format(*args, **kwargs)
    return out


COMMA_DECIMALS = {"fr", "es", "pt-BR", "de", "it", "ru", "pl", "tr"}


def decimal(text: str) -> str:
    """Séparateur décimal de la langue : « 1,6 » en français, « 1.6 » en anglais."""
    return text.replace(".", ",") if current in COMMA_DECIMALS else text


def later(text: str) -> str:
    """Marque un texte traduit plus tard (à l'affichage) : le contrôle des traductions le voit quand même."""
    return text
