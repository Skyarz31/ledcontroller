"""Construit dist/LedController.exe (un seul fichier, sans console).

    python tools/build.py

Prérequis : pip install -r requirements-dev.txt
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from ambilight import paths  # noqa: E402


def write_version_file(path: Path) -> None:
    major, minor, patch = (int(x) for x in paths.VERSION.split("."))
    path.write_text(f'''VSVersionInfo(
  ffi=FixedFileInfo(filevers=({major}, {minor}, {patch}, 0), prodvers=({major}, {minor}, {patch}, 0),
                    mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('040C04B0', [
      StringStruct('CompanyName', ''),
      StringStruct('FileDescription', '{paths.APP_TITLE}'),
      StringStruct('FileVersion', '{paths.VERSION}'),
      StringStruct('InternalName', '{paths.APP_NAME}'),
      StringStruct('OriginalFilename', '{paths.APP_NAME}.exe'),
      StringStruct('ProductName', '{paths.APP_TITLE}'),
      StringStruct('ProductVersion', '{paths.VERSION}')])]),
    VarFileInfo([VarStruct('Translation', [0x040C, 1200])])
  ]
)
''', encoding="utf-8")


def main() -> int:
    work = ROOT / "build"
    work.mkdir(exist_ok=True)

    from PySide6.QtWidgets import QApplication
    from ambilight.ui.appicon import save_ico

    app = QApplication.instance() or QApplication([])
    icon = save_ico(work / "app.ico")
    version = work / "version.txt"
    write_version_file(version)
    del app

    out = work / "out"
    command = [
        sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
        "--distpath", str(out), "--workpath", str(work / "pyinstaller"),
        str(ROOT / "tools" / "LedController.spec"),
    ]
    print(" ".join(command))
    result = subprocess.run(command, cwd=ROOT)
    if result.returncode:
        return result.returncode

    built = out / f"{paths.APP_NAME}.exe"
    target = ROOT / "dist" / built.name
    target.parent.mkdir(exist_ok=True)
    try:
        shutil.copy2(built, target)
    except PermissionError:      # l'exécutable tourne encore : on ne l'écrase pas
        target = target.with_name(f"{paths.APP_NAME}.new.exe")
        shutil.copy2(built, target)
        print("LedController.exe est en cours d'exécution : nouvelle version écrite à côté.")
    print(f"\n{target}  ({target.stat().st_size / 1e6:.0f} Mo)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
