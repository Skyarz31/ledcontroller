"""Prépare les fichiers d'une version GitHub : LedController.exe, SHA256SUMS.txt et release-notes.json.

    python tools/build.py        # construit dist/LedController.exe (ou .new.exe si l'ancien tourne)
    python tools/release.py      # prépare dist/release/ et affiche les commandes de publication

Ne publie RIEN : les commandes `gh` sont affichées pour que tu les lances toi-même (ou que tu me demandes de le faire).
La version est celle de ambilight/paths.py (VERSION) ; les notes sont dans release-notes/<version>/en.md et fr.md.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ambilight import paths, updater  # noqa: E402


def find_build(version: updater.Version) -> Path:
    """Le programme construit qui annonce bien la version en cours (le plus récent si plusieurs)."""
    candidates = [ROOT / "dist" / f"{paths.APP_NAME}.exe", ROOT / "dist" / f"{paths.APP_NAME}.new.exe"]
    matching = [c for c in candidates if c.is_file() and updater.read_product_version(c) == version]
    if not matching:
        raise SystemExit(f"Aucun exécutable de la version {paths.VERSION} dans dist/. Lance d'abord : python tools/build.py")
    return max(matching, key=lambda c: c.stat().st_mtime)


def main() -> int:
    version = updater.parse_version(paths.VERSION)
    if version is None:
        raise SystemExit(f"VERSION invalide dans paths.py : {paths.VERSION!r}")
    notes = {code: (ROOT / "release-notes" / paths.VERSION / f"{code}.md") for code in ("en", "fr")}
    missing = [str(p.relative_to(ROOT)) for p in notes.values() if not p.is_file() or not p.read_text(encoding="utf-8").strip()]
    if missing:
        raise SystemExit("Notes manquantes ou vides : " + ", ".join(missing))

    built = find_build(version)
    out = ROOT / "dist" / "release"
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    exe = out / updater.ASSET_NAME
    shutil.copy2(built, exe)
    digest = hashlib.sha256(exe.read_bytes()).hexdigest()
    (out / "SHA256SUMS.txt").write_text(f"{digest}  {exe.name}\n", encoding="utf-8")
    (out / "release-notes.json").write_text(
        json.dumps({code: path.read_text(encoding="utf-8") for code, path in notes.items()}, ensure_ascii=False),
        encoding="utf-8")

    tag = f"v{paths.VERSION}"
    notes_file = notes["en"].relative_to(ROOT).as_posix()
    files = " ".join(f"dist/release/{name}" for name in (exe.name, "SHA256SUMS.txt", "release-notes.json"))
    print(f"Version {paths.VERSION} prête dans {out}  ({exe.stat().st_size / 1e6:.0f} Mo, sha256 {digest[:12]}…)\n")
    print("Publication (rien n'a été envoyé) : toujours en brouillon, puis publier quand tous les fichiers sont là.\n")
    print(f'  gh release create {tag} --repo {updater.REPO} --draft --target main --title "{paths.APP_TITLE} {paths.VERSION}" --notes-file {notes_file}')
    print(f"  gh release upload {tag} --repo {updater.REPO} {files} --clobber")
    print(f"  gh release edit {tag} --repo {updater.REPO} --draft=false --latest")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
