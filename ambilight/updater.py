"""Mises à jour depuis GitHub : liste des versions, téléchargement vérifié, installation et retour arrière.

Même contrat que Quai (voir README, « Mises à jour »). Règles :
  - rien n'est installé sans un clic de l'utilisateur ; jamais d'élévation de droits ; aucune télémétrie ;
  - seules les versions stables du dépôt du projet sont proposées, et toute URL doit être en https sur un hôte GitHub ;
  - le fichier téléchargé doit avoir la taille annoncée, le SHA-256 publié, être un programme Windows
    et annoncer la bonne version ; sinon rien n'est remplacé et le fichier temporaire est supprimé ;
  - l'ancien exécutable est gardé sous le nom `.old` jusqu'au prochain démarrage.
"""
from __future__ import annotations

import ctypes
import hashlib
import json
import os
import re
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path
from typing import Callable
from urllib.parse import urlparse

from . import paths
from .i18n import tr

REPO = "Skyarz31/ledcontroller"
ASSET_NAME = f"{paths.APP_NAME}.exe"
CHECK_EVERY = 4 * 3600                  # secondes : au plus une interrogation de GitHub toutes les 4 h
RECHECK_TIMER = 30 * 60                 # l'app vérifie toutes les 30 min si une interrogation est due (elle tourne des jours)
MAX_API = 4 * 1024 * 1024
MAX_NOTES = 256 * 1024
MAX_SUMS = 64 * 1024
TIMEOUT = 30

Version = tuple[int, int, int]
_TAG = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)$")


class UpdateError(Exception):
    """Erreur dont le message est lisible tel quel par l'utilisateur."""


class DownloadCancelled(Exception):
    pass


# ---------------------------------------------------------------------------- versions
def parse_version(text: str) -> Version | None:
    match = _TAG.match(text.strip())
    return (int(match[1]), int(match[2]), int(match[3])) if match else None


def version_text(version: Version) -> str:
    return ".".join(str(n) for n in version)


def current_version() -> Version:
    return parse_version(paths.VERSION) or (0, 0, 0)


def is_allowed_url(url: str) -> bool:
    try:
        parsed = urlparse(url)
    except ValueError:
        return False
    host = (parsed.hostname or "").lower()
    return parsed.scheme == "https" and (
        host in ("github.com", "api.github.com") or host.endswith(".githubusercontent.com") or host.endswith(".github.com"))


@dataclass(frozen=True)
class ReleaseInfo:
    version: Version
    tag: str
    name: str
    published: str                      # AAAA-MM-JJ
    body: str
    html_url: str
    asset_url: str | None
    asset_size: int
    asset_digest: str | None            # sha256 en hexadécimal, fourni par GitHub
    checksums_url: str | None
    notes_url: str | None

    @property
    def has_asset(self) -> bool:
        return self.asset_url is not None and self.asset_size > 0

    @property
    def text(self) -> str:
        return version_text(self.version)


def parse_releases(payload: str, asset_name: str = ASSET_NAME) -> list[ReleaseInfo]:
    """Versions stables (ni brouillon, ni préversion) dont l'étiquette est `vN.N.N`, la plus récente d'abord.

    Une version sans fichier pour cette application est gardée (elle sera affichée comme indisponible).
    """
    try:
        data = json.loads(payload)
    except ValueError as exc:
        raise UpdateError(tr("Réponse de GitHub illisible.")) from exc
    if not isinstance(data, list):
        raise UpdateError(tr("Réponse de GitHub inattendue."))
    found: list[ReleaseInfo] = []
    for item in data:
        if not isinstance(item, dict) or item.get("draft") or item.get("prerelease"):
            continue
        tag = str(item.get("tag_name") or "")
        version = parse_version(tag)
        if version is None:
            continue
        url = size = digest = sums = notes = None
        size = 0
        for asset in item.get("assets") or []:
            if not isinstance(asset, dict):
                continue
            name, link = str(asset.get("name") or ""), str(asset.get("browser_download_url") or "")
            if not link or not is_allowed_url(link):
                continue
            if name.lower() == asset_name.lower():
                url = link
                size = asset.get("size") if isinstance(asset.get("size"), int) else 0
                given = str(asset.get("digest") or "")
                if given.lower().startswith("sha256:"):
                    digest = given[7:].lower()
            elif name.lower() == "sha256sums.txt":
                sums = link
            elif name.lower() == "release-notes.json":
                notes = link
        found.append(ReleaseInfo(version, tag, str(item.get("name") or ""), str(item.get("published_at") or "")[:10],
                                 str(item.get("body") or ""), str(item.get("html_url") or ""),
                                 url, size, digest, sums, notes))
    found.sort(key=lambda r: r.version, reverse=True)
    return found


