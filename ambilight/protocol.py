"""Protocole du contrôleur Robobloq / DX Light.

Trame : "RB" | longueur totale | id | commande | données | checksum
  - longueur totale : nombre d'octets de la trame entière, checksum compris
  - id              : 1 à 254, s'incrémente à chaque trame
  - checksum        : somme de tous les octets précédents, modulo 256

setSectionLED (commande 134) : des sections de 5 octets
  [LED_début, R, G, B, LED_fin], les LED étant numérotées à partir de 1.

Trame groupée « SC » (commande 128, celle que DX Light utilise pour l'ambilight dès le micrologiciel 1.0.3) :
  "SC" | longueur totale sur 2 octets | id | 128 | sections de 5 octets | checksum
  Toute l'image tient dans UNE trame, que la liaison découpe en rapports consécutifs : les LED changent
  ensemble, sans pause entre paquets.

readDeviceInfo (commande 130) : le contrôleur répond avec son nombre de LED, son numéro de produit,
  la taille d'écran réglée et la version de son micrologiciel.
"""
from __future__ import annotations

from typing import Iterable, Sequence

HEADER = b"RB"
CMD_SET_SECTION_LED = 134
CMD_SYNC_SCREEN = 128
CMD_READ_DEVICE_INFO = 130
SYNC_HEADER = b"SC"
MAX_SECTIONS_PER_PACKET = 11
SECTION_SIZE = 5
ID_MIN, ID_MAX = 1, 254
LED_ALL_END = 254  # « jusqu'à la fin » : sert à tout éteindre

Section = Sequence[int]  # (début, r, g, b, fin)


def checksum(data: bytes) -> int:
    return sum(data) & 0xFF


def build_frame(frame_id: int, command: int, data: bytes = b"") -> bytes:
    if not ID_MIN <= frame_id <= ID_MAX:
        raise ValueError(f"id de trame hors limites : {frame_id}")
    if not 0 <= command <= 255:
        raise ValueError(f"commande hors limites : {command}")
    total = len(HEADER) + 3 + len(data) + 1
    if total > 255:
        raise ValueError("trame trop longue")
    body = HEADER + bytes([total, frame_id, command]) + bytes(data)
    return body + bytes([checksum(body)])


def build_set_section_led(frame_id: int, sections: Iterable[Section]) -> bytes:
    """Trame setSectionLED pour au plus MAX_SECTIONS_PER_PACKET sections."""
    sections = [tuple(s) for s in sections]
    if not 1 <= len(sections) <= MAX_SECTIONS_PER_PACKET:
        raise ValueError(f"1 à {MAX_SECTIONS_PER_PACKET} sections par paquet")
    for section in sections:
        if len(section) != SECTION_SIZE:
            raise ValueError(f"une section a {SECTION_SIZE} valeurs : {section}")
        if any(not 0 <= v <= 255 for v in section):
            raise ValueError(f"valeur hors 0-255 dans la section {section}")
    data = bytes(v for section in sections for v in section)
    return build_frame(frame_id, CMD_SET_SECTION_LED, data)


def chunk_sections(sections: Sequence[Section]) -> list[list[Section]]:
    n = MAX_SECTIONS_PER_PACKET
    return [list(sections[i:i + n]) for i in range(0, len(sections), n)]


class IdCounter:
    """Compteur d'id de trame : 1, 2, ... 254, 1, 2, ..."""

    def __init__(self) -> None:
        self._next = ID_MIN

    def next(self) -> int:
        value = self._next
        self._next = ID_MIN if value >= ID_MAX else value + 1
        return value


def led_section(led_number: int, rgb: Sequence[int]) -> tuple[int, int, int, int, int]:
    """Section d'une seule LED (numérotée à partir de 1)."""
    r, g, b = (int(c) for c in rgb)
    return (led_number, r, g, b, led_number)


def off_frame(frame_id: int) -> bytes:
    """Éteint toutes les LED : une section [1, 0, 0, 0, 254]."""
    return build_set_section_led(frame_id, [(1, 0, 0, 0, LED_ALL_END)])


# ---------------------------------------------------------------------------
# Trame groupée et lecture du contrôleur
# ---------------------------------------------------------------------------
def merge_runs(colors, tolerance: int = 0) -> list[tuple[int, int, int, int, int]]:
    """Sections couvrant TOUTES les LED, sans trou : les LED voisines de même couleur partagent une section.

    `colors` : suite de (r, g, b), la première étant la LED 1. Avec `tolerance` > 0, des couleurs qui
    diffèrent de moins que cela sur chaque canal sont fusionnées (moins d'octets à envoyer).
    """
    sections: list[tuple[int, int, int, int, int]] = []
    start = 1
    ref = None
    for number, rgb in enumerate(colors, start=1):
        rgb = tuple(int(c) for c in rgb)
        if ref is None:
            ref = rgb
        elif max(abs(a - b) for a, b in zip(rgb, ref)) > tolerance:
            sections.append((start, *ref, number - 1))
            start, ref = number, rgb
    if ref is not None:
        sections.append((start, *ref, len(colors)))
    return sections


def build_sync_screen(frame_id: int, sections: Iterable[Section]) -> bytes:
    """Trame groupée « SC » : toutes les sections d'une image d'un coup."""
    sections = [tuple(s) for s in sections]
    if not sections:
        raise ValueError("au moins une section")
    for section in sections:
        if len(section) != SECTION_SIZE or any(not 0 <= v <= 255 for v in section):
            raise ValueError(f"section invalide : {section}")
    if not ID_MIN <= frame_id <= ID_MAX:
        raise ValueError(f"id de trame hors limites : {frame_id}")
    total = 7 + SECTION_SIZE * len(sections)
    if total > 0xFFFF:
        raise ValueError("trame trop longue")
    head = SYNC_HEADER + total.to_bytes(2, "big") + bytes([frame_id, CMD_SYNC_SCREEN])
    body = head + bytes(v for section in sections for v in section)
    return body + bytes([checksum(body)])


def build_read_device_info(frame_id: int) -> bytes:
    return build_frame(frame_id, CMD_READ_DEVICE_INFO)


def parse_device_info(report: bytes) -> dict | None:
    """Décode la réponse à readDeviceInfo ; None si ce n'en est pas une.

    Octets : 5-7 numéro de produit, 8 taille d'écran (pouces), 11 nombre de LED, 12-19 identifiant, 21-23 version.
    """
    report = bytes(report)
    if len(report) < 24 or report[:2] not in (HEADER, SYNC_HEADER):
        return None
    return {
        "product": report[5:8].hex(),
        "display_size": report[8],
        "lamps": report[11],
        "uuid": report[12:20].hex(),
        "version": (report[21], report[22], report[23]),
    }
