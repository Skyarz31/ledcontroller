"""Liaison USB avec le contrôleur : série (CH340) ou HID, détection automatique."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

import threading
import time

import serial
from serial.tools import list_ports

try:
    import hid  # paquet « hidapi »
except ImportError:  # HID facultatif : le mode série fonctionne sans
    hid = None

from .config import Settings

VID = 0x1A86
PID_SERIAL = 0xFE0C
PID_HID = 0xFE07
HID_REPORT_SIZE = 64

BUSY_HINT = "Ferme DX Light (et tout autre programme qui utilise le contrôleur)."


class TransportError(Exception):
    """Contrôleur introuvable ou impossible à ouvrir."""


class Transport(ABC):
    description = ""

    @abstractmethod
    def write(self, frame: bytes) -> None: ...

    def request(self, frame: bytes, timeout: float = 0.6) -> bytes | None:
        """Envoie une trame et renvoie la réponse portant le même id (None si le contrôleur ne répond pas)."""
        return None

    def close(self) -> None:
        pass


class NullTransport(Transport):
    """Pas de matériel : l'aperçu fonctionne, rien n'est envoyé."""

    description = "aucun contrôleur (aperçu seul)"

    def write(self, frame: bytes) -> None:
        pass


class SerialTransport(Transport):
    def __init__(self, port: str, baudrate: int = 115200) -> None:
        try:
            self._ser = serial.Serial(
                port, baudrate, bytesize=serial.EIGHTBITS,
                parity=serial.PARITY_NONE, stopbits=serial.STOPBITS_ONE,
                write_timeout=1,
            )
        except (serial.SerialException, OSError) as exc:
            raise TransportError(f"impossible d'ouvrir {port} : {exc}. {BUSY_HINT}") from exc
        self.description = f"série {port} @ {baudrate} bauds"

    def write(self, frame: bytes) -> None:
        self._ser.write(frame)

    def request(self, frame: bytes, timeout: float = 0.6) -> bytes | None:
        try:
            self._ser.reset_input_buffer()
            self._ser.write(frame)
            deadline = time.monotonic() + timeout
            buffer = b""
            while time.monotonic() < deadline:
                buffer += self._ser.read(self._ser.in_waiting or 1)
                start = buffer.find(b"RB")
                if start >= 0 and len(buffer) > start + 3:
                    length = buffer[start + 2]
                    if len(buffer) >= start + length:
                        answer = buffer[start:start + length]
                        if answer[3] == frame[3]:
                            return answer
                        buffer = buffer[start + length:]
        except (serial.SerialException, OSError):
            pass
        return None

    def close(self) -> None:
        self._ser.close()


class HidTransport(Transport):
    def __init__(self, path: bytes) -> None:
        self._dev = hid.device()
        try:
            self._dev.open_path(path)
        except (OSError, ValueError) as exc:
            raise TransportError(f"impossible d'ouvrir le périphérique HID : {exc}. {BUSY_HINT}") from exc
        self.description = f"HID {VID:04X}:{PID_HID:04X}"
        self._io = threading.Lock()          # les rapports d'une trame ne doivent jamais s'entremêler avec ceux d'une autre

    @staticmethod
    def report(frame: bytes) -> bytes:
        """Rapport de 64 octets (rempli de zéros) précédé de l'octet 0 (report id)."""
        if len(frame) > HID_REPORT_SIZE:
            raise ValueError("trame plus longue qu'un rapport HID")
        return b"\x00" + frame.ljust(HID_REPORT_SIZE, b"\x00")

    @staticmethod
    def reports(frame: bytes) -> list[bytes]:
        """Une trame, découpée en rapports consécutifs de 64 octets (comme le fait DX Light)."""
        return [HidTransport.report(frame[i:i + HID_REPORT_SIZE]) for i in range(0, len(frame), HID_REPORT_SIZE)]

    def write(self, frame: bytes) -> None:
        with self._io:
            for report in self.reports(frame):
                if self._dev.write(report) < 0:
                    raise OSError("écriture HID refusée")

    def request(self, frame: bytes, timeout: float = 0.6) -> bytes | None:
        try:
            self.write(frame)
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                data = self._dev.read(HID_REPORT_SIZE, max(1, int((deadline - time.monotonic()) * 1000)))
                data = bytes(data or b"")
                if data[:1] == b"\x00" and data[1:3] in (b"RB", b"SC"):      # certains pilotes laissent l'octet « report id »
                    data = data[1:]
                if data[:2] in (b"RB", b"SC") and len(data) > 3 and data[3] == frame[3]:
                    return data
        except (OSError, ValueError):
            pass
        return None

    def close(self) -> None:
        if self._dev is not None:
            self._dev.close()
            self._dev = None


# ---------------------------------------------------------------------------
@dataclass
class DeviceInfo:
    kind: str          # "serial" ou "hid"
    ident: str         # nom du port ou chemin HID
    description: str
    vid: int | None
    pid: int | None
    is_controller: bool


def list_devices() -> list[DeviceInfo]:
    """Ports série (tous) et périphériques HID du constructeur (VID 0x1A86)."""
    found = []
    for port in list_ports.comports():
        found.append(DeviceInfo(
            "serial", port.device, port.description or "", port.vid, port.pid,
            (port.vid, port.pid) == (VID, PID_SERIAL),
        ))
    if hid is not None:
        for info in hid.enumerate(VID, 0):
            path = info["path"]
            found.append(DeviceInfo(
                "hid", path.decode(errors="replace") if isinstance(path, bytes) else str(path),
                info.get("product_string") or "périphérique HID",
                info["vendor_id"], info["product_id"], info["product_id"] == PID_HID,
            ))
    return found


VENDOR_USAGE_PAGE = 0xFF00


def select_hid_paths(infos: list[dict]) -> list[bytes]:
    """Chemins HID à essayer. Le contrôleur expose deux interfaces : une collection
    vendeur (usage page 0xFF00, celle de DX Light) et un clavier (usage page 1),
    que Windows réserve et qu'il ne faut jamais ouvrir. Les interfaces vendeur passent en premier.
    """
    usable = [i for i in infos if i.get("usage_page") != 1]
    usable.sort(key=lambda i: i.get("usage_page", 0) < VENDOR_USAGE_PAGE)
    return [i["path"] for i in usable]


def _hid_paths() -> list[bytes]:
    if hid is None:
        return []
    return select_hid_paths(hid.enumerate(VID, PID_HID))


def open_transport(settings: Settings) -> Transport:
    """Ouvre le contrôleur (série d'abord, puis HID en mode auto)."""
    errors: list[str] = []

    if settings.transport in ("auto", "serial"):
        ports = [settings.serial_port] if settings.serial_port else [
            p.device for p in list_ports.comports() if (p.vid, p.pid) == (VID, PID_SERIAL)
        ]
        for port in ports:
            try:
                return SerialTransport(port, settings.baudrate)
            except TransportError as exc:
                errors.append(str(exc))
        if not ports:
            errors.append(f"aucun port série {VID:04X}:{PID_SERIAL:04X}")

    if settings.transport in ("auto", "hid"):
        if hid is None:
            errors.append("module hidapi absent (pip install hidapi)")
        paths = _hid_paths()
        for path in paths:
            try:
                return HidTransport(path)
            except TransportError as exc:
                errors.append(str(exc))
        if hid is not None and not paths:
            errors.append(f"aucun périphérique HID {VID:04X}:{PID_HID:04X}")

    raise TransportError("contrôleur introuvable : " + " ; ".join(errors))
