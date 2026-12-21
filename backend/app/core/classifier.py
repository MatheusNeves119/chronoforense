"""Classificação Usuário × Sistema e marcadores temáticos."""

from __future__ import annotations

import re
from enum import IntFlag


class Tag(IntFlag):
    REDE = 1
    LOCALIZACAO = 2
    SEGURANCA = 4
    ERRO = 8
    ENERGIA = 16
    MIDIA = 32
    APPS = 64


TAG_LABELS: dict[Tag, str] = {
    Tag.REDE: "Rede",
    Tag.LOCALIZACAO: "Localização",
    Tag.SEGURANCA: "Segurança",
    Tag.ERRO: "Erro/Alerta",
    Tag.ENERGIA: "Energia",
    Tag.MIDIA: "Mídia/Arquivos",
    Tag.APPS: "Apps",
}

_TAG_RULES: tuple[tuple[Tag, re.Pattern[str]], ...] = (
    (
        Tag.REDE,
        re.compile(
            r"\b(?:BT|BLE|Bluetooth\w*|BD_ADDR|PBAP|wi-?fi|wlan\d?|ssid|LTE|TCU|modem|network|socket|tcp|udp|dns|https?"
            r"|IP=|OcuSync|RC connected|SYNC|cellular|baseband|bssid|rssi|hotspot|airdrop|netstats|link (?:loss|lost)"
            r"|NetworkList|DefaultGatewayMac|upload\w*)\b|(?:[0-9A-F]{2}:){5}[0-9A-F]{2}",
            re.I,
        ),
    ),
    (
        Tag.LOCALIZACAO,
        re.compile(
            r"\blat=|\blon=|latitude|longitude|GPSLatitude|\bGNSS\b|\bGPS\b|location|HOME ?point|\bNAV\b|\bNFZ\b|geofence"
            r"|-?\d{1,3}\.\d{5,}\s*\|\s*-?\d{1,3}\.\d{5,}",
            re.I,
        ),
    ),
    (
        Tag.SEGURANCA,
        re.compile(
            r"security|login|logon|logoff|password|senha|passcode|\bauth|fingerprint|biometr|keyguard|\block(?:ed)?\b"
            r"|unlock|account|credential|\bSAM\b|samparse|audit|encrypt|certificat|Pwd ",
            re.I,
        ),
    ),
    (
        Tag.ERRO,
        re.compile(
            r"<Error>|<Fault>|\bERROR\b|\bERR\b|\bWARN(?:ING)?\b|crash|\bfault|fail(?:ed|ure)?\b|exception|panic|bug_type"
            r"|Low battery|Battery LOW|\bANR\b",
            re.I,
        ),
    ),
    (Tag.ENERGIA, re.compile(r"battery|bateria|BAT%|\bpower\b|charging|ignition|\bvolt", re.I)),
    (
        Tag.MIDIA,
        re.compile(r"photo|video|JPEG|\.JPG|\.MP4|\bEXIF\b|media|file=|\bUSB\b|USBSTOR|SDCARD|download|upload", re.I),
    ),
    (Tag.APPS, re.compile(r"\b(?:com|br|net|org|dji)\.[a-z0-9_]+\.[a-z0-9_.]+", re.I)),
)

_USER = re.compile(
    r"ACTIVITY_RESUMED|MOVE_TO_FOREGROUND|SCREEN_INTERACTIVE|KEYGUARD_HIDDEN|USER_INTERACTION|SHORTCUT_INVOCATION"
    r"|WAKE_REASON_(?:FINGERPRINT|POWER|POWER_BUTTON)|Launch pkg|Launched app|Dismissed|Route SET|Arrived"
    r"|Ignition (?:ON|OFF)|Remote command|Door (?:un)?lock|USB device mounted|\bcall(?:_log| history| started| ended)?\b"
    r"|chamada|Capture JPEG|Recording (?:START|STOP)|Motors (?:START|STOP)|TAKEOFF|LANDING|Workout(?:Start|End|Stop)"
    r"|Session (?:START|STOP|END)|action_(?:called_)?account_(?:add|remove)|action_set_password|Last Login|Logon|Logoff"
    r"|\blogin\b|UserAssist|RecentDocs|TypedPaths|TypedURLs|RunMRU|OpenSave|LastVisited|SiriSearch|Enroll"
    r"|fingerprint[^\n]{0,80}(?:auth|verif|identif|remov|delet)|com\.android\.systemui, |br\.com\.[a-z]+\.android, "
    r"|Phonebook sync|Media.*play|Playback|\bplay(?:ed|ing)\b|Search(?:ed)? query|Steps |HeartRate|SpO2"
    r"|\bNFC\b[^\n]{0,60}\b(?:pay|payment|transaction)|SpringBoard.*(?:activat|launch|unlock|foreground)"
    r"|FrontBoard.*(?:launch|bootstrap)|lockstate|button (?:down|up|press)|unlocked by user|passcode entered"
    r"|Touch ?ID|Face ?ID|Posted pkg",
    re.I,
)


def tags_of(text: str) -> int:
    mask = 0
    for tag, rx in _TAG_RULES:
        if rx.search(text):
            mask |= tag
    return mask


def tag_names(mask: int) -> list[str]:
    return [label for tag, label in TAG_LABELS.items() if mask & tag]


def is_user_action(text: str) -> bool:
    """Ação direta de quem usa o aparelho (abrir app, desbloquear, comandar o veículo...)."""
    return bool(_USER.search(text))
