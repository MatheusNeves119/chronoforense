"""Extração de identificadores que permitem ligar dispositivos entre si."""

from __future__ import annotations

import ipaddress
import re
from dataclasses import dataclass

MAC = "MAC/BD_ADDR"
IMEI = "IMEI"
UDID = "UDID"
USB_SERIAL = "Serial USB"
IP = "IP"
EMAIL = "E-mail"
PHONE = "Telefone"
COORD = "Coordenada GNSS"
NAME = "Nome de aparelho"

KINDS: tuple[str, ...] = (IMEI, UDID, USB_SERIAL, MAC, EMAIL, PHONE, NAME, IP, COORD)


@dataclass(frozen=True, slots=True)
class Entity:
    kind: str
    value: str


_MAC = re.compile(r"(?<![0-9A-Fa-f:-])(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}(?![0-9A-Fa-f:-])")
_MAC_SKIP = frozenset({"00:00:00:00:00:00", "FF:FF:FF:FF:FF:FF", "02:00:00:00:00:00"})
_IMEI = re.compile(r"\b(?:IMEI\d?|InternationalMobileEquipmentIdentity\d?)\b\D{0,5}(\d{15})\b", re.I)
_UDID = re.compile(r"\b(?:UDID|UniqueDeviceID)\b\)?\s*[=:]\s*([0-9A-Fa-f]{40}|[0-9A-Fa-f]{8}-[0-9A-Fa-f]{16})\b")
_USB_SERIAL = (
    re.compile(r"USBSTOR[#\\][^#\\\s]+[#\\]([A-Za-z0-9]{6,40})(?:&\d)?", re.I),
    re.compile(r"\bS/N\s*:\s*([A-Za-z0-9]{6,40})(?:&\d)?", re.I),
    re.compile(r"\busb[^\r\n]{0,40}\bserial(?:Number)?\s*[=:]\s*([A-Za-z0-9]{6,40})\b", re.I),
)
_IP = re.compile(
    r"(?:\bip|\baddr|\baddress|\bhost|\bsrc|\bdst|\bgateway|\bdns|\binet|\bclient|\bpeer|\bserver)\w*[=: ]+((?:\d{1,3}\.){3}\d{1,3})\b",
    re.I,
)
_EMAIL = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.I)
_PHONE = re.compile(r"(?<![\w+])\+(?:\d[\s().-]?){9,14}\d(?!\d)")
_COORD_A = re.compile(
    r"\b(?:lat(?:itude)?|GPSLatitude)\s*[=:]\s*(-?\d{1,2}\.\d{3,})[^\d\r\n-]{1,24}?\b(?:lo?ng?(?:itude)?|GPSLongitude)\s*[=:]\s*(-?\d{1,3}\.\d{3,})",
    re.I,
)
_COORD_B = re.compile(r"(-?\d{1,2}\.\d{5,})\s*[|,;]\s*(-?\d{1,3}\.\d{5,})")
_NAMES = (
    re.compile(r"""\b(?:name|remote_?name|alias)\s*=\s*"([^"\r\n]{3,40})\"""", re.I),
    re.compile(r"\b(?:DeviceName|FriendlyName|Device Name)\)?\s*[=:]\s*(?![\"'])(.{3,60}?)\s*$", re.I),
)
_NAME_SKIP = frozenset({"unknown", "<private>", "null", "none", "n/a"})


def luhn_ok(digits: str) -> bool:
    total = 0
    for i, ch in enumerate(reversed(digits)):
        n = int(ch)
        if i % 2:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return total % 10 == 0


def normalize_mac(value: str) -> str:
    return value.upper().replace("-", ":")


def is_randomized_mac(value: str) -> bool:
    """Bit "localmente administrado" ligado: típico de MAC aleatório/privado (Wi-Fi/BLE)."""
    return bool(int(value[1], 16) & 0b10)


def is_public_ip(value: str) -> bool:
    try:
        ip = ipaddress.ip_address(value)
    except ValueError:
        return False
    return ip.is_global


def extract_coordinate(text: str) -> tuple[float, float] | None:
    m = _COORD_A.search(text) or _COORD_B.search(text)
    if not m:
        return None
    lat, lon = float(m[1]), float(m[2])
    if abs(lat) > 90 or abs(lon) > 180 or (lat == 0 and lon == 0):
        return None
    return lat, lon


def extract_entities(text: str) -> list[Entity]:
    found: dict[tuple[str, str], Entity] = {}

    def add(kind: str, value: str) -> None:
        found.setdefault((kind, value), Entity(kind, value))

    if ":" in text or "-" in text:
        for m in _MAC.finditer(text):
            mac = normalize_mac(m[0])
            if mac not in _MAC_SKIP:
                add(MAC, mac)
    for m in _IMEI.finditer(text):
        if luhn_ok(m[1]):
            add(IMEI, m[1])
    for m in _UDID.finditer(text):
        add(UDID, m[1].upper())
    for rx in _USB_SERIAL:
        for m in rx.finditer(text):
            add(USB_SERIAL, m[1].upper())
    if "." in text:
        for m in _IP.finditer(text):
            try:
                ip = ipaddress.ip_address(m[1])
            except ValueError:
                continue
            if not (ip.is_unspecified or ip.is_loopback or ip.is_multicast or str(ip) == "255.255.255.255"):
                add(IP, str(ip))
    if "@" in text:
        for m in _EMAIL.finditer(text):
            add(EMAIL, m[0].lower())
    if "+" in text:
        for m in _PHONE.finditer(text):
            add(PHONE, "+" + re.sub(r"\D", "", m[0]))
    coord = extract_coordinate(text)
    if coord:
        add(COORD, f"{coord[0]:.4f},{coord[1]:.4f}")
    for rx in _NAMES:
        for m in rx.finditer(text):
            name = m[1].strip()
            if name.lower() not in _NAME_SKIP:
                add(NAME, name)
    return list(found.values())
