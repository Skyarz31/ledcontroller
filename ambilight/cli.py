"""Ligne de commande : python -m ambilight [--list | --test | --gui]"""
from __future__ import annotations

import argparse
import signal
import sys
import threading
import time
from pathlib import Path

import numpy as np

from .appstate import AppState
from .colors import reorder_channels
from .config import Settings
from .controller import Controller
from .driver import LedDriver
from .modes import MODE_BY_ID
from .transport import Transport, TransportError, list_devices, open_transport

TEST_COLORS = (("rouge", (255, 0, 0)), ("vert", (0, 255, 0)),
               ("bleu", (0, 0, 255)), ("blanc", (255, 255, 255)))
TEST_HOLD = 1.5  # secondes par couleur


def make_driver(settings: Settings, transport: Transport) -> LedDriver:
    return LedDriver(transport, settings.packet_delay, settings.send_only_changes, settings.keepalive)


def print_screens() -> None:
    import mss

    with (getattr(mss, "MSS", None) or mss.mss)() as sct:
        print("Écrans (valeur de « monitor ») :")
        for n, m in enumerate(sct.monitors):
            label = "tous les écrans" if n == 0 else "principal" if m.get("is_primary") else ""
            print(f"  {n}: {m['width']}x{m['height']} en ({m['left']}, {m['top']})  {label}")
        print()


def cmd_list() -> int:
    print_screens()
    devices = list_devices()
    if not devices:
        print("Aucun périphérique USB série ou HID détecté.")
        return 1
    for d in devices:
        ids = f"{d.vid:04X}:{d.pid:04X}" if d.vid is not None else "----:----"
        mark = "  <-- contrôleur" if d.is_controller else ""
        print(f"[{d.kind:6}] {ids}  {d.ident}  {d.description}{mark}")
    if not any(d.is_controller for d in devices):
        print("\nContrôleur non détecté (série 1A86:FE0C ou HID 1A86:FE07). Est-il branché ?")
        return 1
    return 0


def cmd_test(settings: Settings, transport: Transport) -> None:
    driver = make_driver(settings, transport)
    n = settings.total_leds
    print(f"Test sur {n} LED, ordre des couleurs {settings.color_order} "
          f"(couleurs brutes, sans correction).")
    try:
        for name, rgb in TEST_COLORS:
            print(f"  {name}")
            raw = np.tile(np.array(rgb, dtype=np.uint8), (n, 1))
            driver.send(reorder_channels(raw, settings.color_order), force=True)
            time.sleep(TEST_HOLD)
    finally:
        driver.off()


def cmd_run(settings: Settings, transport: Transport, mode: str | None) -> None:
    """Un mode sans interface (Ctrl+C pour arrêter). Le contrôleur ouvre lui-même la liaison USB."""
    state = AppState.load()
    controller = Controller(settings, state.modes, mode or state.mode, state.brightness,
                            off_on_lock=state.off_on_lock, open_fn=lambda _settings: transport)
    controller.set_power(True)
    controller.start()
    print(f"Mode {MODE_BY_ID[controller.mode_id].title}, {settings.total_leds} LED, "
          f"{settings.fps:g} FPS. Ctrl+C pour arrêter.")
    try:
        while True:
            time.sleep(0.5)
    except KeyboardInterrupt:
        print("\nArrêt.")
    finally:
        controller.shutdown(turn_off=True)


def _raise_keyboard_interrupt(*_) -> None:
    raise KeyboardInterrupt


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="ambilight", description="Ambilight USB pour contrôleur Robobloq / DX Light.")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--list", action="store_true", help="liste les périphériques USB détectés")
    mode.add_argument("--test", action="store_true", help="affiche rouge, vert, bleu puis blanc")
    mode.add_argument("--gui", action="store_true", help="ouvre l'application (modes, matériel, démarrage)")
    p.add_argument("--mode", choices=sorted(MODE_BY_ID), help="mode à lancer en ligne de commande (défaut : le dernier utilisé)")
    p.add_argument("--background", action="store_true", help="avec --gui : démarre réduit dans la zone de notification")
    p.add_argument("--config", metavar="FICHIER", help="fichier JSON de configuration (défaut : config.json)")
    p.add_argument("--install-version", metavar="X.Y.Z", help="installe cette version (plus ancienne ou plus récente) "
                   "depuis GitHub, sans fenêtre, puis redémarre (sauf avec --no-restart)")
    p.add_argument("--no-restart", action="store_true", help="avec --install-version : ne relance pas le programme")
    p.add_argument("--out", metavar="FICHIER", help="avec --install-version : écrit le résultat dans ce fichier")
    p.add_argument("--wait-pid", type=int, metavar="PID", help=argparse.SUPPRESS)    # redémarrage après une mise à jour
    p.add_argument("--updated", action="store_true", help=argparse.SUPPRESS)
    return p


def cmd_install_version(text: str, restart: bool, out: str | None, updater_factory=None) -> int:
    """Installation d'une version sans interface (scripts, tests). Mêmes vérifications que la fenêtre Versions."""
    from . import updater

    def finish(code: int, message: str) -> int:
        print(message, file=sys.stderr if code else sys.stdout)
        if out:
            try:
                Path(out).write_text(("erreur : " if code else "ok : ") + message + "\n", encoding="utf-8")
            except OSError:
                pass
        return code

    wanted = updater.parse_version(text)
    exe = updater.running_exe()
    if wanted is None:
        return finish(2, f"version invalide : {text!r} (attendu : X.Y.Z)")
    if exe is None:
        return finish(1, "disponible seulement depuis LedController.exe (il n'y a rien à remplacer quand on lance les sources)")
    if not updater.can_write_next_to(exe):
        return finish(1, f"impossible d'écrire dans {exe.parent} : déplace le programme dans un dossier qui t'appartient")
    try:
        up = (updater_factory or updater.Updater)()
        release = next((r for r in up.list_releases() if r.version == wanted), None)
        if release is None:
            return finish(1, f"la version {text} n'est pas publiée")
        path = up.download(release, exe)
        updater.install(path, exe)
    except (updater.UpdateError, OSError) as exc:
        return finish(1, str(exc))
    if restart:
        updater.relaunch(exe)
    return finish(0, f"version {release.text} installée" + (" (redémarrage en cours)" if restart else ""))


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    if args.install_version:
        return cmd_install_version(args.install_version, not args.no_restart, args.out)

    if args.list:
        return cmd_list()

    if args.gui:
        from .ui.app import run_app  # Qt n'est chargé que si nécessaire

        return run_app(background=args.background, config=args.config, wait_pid=args.wait_pid, updated=args.updated)

    try:
        settings = Settings.load(args.config)
    except (ValueError, OSError) as exc:
        print(f"Configuration invalide : {exc}", file=sys.stderr)
        return 2

    if hasattr(signal, "SIGBREAK"):  # fermeture de la console sous Windows
        signal.signal(signal.SIGBREAK, _raise_keyboard_interrupt)

    try:
        transport = open_transport(settings)
    except TransportError as exc:
        print(f"Erreur : {exc}", file=sys.stderr)
        return 1

    try:
        if args.test:
            cmd_test(settings, transport)
        else:
            cmd_run(settings, transport, args.mode)
    except KeyboardInterrupt:
        pass  # les LED sont déjà éteintes par le finally des commandes
    finally:
        transport.close()
    return 0
