"""Textes à traduire : tous les littéraux passés à tr() ou later() dans ambilight/.

    python tools/i18n_keys.py            -> liste des textes (JSON) sur la sortie
    python tools/i18n_keys.py --missing  -> pour chaque langue, les textes absents de ambilight/locales/<langue>.json
"""
from __future__ import annotations

import ast
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ambilight import i18n  # noqa: E402


def keys(root: Path = ROOT / "ambilight") -> list[str]:
    found: dict[str, None] = {}
    for path in sorted(root.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ("tr", "later") \
                    and node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                found[node.args[0].value] = None
    return list(found)


def missing() -> dict[str, list[str]]:
    wanted = keys()
    out = {}
    for code in i18n.CODES:
        if code == i18n.SOURCE:
            continue
        table = i18n.load(code) or {}
        out[code] = [k for k in wanted if k not in table]
    return out


if __name__ == "__main__":
    data = missing() if "--missing" in sys.argv else keys()
    sys.stdout.reconfigure(encoding="utf-8")
    json.dump(data, sys.stdout, ensure_ascii=False, indent=1)