# ---------------------------------------------------------------------------- réseau
class _SafeRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not is_allowed_url(newurl):
            raise UpdateError(tr("Le téléchargement a été redirigé vers un hôte inattendu."))
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def default_open(url: str, accept: str = "*/*"):
    """Ouvre une URL (en-têtes : seulement un User-Agent « LedController/version », rien qui identifie le PC)."""
    request = urllib.request.Request(url, headers={
        "User-Agent": f"{paths.APP_NAME}/{paths.VERSION}", "Accept": accept, "X-GitHub-Api-Version": "2022-11-28"})
    return urllib.request.build_opener(_SafeRedirects).open(request, timeout=TIMEOUT)


def _explain_http(code: int) -> UpdateError:
    if code == 404:
        return UpdateError(tr("Aucune version publique trouvée (GitHub répond 404). Le dépôt est peut-être privé."))
    if code in (403, 429):
        return UpdateError(tr("GitHub limite les requêtes pour le moment. Réessaie dans quelques minutes."))
    return UpdateError(tr("GitHub a répondu par une erreur ({}).", code))


# ---------------------------------------------------------------------------- vérification du fichier
class _FixedFileInfo(ctypes.Structure):
    _fields_ = [(name, wintypes.DWORD) for name in (
        "dwSignature", "dwStrucVersion", "dwFileVersionMS", "dwFileVersionLS", "dwProductVersionMS",
        "dwProductVersionLS", "dwFileFlagsMask", "dwFileFlags", "dwFileOS", "dwFileType", "dwFileSubtype",
        "dwFileDateMS", "dwFileDateLS")]


def read_product_version(path: str | Path) -> Version | None:
    """Version de produit inscrite dans les ressources d'un exécutable Windows (sans l'exécuter)."""
    try:
        path = Path(path).resolve()                  # l'API Windows refuse parfois les chemins relatifs
        api = ctypes.WinDLL("version")
        api.GetFileVersionInfoSizeW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(wintypes.DWORD)]
        api.GetFileVersionInfoSizeW.restype = wintypes.DWORD
        api.GetFileVersionInfoW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p]
        api.GetFileVersionInfoW.restype = wintypes.BOOL
        api.VerQueryValueW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_void_p),
                                       ctypes.POINTER(wintypes.UINT)]
        api.VerQueryValueW.restype = wintypes.BOOL
        size = api.GetFileVersionInfoSizeW(str(path), None)
        if not size:
            return None
        buffer = ctypes.create_string_buffer(size)
        if not api.GetFileVersionInfoW(str(path), 0, size, buffer):
            return None
        pointer, length = ctypes.c_void_p(), wintypes.UINT()
        if not api.VerQueryValueW(buffer, "\\", ctypes.byref(pointer), ctypes.byref(length)) or not pointer.value:
            return None
        info = _FixedFileInfo.from_address(pointer.value)
        return (info.dwProductVersionMS >> 16, info.dwProductVersionMS & 0xFFFF, info.dwProductVersionLS >> 16)
    except (OSError, AttributeError, ValueError):
        return None


def verify_executable(path: str | Path, expected: Version,
                      read_version: Callable[[str | Path], Version | None] = read_product_version) -> None:
    """Un programme Windows qui annonce la version attendue. Refuse tout le reste."""
    with open(path, "rb") as handle:
        if handle.read(2) != b"MZ":
            raise UpdateError(tr("Le fichier téléchargé n'est pas un programme Windows."))
    found = read_version(path)
    if found != expected:
        raise UpdateError(tr("Le programme téléchargé annonce une autre version ({}).", version_text(found) if found else tr('inconnue')))


