"""Fonctions Windows : démarrage automatique, verrouillage, DX Light, raccourcis globaux."""
from __future__ import annotations

import ctypes
import os
import re
import subprocess
import sys
from ctypes import wintypes

from . import paths

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE = paths.APP_NAME
NO_WINDOW = 0x08000000

IS_WINDOWS = sys.platform == "win32"

if IS_WINDOWS:
    import winreg

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _user32.OpenInputDesktop.restype = wintypes.HANDLE
    _user32.OpenInputDesktop.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _user32.SwitchDesktop.argtypes = [wintypes.HANDLE]
    _user32.CloseDesktop.argtypes = [wintypes.HANDLE]
    _user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
    _user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
    _user32.GetForegroundWindow.restype = wintypes.HWND
    _user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    _user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    _user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]


# ---------------------------------------------------------------------------
# Lancement avec Windows
# ---------------------------------------------------------------------------
def launch_at_login_command(key_path: str = RUN_KEY) -> str | None:
    """Commande enregistrée au démarrage de Windows, ou None."""
    if not IS_WINDOWS:
        return None
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as key:
            return str(winreg.QueryValueEx(key, RUN_VALUE)[0])
    except OSError:
        return None


def set_launch_at_login(enabled: bool, command: str | None = None, key_path: str = RUN_KEY) -> None:
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_SET_VALUE) as key:
        if enabled:
            winreg.SetValueEx(key, RUN_VALUE, 0, winreg.REG_SZ, command or paths.launch_command())
        else:
            try:
                winreg.DeleteValue(key, RUN_VALUE)
            except FileNotFoundError:
                pass


def launch_at_login_status(key_path: str = RUN_KEY, expected: str | None = None) -> str:
    """"off" (désactivé), "ok", ou "stale" (l'entrée pointe ailleurs : programme déplacé)."""
    registered = launch_at_login_command(key_path)
    if registered is None:
        return "off"
    return "ok" if registered == (expected or paths.launch_command()) else "stale"


# ---------------------------------------------------------------------------
# Session verrouillée
# ---------------------------------------------------------------------------
def is_session_locked() -> bool:
    """Vrai quand l'écran est verrouillé (ou qu'un écran sécurisé, comme l'UAC, est affiché)."""
    if not IS_WINDOWS:
        return False
    desktop = _user32.OpenInputDesktop(0, False, 0x0100)  # DESKTOP_SWITCHDESKTOP
    if not desktop:
        return True
    try:
        return not _user32.SwitchDesktop(desktop)
    finally:
        _user32.CloseDesktop(desktop)


# ---------------------------------------------------------------------------
# DX Light
# ---------------------------------------------------------------------------
DX_LIGHT_RE = re.compile(r"dx[\s_-]*light|robobloq", re.IGNORECASE)


def foreground_window() -> tuple[str, tuple[int, int, int, int]] | None:
    """Titre et rectangle (gauche, haut, droite, bas) de la fenêtre au premier plan, ou None."""
    if not IS_WINDOWS:
        return None
    hwnd = _user32.GetForegroundWindow()
    if not hwnd:
        return None
    length = _user32.GetWindowTextLengthW(hwnd)
    buffer = ctypes.create_unicode_buffer(length + 1)
    _user32.GetWindowTextW(hwnd, buffer, length + 1)
    rect = wintypes.RECT()
    if not _user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        return None
    return buffer.value, (rect.left, rect.top, rect.right, rect.bottom)


def running_processes() -> list[tuple[int, str]]:
    """(pid, nom de l'exécutable) de tous les processus."""
    if not IS_WINDOWS:
        return []

    class ProcessEntry(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
            ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wintypes.DWORD),
            ("cntThreads", wintypes.DWORD), ("th32ParentProcessID", wintypes.DWORD),
            ("pcPriClassBase", wintypes.LONG), ("dwFlags", wintypes.DWORD), ("szExeFile", wintypes.WCHAR * 260),
        ]

    _kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    _kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    _kernel32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(ProcessEntry)]
    _kernel32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(ProcessEntry)]
    _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]

    snapshot = _kernel32.CreateToolhelp32Snapshot(0x2, 0)  # TH32CS_SNAPPROCESS
    if snapshot in (None, wintypes.HANDLE(-1).value):
        return []
    found = []
    try:
        entry = ProcessEntry()
        entry.dwSize = ctypes.sizeof(ProcessEntry)
        ok = _kernel32.Process32FirstW(snapshot, ctypes.byref(entry))
        while ok:
            found.append((entry.th32ProcessID, entry.szExeFile))
            ok = _kernel32.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        _kernel32.CloseHandle(snapshot)
    return found


def find_dx_light() -> list[tuple[int, str]]:
    return [(pid, name) for pid, name in running_processes() if DX_LIGHT_RE.search(name)]


def close_process(pid: int) -> None:
    """Demande la fermeture, puis force si le processus résiste. À appeler sur clic de l'utilisateur."""
    flags = {"creationflags": NO_WINDOW, "capture_output": True}
    subprocess.run(["taskkill", "/PID", str(pid)], timeout=5, **flags)
    try:
        subprocess.run(["taskkill", "/PID", str(pid), "/F"], timeout=10, **flags) \
            if any(p == pid for p, _ in running_processes()) else None
    except subprocess.TimeoutExpired:
        pass


# ---------------------------------------------------------------------------
# Raccourcis globaux
# ---------------------------------------------------------------------------
MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_NOREPEAT = 0x1, 0x2, 0x4, 0x4000
WM_HOTKEY = 0x0312


def register_hotkey(hotkey_id: int, modifiers: int, vk: int) -> bool:
    """Raccourci lié au thread courant (le message WM_HOTKEY arrive dans sa boucle d'événements)."""
    return bool(IS_WINDOWS and _user32.RegisterHotKey(None, hotkey_id, modifiers | MOD_NOREPEAT, vk))


def unregister_hotkey(hotkey_id: int) -> None:
    if IS_WINDOWS:
        _user32.UnregisterHotKey(None, hotkey_id)


def open_folder(path) -> None:
    os.startfile(str(path))  # noqa: S606 — dossier de l'application, sur clic de l'utilisateur
