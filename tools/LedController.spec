# -*- mode: python ; coding: utf-8 -*-
# Spécification PyInstaller (lancée par tools/build.py).
import sys
from pathlib import Path

ROOT = Path(SPECPATH).parent
sys.path.insert(0, str(ROOT))
from ambilight import paths  # noqa: E402
BUILD = ROOT / "build"

# Fichiers inutiles pour cette application : moins à extraire = démarrage plus rapide.
DROP = (
    "opengl32sw.dll",         # rendu OpenGL logiciel de Qt (7,7 Mo) : l'interface n'utilise pas OpenGL
    "qdirect2d.dll",          # plugin graphique alternatif ; on utilise qwindows
    "qgenericbearer", "qtuiotouchplugin", "qnetworklistmanager",
)

a = Analysis(
    [str(ROOT / "launcher.py")],
    pathex=[str(ROOT)],
    # les nouveautés de CETTE version, affichées une fois après une mise à jour (sans réseau)
    datas=[(str(ROOT / "release-notes" / paths.VERSION), f"release-notes/{paths.VERSION}"),
           (str(ROOT / "ambilight" / "locales"), "ambilight/locales")],
    excludes=["tkinter", "unittest", "pytest", "PIL",              # PIL ne sert qu'à tools/build.py
              "PySide6.QtWebEngineCore", "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtPdf",
              "PySide6.QtSvg", "PySide6.QtOpenGL", "PySide6.QtDBus"],
    noarchive=False,
)
a.binaries = [b for b in a.binaries if not any(word in b[0].lower() for word in DROP)]
a.datas = [d for d in a.datas if "translations" not in d[0].lower()]

pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, a.binaries, a.datas, [],
    name="LedController",
    icon=str(BUILD / "app.ico"),
    version=str(BUILD / "version.txt"),
    console=False,
    upx=False,
    runtime_tmpdir=None,
)