# ---------------------------------------------------------------------------- installation
def can_write_next_to(exe: str | Path) -> bool:
    probe = Path(str(exe) + ".probe")
    try:
        probe.write_bytes(b"")
        probe.unlink()
        return True
    except OSError:
        return False


def install(verified: str | Path, exe: str | Path) -> None:
    """Remplace l'exécutable : l'ancien (même en cours d'exécution, Windows l'autorise) devient `.old`."""
    exe, old = Path(exe), Path(str(exe) + ".old")
    try:
        old.unlink(missing_ok=True)
    except OSError:
        pass
    os.replace(exe, old)
    try:
        os.replace(verified, exe)
    except OSError:
        try:
            os.replace(old, exe)
        except OSError:
            pass
        raise


def cleanup_old(exe: str | Path) -> None:
    """À appeler quand la nouvelle version a bien démarré : supprime l'ancien exécutable et les restes de téléchargement."""
    for suffix in (".old", ".download"):
        try:
            Path(str(exe) + suffix).unlink(missing_ok=True)
        except OSError:
            pass


def relaunch(exe: str | Path | None = None, updated: bool = True) -> None:
    """Démarre le programme (le nouvel exécutable après une mise à jour, sinon celui-ci), qui attend la fin de ce
    processus avant de prendre l'instance unique."""
    if exe is not None:
        command = [str(exe)]
    elif paths.is_frozen():
        command = [sys.executable]
    else:                                              # lancé depuis les sources
        command = [sys.executable, str(Path(__file__).resolve().parent.parent / "launcher.py")]
    command += ["--gui", "--wait-pid", str(os.getpid())] + (["--updated"] if updated else [])
    env = dict(os.environ)
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"        # sinon le nouvel exécutable réutilise le dossier temporaire de celui-ci
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    subprocess.Popen(command, env=env, close_fds=True, creationflags=flags)


def wait_for_pid(pid: int, timeout: float = 15.0) -> bool:
    """Attend la fin d'un processus (au plus `timeout` s). Vrai s'il est terminé ou introuvable."""
    try:
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        handle = kernel.OpenProcess(0x00100000, False, pid)        # SYNCHRONIZE
        if not handle:
            return True
        try:
            return kernel.WaitForSingleObject(handle, int(timeout * 1000)) == 0
        finally:
            kernel.CloseHandle(handle)
    except (OSError, AttributeError):
        return True


def running_exe() -> Path | None:
    """L'exécutable installé qui tourne (None quand on lance les sources : rien à remplacer)."""
    return Path(sys.executable) if paths.is_frozen() else None


# ---------------------------------------------------------------------------- notes embarquées
def embedded_notes(lang: str = "fr", version: str = paths.VERSION) -> str:
    """Notes de la version en cours, livrées dans l'exécutable (pas besoin de réseau)."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    for code in (lang, "en"):
        path = base / "release-notes" / version / f"{code}.md"
        try:
            text = path.read_text(encoding="utf-8").strip()
        except OSError:
            continue
        if text:
            return text
    return ""


# ---------------------------------------------------------------------------- le moteur
class Updater:
    def __init__(self, opener: Callable[..., object] | None = None, api_url: str | None = None,
                 asset_name: str = ASSET_NAME,
                 read_version: Callable[[str | Path], Version | None] = read_product_version) -> None:
        self._open = opener or default_open
        self._api = api_url or f"https://api.github.com/repos/{REPO}/releases?per_page=100"
        self.asset_name = asset_name
        self._read_version = read_version

    def _response(self, url: str, accept: str = "*/*"):
        if not is_allowed_url(url):
            raise UpdateError(tr("Téléchargement refusé : hôte inconnu."))
        try:
            response = self._open(url, accept)
        except UpdateError:
            raise
        except urllib.error.HTTPError as exc:
            raise _explain_http(exc.code) from exc
        except (urllib.error.URLError, OSError) as exc:
            raise UpdateError(tr("Pas de connexion à GitHub.")) from exc
        status = getattr(response, "status", 200)
        if status >= 400:
            raise _explain_http(status)
        return response

    def _text(self, url: str, limit: int, accept: str = "*/*") -> str:
        with self._response(url, accept) as response:
            length = response.headers.get("Content-Length")
            if length and length.isdigit() and int(length) > limit:
                raise UpdateError(tr("La réponse est trop volumineuse."))
            data = response.read(limit + 1)
        if len(data) > limit:
            raise UpdateError(tr("La réponse est trop volumineuse."))
        return data.decode("utf-8", errors="replace")

    def list_releases(self) -> list[ReleaseInfo]:
        sample = os.environ.get("LEDCONTROLLER_SAMPLE_RELEASES")
        if sample and os.environ.get("LEDCONTROLLER_NO_DEVICE") and Path(sample).is_file():    # captures d'écran en mode démo
            return parse_releases(Path(sample).read_text(encoding="utf-8"), self.asset_name)
        return parse_releases(self._text(self._api, MAX_API, "application/vnd.github+json"), self.asset_name)

    def notes(self, release: ReleaseInfo, lang: str = "fr") -> str:
        """Notes dans la langue demandée (release-notes.json), sinon le texte de la version GitHub."""
        if release.notes_url and lang != "en":
            try:
                table = json.loads(self._text(release.notes_url, MAX_NOTES))
                text = table.get(lang) if isinstance(table, dict) else None
                if isinstance(text, str) and text.strip():
                    return text
            except (UpdateError, ValueError):
                pass
        return release.body

    def _expected_checksum(self, release: ReleaseInfo) -> str | None:
        if release.asset_digest:
            return release.asset_digest
        if not release.checksums_url:
            return None
        for line in self._text(release.checksums_url, MAX_SUMS).splitlines():
            parts = line.replace("*", " ").split()
            if len(parts) >= 2 and parts[-1].lower() == self.asset_name.lower() and len(parts[0]) == 64:
                return parts[0].lower()
        return None

    def download(self, release: ReleaseInfo, target_exe: str | Path,
                 progress: Callable[[int, int], None] | None = None,
                 cancel: threading.Event | None = None) -> Path:
        """Télécharge à côté de `target_exe` et vérifie taille, SHA-256 et version. Renvoie le fichier vérifié."""
        if not release.has_asset:
            raise UpdateError(tr("Cette version ne contient pas de fichier à installer."))
        expected = self._expected_checksum(release)
        if expected is None:
            raise UpdateError(tr("Cette version ne publie pas de somme de contrôle : son intégrité ne peut pas être vérifiée."))
        temp = Path(str(target_exe) + ".download")
        temp.unlink(missing_ok=True)
        digest = hashlib.sha256()
        try:
            with self._response(release.asset_url or "") as response:
                final = response.geturl() if hasattr(response, "geturl") else release.asset_url
                if not is_allowed_url(final):
                    raise UpdateError(tr("Le téléchargement a été redirigé vers un hôte inattendu."))
                length = response.headers.get("Content-Length")
                total = int(length) if length and length.isdigit() else release.asset_size
                if total != release.asset_size:
                    raise UpdateError(tr("La taille du fichier ne correspond pas à celle annoncée."))
                done = 0
                with open(temp, "wb") as out:
                    while True:
                        if cancel is not None and cancel.is_set():
                            raise DownloadCancelled()
                        chunk = response.read(1 << 16)
                        if not chunk:
                            break
                        done += len(chunk)
                        if done > release.asset_size:
                            raise UpdateError(tr("Le téléchargement est plus gros que prévu."))
                        digest.update(chunk)
                        out.write(chunk)
                        if progress is not None:
                            progress(done, total)
                if done != release.asset_size:
                    raise UpdateError(tr("Le téléchargement est incomplet."))
            if digest.hexdigest() != expected.lower():
                raise UpdateError(tr("La somme de contrôle ne correspond pas : le fichier est corrompu ou a été modifié."))
            verify_executable(temp, release.version, self._read_version)
            return temp
        except BaseException:
            temp.unlink(missing_ok=True)
            raise
