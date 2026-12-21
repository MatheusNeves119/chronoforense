"""Tradução de linhas técnicas de log para português claro.

Regras ordenadas do mais específico para o mais genérico e agrupadas por categoria; cada grupo
tem um "portão" barato que evita testar regras sem chance de casar.

Fidelidade: só se descreve o que está explícito na linha. Códigos sem documentação oficial
(ex.: códigos de resultado de fabricante) aparecem literalmente, como ``(código: M)``, e linhas
sem regra recebem um texto neutro, sem inventar ação.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass

from .classifier import Tag, tag_names

FALLBACK = "Evento técnico sem tradução específica"
PRIVATE_ONLY = "Campo ocultado pelo iOS na coleta lógica (<private>)"
UNTRANSLATED_CATEGORY = "Não traduzido"
_PRIVATE_SUFFIX = " · parte do texto ocultada pelo iOS (<private>)"

KNOWN_APPS: dict[str, str] = {
    "com.whatsapp": "WhatsApp",
    "com.whatsapp.w4b": "WhatsApp Business",
    "net.whatsapp.whatsapp": "WhatsApp",
    "net.whatsapp.whatsappsmb": "WhatsApp Business",
    "com.instagram.android": "Instagram",
    "com.burbn.instagram": "Instagram",
    "com.facebook.katana": "Facebook",
    "com.facebook.facebook": "Facebook",
    "com.facebook.orca": "Messenger",
    "com.facebook.messenger": "Messenger",
    "org.telegram.messenger": "Telegram",
    "ph.telegra.telegraph": "Telegram",
    "org.thoughtcrime.securesms": "Signal",
    "org.whispersystems.signal": "Signal",
    "com.zhiliaoapp.musically": "TikTok",
    "com.ss.android.ugc.trill": "TikTok",
    "com.twitter.android": "X (Twitter)",
    "com.atebits.tweetie2": "X (Twitter)",
    "com.snapchat.android": "Snapchat",
    "com.google.android.gm": "Gmail",
    "com.google.gmail": "Gmail",
    "com.android.chrome": "Chrome",
    "com.google.chrome.ios": "Chrome",
    "com.apple.mobilesafari": "Safari",
    "com.google.android.apps.maps": "Google Maps",
    "com.google.maps": "Google Maps",
    "com.waze": "Waze",
    "com.waze.iphone": "Waze",
    "com.apple.maps": "Mapas (Apple)",
    "com.ubercab": "Uber",
    "com.ubercab.uberclient": "Uber",
    "com.taxis99": "99",
    "com.nu.production": "Nubank",
    "com.picpay": "PicPay",
    "com.mercadolibre": "Mercado Livre",
    "br.com.bb.android": "Banco do Brasil",
    "com.itau": "Itaú",
    "br.com.intermedium": "Banco Inter",
    "com.android.camera": "Câmera",
    "com.android.camera2": "Câmera",
    "com.sec.android.app.camera": "Câmera (Samsung)",
    "com.apple.camera": "Câmera (iOS)",
    "com.sec.android.gallery3d": "Galeria (Samsung)",
    "com.google.android.apps.photos": "Google Fotos",
    "com.apple.mobileslideshow": "Fotos (iOS)",
    "com.android.dialer": "Telefone",
    "com.google.android.dialer": "Telefone (Google)",
    "com.samsung.android.dialer": "Telefone (Samsung)",
    "com.apple.mobilephone": "Telefone (iOS)",
    "com.google.android.apps.messaging": "Mensagens (Google)",
    "com.samsung.android.messaging": "Mensagens (Samsung)",
    "com.apple.mobilesms": "Mensagens (iOS)",
    "com.android.systemui": "Interface do sistema (SystemUI)",
    "com.apple.springboard": "Tela inicial do iOS (SpringBoard)",
    "com.android.settings": "Configurações",
    "com.apple.preferences": "Ajustes (iOS)",
    "com.google.android.youtube": "YouTube",
    "com.google.ios.youtube": "YouTube",
    "com.spotify.music": "Spotify",
    "com.spotify.client": "Spotify",
    "com.samsung.android.spay": "Samsung Wallet",
    "com.google.android.apps.walletnfcrel": "Google Wallet",
    "com.apple.passbook": "Wallet (Apple)",
    "com.google.android.apps.fitness": "Google Fit",
    "com.google.android.wearable.app": "Wear OS",
    "com.apple.health": "Saúde (Apple)",
    "dji.go.v4": "DJI GO 4",
    "dji.go.v5": "DJI Fly",
}


@dataclass(frozen=True, slots=True)
class Context:
    tags: int = 0
    device: str = ""
    path: str = ""


@dataclass(frozen=True, slots=True)
class Translation:
    text: str
    category: str
    generic: bool


def _rx(pattern: str, flags: int = re.I) -> re.Pattern[str]:
    return re.compile(pattern, flags)


def clip(text: str, n: int = 70) -> str:
    text = text.strip()
    return text if len(text) <= n else text[: n - 1] + "…"


# extratores
_APP_LABEL = _rx(
    r"""\b(?:bundleID|bundle_id|bundleIdentifier|CFBundleIdentifier|packageName|package|pkg|app)\b["']?\s*[=:]?\s*["']?"""
    r"([A-Za-z][\w-]*(?:\.[\w-]+)+)"
)
_PACKAGE = _rx(r"\b((?:com|br|net|org|io|me|tv|co|de|jp|uk|ru|cn|in|ai|app|air|dji|ph|ws|us)\.[A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)*)")
_SYSTEM_PACKAGE = _rx(r"^com\.apple\.(?:springboard|frontboard|runningboard|backboard)\b|^com\.android\.(?:server|internal)\b")
_CLASS_SUFFIX = re.compile(r"\.[A-Z]\w*(?:Activity|Service|Receiver|Provider|Fragment)$")
_MAC = _rx(r"\b(?:[0-9A-Fx]{2}[:-]){5}[0-9A-Fx]{2}\b")
_MAC_NULL = re.compile(r"^(?:00:){5}00$|^(?:FF:){5}FF$|^(?:XX:){5}XX$")
_NAME = _rx(r"""\b(?:name|device_?name|devicename|alias|remote_?name)\s*[=:]\s*(?:"([^"\r\n]{1,60})"|'([^'\r\n]{1,60})')""")
_SSID = _rx(r"""(?<![A-Za-z])SSID\s*(?:[=:]\s*)?["']([^"'\r\n]{1,40})["']|(?<![A-Za-z])SSID\s*[=:]\s*([^\s,;"'\]]{1,40})""")
_BSSID = _rx(r"\bBSSID\s*[=:]?\s*((?:[0-9A-Fx]{2}:){5}[0-9A-Fx]{2})")
_COORD_A = _rx(r"\blat(?:itude)?\s*[=:]\s*(-?\d{1,2}(?:\.\d+)?)[^\d\r\n-]{1,24}?\blo?ng?(?:itude)?\s*[=:]\s*(-?\d{1,3}(?:\.\d+)?)")
_COORD_B = re.compile(r"(-?\d{1,2}\.\d{5,})\s*[|,;]\s*(-?\d{1,3}\.\d{5,})")
_FILE = _rx(
    r"([\w-][\w.-]{0,80}\.(?:jpe?g|heic|png|gif|dng|mp4|mov|3gp|avi|mkv|m4a|mp3|wav|aac|pdf|docx?|xlsx?|pptx?|txt|zip"
    r"|rar|7z|apk|ipa|exe|lnk|csv))(?![\w])"
)
_PATH = re.compile(
    r"([A-Za-z]:\\[^\t\"|<>\r\n]+?|\\\\[^\t\"|<>\r\n]+?|\{[0-9A-Fa-f-]{36}\}\\[^\t\"|<>\r\n]+?|%\w+%\\[^\t\"|<>\r\n]+?)"
    r"(?=\s*\(\d+\)|\s{2,}|\s*[|;\"]|\s*$)"
)
_URL = _rx(r"\b(?:https?|ftp)://[^\s\"'<>|]+|\bwww\.[^\s\"'<>|]+")
_USB = _rx(r"Ven_([^&\\\s]+)&Prod_([^&\\\s]+)")
_DRIVE = _rx(r"DosDevices\\([A-Z]:)")
_PROC = (
    re.compile(r"\b([A-Za-z][\w.-]{1,40})\[\d+\]"),
    re.compile(r"(?:^|\s)[VDIWEF]/([\w.$-]{2,40})\s*\("),
    re.compile(r"\s\d+\s+\d+\s+[VDIWEF]\s+([\w.$-]{2,40})\s*:"),
)
_CODE = _rx(
    r"\b(?:result(?:Code)?|resultado|res|ret|code|errCode|errorCode|error_code|acquiredInfo|vendorCode|reason|status)"
    r"\s*[=:]\s*\(?\s*([A-Za-z0-9_-]{1,16})"
)
_FAIL = _rx(r"\b(?:fail(?:ed|ure|s)?|rejected|mismatch|not ?match(?:ed)?|denied|invalid|wrong|incorrect|unsuccessful|timed? ?out|refused|unable)\b")
_OK = _rx(r"\b(?:success(?:ful|fully)?|succeeded|matched|accepted|verified|passed|authenticated)\b")
_EMAIL = _rx(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}")
_PHONE = re.compile(r"(?<![\w+])\+(?:\d[\s().-]?){9,14}\d")
_PCT = re.compile(r"(\d{1,3}(?:[.,]\d+)?)\s*%")
_QUERY = _rx(r"""\bquery\s*[=:]\s*(?:"([^"\r\n]{1,60})"|'([^'\r\n]{1,60})'|([^\s,;]{1,60}))""")
_DEST = _rx(r"""\b(?:dest(?:ination)?|destino)\s*[=:]\s*(?:"([^"\r\n]{1,60})"|([^,;|\r\n]{1,60}))""")
_ETA = _rx(r"\b(?:ETA|arrival)\s*[=:]?\s*(\d{1,2}:\d{2}(?::\d{2})?)")
_MRU_VALUE = _rx(r"(?:RunMRU|TypedPaths)\b[\s:=]*(?!LastWrite)(\S[^\r\n]{0,79})$")
_ON = _rx(r"\b(?:on|true|enabled?|STATE_ON|turn(?:ed|ing)? on|activated|started)\b")
_OFF = _rx(r"\b(?:off|false|disabled?|STATE_OFF|turn(?:ed|ing)? off|deactivated|stopped)\b")


def _first(*values: str | None) -> str | None:
    return next((v for v in values if v), None)


def _clean_pkg(pkg: str) -> str:
    return _CLASS_SUFFIX.sub("", pkg.rstrip(".-_"))


def app_of(msg: str) -> str | None:
    if m := _APP_LABEL.search(msg):
        return _clean_pkg(m[1])
    first = None
    for m in _PACKAGE.finditer(msg):
        pkg = _clean_pkg(m[1])
        first = first or pkg
        if not _SYSTEM_PACKAGE.search(pkg):
            return pkg
    return first


def app_label(pkg: str | None) -> str | None:
    if not pkg:
        return None
    name = KNOWN_APPS.get(pkg.lower())
    return f"{name} ({pkg})" if name else pkg


def app_suffix(msg: str, prefix: str = " no app ") -> str:
    label = app_label(app_of(msg))
    return prefix + label if label else ""


def mac_of(msg: str) -> str | None:
    for m in _MAC.finditer(msg):
        value = m[0].upper().replace("-", ":")
        if not _MAC_NULL.match(value):
            return value
    return None


def name_of(msg: str) -> str | None:
    m = _NAME.search(msg)
    return clip(_first(m[1], m[2]) or "", 50) if m else None


def target_of(msg: str) -> str | None:
    name, mac = name_of(msg), mac_of(msg)
    if name and mac:
        return f'"{name}" (MAC {mac})'
    if name:
        return f'"{name}"'
    return f"MAC {mac}" if mac else None


def coord_of(msg: str) -> tuple[float, float] | None:
    m = _COORD_A.search(msg) or _COORD_B.search(msg)
    if not m:
        return None
    lat, lon = float(m[1]), float(m[2])
    return (lat, lon) if abs(lat) <= 90 and abs(lon) <= 180 else None


def _coord_text(msg: str) -> str:
    m = _COORD_A.search(msg) or _COORD_B.search(msg)
    return f" em {m[1]}, {m[2]}" if m and coord_of(msg) else ""


def _code(msg: str) -> str:
    m = _CODE.search(msg)
    return f" (código: {m[1]})" if m else ""


def _outcome(msg: str) -> str:
    if _FAIL.search(msg):
        return " (falha)"
    return " (sucesso)" if _OK.search(msg) else ""


def process_of(msg: str) -> str | None:
    for rx in _PROC:
        if m := rx.search(msg):
            return m[1]
    return None


def _who(msg: str) -> str | None:
    return app_label(app_of(msg)) or process_of(msg)


def file_of(msg: str) -> str | None:
    m = _PATH.search(msg) or _FILE.search(msg)
    return clip(m[1], 80) if m else None


def _pct(msg: str) -> str:
    m = _PCT.search(msg)
    return f": {m[1]}%" if m else ""


def _toggle(msg: str, on: str, off: str, other: str) -> str:
    is_on, is_off = bool(_ON.search(msg)), bool(_OFF.search(msg))
    if is_on and not is_off:
        return on
    if is_off and not is_on:
        return off
    return other


# conexões
_BT = _rx(r"\bBluetooth\w*|\b(?:BT|BLE|BD_ADDR|bta?_\w+|btif\w*|A2DP|HFP|AVRCP|GATT|RFCOMM|L2CAP|PBAP)\b")
_WIFI = _rx(r"\b(?:wi-?fi|wlan\d?|SSID|BSSID|supplicant|wpa_\w+|WifiStateMachine|WifiService|ClientModeImpl|WifiManager)\b")
_DISC = _rx(r"\bdisconnect(?:ed|ing|ion)?\b|STATE_DISCONNECTED|\bDISCONNECTED\b|\blink (?:loss|lost)\b")
_CONNECTED = _rx(r"\bconnected\b|\bSTATE_CONNECTED\b|\bconnection (?:established|complete)")
_CONNECTING = _rx(r"\bconnecting\b|\bconnect(?:ion)? (?:attempt|request)\b|STATE_CONNECTING")
_UNPAIR = _rx(r"\b(?:unpair(?:ed)?|unbond(?:ed)?|remove ?bond)\b")
_PAIRED = _rx(r"\b(?:paired|bonded|BOND_BONDED|pair(?:ing)? (?:success\w*|complete\w*))\b")
_PAIRING = _rx(r"\b(?:pairing|bonding|BOND_BONDING|pair(?:ing)? request)\b")
_SCAN = _rx(r"\b(?:scan(?:ning)?|discovery|inquiry|startDiscovery)\b")


def _connection(msg: str, label: str, target: str | None) -> str:
    wifi = label == "Wi-Fi"
    if re.search("connect", msg, re.I) and _FAIL.search(msg):
        return f"{label}: falha ao conectar" + (f" com {target}" if target else "")
    if _DISC.search(msg):
        return f"{label}: desconectou" + (f" de {target}" if target else "")
    if _CONNECTED.search(msg):
        return f"{label}: conectou" + ((" à rede " if wifi else " ao dispositivo ") + target if target else "")
    if _CONNECTING.search(msg):
        return f"{label}: tentando conectar" + (f" a {target}" if target else "")
    if _UNPAIR.search(msg):
        return f"{label}: pareamento removido" + (f" com {target}" if target else "")
    if "BOND_NONE" in msg:
        return f"{label}: sem pareamento (estado BOND_NONE)" + (f", {target}" if target else "")
    if _PAIRED.search(msg):
        return f"{label}: pareou" + (f" com {target}" if target else "")
    if _PAIRING.search(msg):
        return f"{label}: solicitação/processo de pareamento" + (f" com {target}" if target else "")
    if _SCAN.search(msg):
        return f"{label}: busca por {'redes' if wifi else 'dispositivos'} próximos"
    if re.search(r"\b(?:STATE_ON|turn(?:ed|ing)? on|enabled|powered on)\b", msg, re.I):
        return f"{label} ligado"
    if re.search(r"\b(?:STATE_OFF|turn(?:ed|ing)? off|disabled|powered off)\b", msg, re.I):
        return f"{label} desligado"
    return f"Evento de {label}" + (f" envolvendo {target}" if target else "")


def wifi_target(msg: str) -> str | None:
    s, b = _SSID.search(msg), _BSSID.search(msg)
    name = clip(_first(s[1], s[2]) or "", 40) if s else None
    bssid = b[1].upper() if b else None
    if name and bssid:
        return f'"{name}" (BSSID {bssid})'
    if name:
        return f'"{name}"'
    return f"BSSID {bssid}" if bssid else None


# regras
Handler = Callable[[re.Match[str], str, Context], str | None] | str
Gate = re.Pattern[str] | Callable[[str, Context], bool]


@dataclass(frozen=True, slots=True)
class RuleGroup:
    category: str
    gate: Gate
    rules: tuple[tuple[re.Pattern[str], Handler], ...]

    def admits(self, msg: str, ctx: Context) -> bool:
        if isinstance(self.gate, re.Pattern):
            return bool(self.gate.search(msg))
        return self.gate(msg, ctx)


def _start(word: str) -> bool:
    return bool(re.match(r"(?:on|start|begin|armed)", word, re.I))


def _route(m: re.Match[str], s: str, c: Context) -> str:
    d, eta = _DEST.search(s), _ETA.search(s)
    dest = f" para {clip(_first(d[1], d[2]) or '', 50)}" if d else ""
    return f"Rota definida no navegador{dest}" + (f" (previsão de chegada {eta[1]})" if eta else "") + _coord_text(s)


def _workout(m: re.Match[str], s: str, c: Context) -> str:
    k = m[1].lower()
    text = (
        "Início de treino"
        if k.startswith(("start", "begin"))
        else "Treino pausado"
        if k.startswith("paus")
        else "Treino retomado"
        if k.startswith("resum")
        else "Fim de treino"
    )
    kind = re.search(r"""\b(?:type|activity|tipo)\s*[=:]\s*"?([\w -]{2,30}?)"?(?=[,;|]|\s{2,}|$)""", s, re.I)
    return text + (f" ({kind[1].strip()})" if kind else "")


def _heart(m: re.Match[str], s: str, c: Context) -> str:
    v = re.search(r"(\d{2,3})\s*bpm|Heart\s*Rate\D{0,8}(\d{2,3})\b", s, re.I)
    return "Medição de batimentos cardíacos" + (f": {_first(v[1], v[2])} bpm" if v else "")


def _spo2(m: re.Match[str], s: str, c: Context) -> str:
    v = re.search(r"SpO2\D{0,8}(\d{2,3}(?:[.,]\d)?)", s, re.I)
    return "Medição de oxigenação do sangue (SpO2)" + (f": {v[1]}%" if v else "")


def _nfc_payment(m: re.Match[str], s: str, c: Context) -> str:
    v = re.search(r"\b(?:amount|valor|value)\s*[=:]\s*(\d+(?:[.,]\d{1,2})?\b|[^\s,;|]{1,20})", s, re.I)
    return "Pagamento por aproximação (NFC)" + (f", valor {v[1]}" if v else "") + _outcome(s)


def _pbap(m: re.Match[str], s: str, c: Context) -> str:
    n = re.search(r"(\d+)\s*(?:contacts|contatos|entries|vcards?)\b", s, re.I)
    t = target_of(s)
    return "Transferência da agenda de contatos via Bluetooth (PBAP)" + (f" de {t}" if t else "") + (f", {n[1]} contatos" if n else "") + _outcome(s)


def _sleep(m: re.Match[str], s: str, c: Context) -> str:
    k = m[1].lower()
    return "Início de sono detectado pelo relógio" if k.startswith(("start", "begin", "onset")) else "Fim de sono detectado pelo relógio"


def _upload(m: re.Match[str], s: str, c: Context) -> str:
    f = file_of(s)
    host = re.search(r"\b(?:to|host|server|dest)\s*[=:]?\s*([\w.-]+\.[a-z]{2,})\b", s, re.I)
    return "Envio (upload) de arquivo" + (f": {f}" if f else "") + (f" para {host[1]}" if host else "") + _outcome(s)


_VEHICLE = RuleGroup(
    "Veículo, drone e smartwatch",
    _rx(
        r"Ignition|\bDoors?\b|Remote ?command|Phonebook|\bPBAP\b|Contacts? sync|Calendar sync|Route ?SET|Arrived|TAKE ?OFF"
        r"|LANDING|Landed|Motors?\b|HOME ?point|Capture|Recording|\bRC\b|Workout|Heart ?Rate|\bbpm\b|SpO2|Steps?\b|\bNFC\b"
        r"|Session|\bRTH\b|Return.?to.?home|\bNFZ\b|(?:Samsung|Google|Apple|Garmin|Fitbit) ?(?:Pay|Wallet)|photo captured"
        r"|take ?photo|\bSleep\b|upload"
    ),
    (
        (
            _rx(r"\bIgnition\s*(?:[=:]\s*|turned\s+|switched\s+)?(ON|OFF|start(?:ed)?|stop(?:ped)?)\b"),
            lambda m, s, c: "Ignição ligada" if _start(m[1]) else "Ignição desligada",
        ),
        (
            _rx(r"\bRemote ?command\b\s*(?:[:=]\s*)?(?:\"([^\",;|\r\n]{1,40})\"|([^\",;|\r\n]{1,40}?)(?=[,;|]|\s{2,}|$))?"),
            lambda m, s, c: "Comando remoto recebido pelo veículo" + (f": {(m[1] or m[2]).strip()}" if (m[1] or m[2]) else "") + _outcome(s),
        ),
        (
            _rx(r"\bDoors?\s*(?:[=:]\s*)?(un)?lock(?:ed)?\b"),
            lambda m, s, c: ("Portas destravadas" if m[1] else "Portas travadas") + (" (por comando remoto)" if re.search("remote", s, re.I) else ""),
        ),
        (_rx(r"\bDoors?\s*(?:[=:]\s*)?(open(?:ed)?|clos(?:e|ed))\b"), lambda m, s, c: "Porta aberta" if m[1].lower().startswith("open") else "Porta fechada"),
        (_rx(r"\bPBAP\b"), _pbap),
        (
            _rx(r"\b(?:Phonebook|Contacts?)\s*sync"),
            lambda m, s, c: "Sincronização da agenda de contatos (Phonebook sync)" + (f" com {t}" if (t := target_of(s)) else "") + _outcome(s),
        ),
        (_rx(r"\bCalendar\s*sync"), lambda m, s, c: "Sincronização do calendário" + _outcome(s)),
        (_rx(r"\bRoute\s*SET\b"), _route),
        (_rx(r"\bArrived\b"), lambda m, s, c: "Chegada ao destino" + _coord_text(s)),
        (_rx(r"\bTAKE ?OFF\b"), lambda m, s, c: "Decolagem do drone" + _coord_text(s)),
        (_rx(r"\b(?:LANDING|Landed)\b"), lambda m, s, c: "Pouso do drone" + _coord_text(s)),
        (
            _rx(r"\bMotors?\s*(?:[=:]\s*)?(START(?:ED)?|ON|ARMED|STOP(?:PED)?|OFF|DISARMED)\b"),
            lambda m, s, c: "Motores ligados" if _start(m[1]) else "Motores desligados",
        ),
        (_rx(r"\bHOME ?point\b"), lambda m, s, c: "Ponto de retorno (HOME point) registrado" + _coord_text(s)),
        (_rx(r"\bRTH\b|Return.?to.?home"), "Retorno automático ao ponto de partida (RTH)"),
        (_rx(r"\bNFZ\b"), "Aviso de zona de voo restrita (NFZ)"),
        (_rx(r"\bRC\s*(dis)?connected\b"), lambda m, s, c: "Controle remoto desconectado" if m[1] else "Controle remoto conectado"),
        (
            _rx(r"\bCapture\s*(?:JPEG|JPG|photo|DNG|RAW|image)\b|\bphoto\s*captured\b|\btake\s*photo\b"),
            lambda m, s, c: "Captura de foto" + (f": {clip(f[1], 60)}" if (f := _FILE.search(s)) else ""),
        ),
        (
            _rx(r"\bRecording\s*(?:[=:]\s*)?(START(?:ED)?|BEGIN|STOP(?:PED)?|END(?:ED)?)\b"),
            lambda m, s, c: (
                ("Início" if _start(m[1]) else "Fim")
                + " de gravação de vídeo"
                + (" (câmera do drone)" if re.search(r"drone|dji|mavic|phantom|uav", c.device + c.path, re.I) else "")
            ),
        ),
        (_rx(r"\bupload(?:ed|ing)?\b"), _upload),
        (_rx(r"\bWorkout\s*(Start(?:ed)?|Begin|End(?:ed)?|Stop(?:ped)?|Finish(?:ed)?|Pause[d]?|Resume[d]?)\b"), _workout),
        (_rx(r"\bHeart\s*Rate\b|\bbpm\b"), _heart),
        (_rx(r"\bSpO2\b"), _spo2),
        (_rx(r"\bSteps?\s*[=:]?\s*(\d{1,6})\b"), lambda m, s, c: f"Contagem de passos: {m[1]}"),
        (_rx(r"\bSleep\s*(?:[=:]\s*)?(start(?:ed)?|begin|onset|end(?:ed)?|stop(?:ped)?|wake)\b"), _sleep),
        (
            _rx(
                r"\bNFC\b[^\r\n]{0,80}\b(?:pay(?:ment)?|transaction|HCE|purchase)\b|\b(?:payment|pagamento|transaction)\b[^\r\n]{0,80}\bNFC\b"
                r"|\b(?:Samsung|Google|Apple|Garmin|Fitbit)\s?(?:Pay|Wallet)\b[^\r\n]{0,80}\b(?:transaction|payment|paid|tap|purchase)\b"
            ),
            _nfc_payment,
        ),
        (_rx(r"\bNFC\b"), lambda m, s, c: _toggle(s, "NFC ligado", "NFC desligado", "Evento de NFC (aproximação)")),
        (_rx(r"\bSession\s*(START|BEGIN|STOP|END)\b"), lambda m, s, c: ("Início" if _start(m[1]) else "Fim") + f" de sessão ({m[0]})"),
    ),
)


_ACCOUNT = _rx(r"\b(?:User(?:name)?|Account)\s*[=:]\s*([^\s,;\[]+)")


def _mru(m: re.Match[str], s: str, label: str) -> str:
    value = file_of(s) or (clip(v[1], 80) if (v := _MRU_VALUE.search(s)) else None)
    return label + (f": {value}" if value else "")


_WINDOWS = RuleGroup(
    "Windows (RegRipper)",
    _rx(
        r"Last Login|Last Logon|Logon|Logoff|Pwd (?:Reset|Fail)|Login Count|NetworkList|DateLastConnected|DateCreated"
        r"|MountedDevices|USBSTOR|UserAssist|RecentDocs|TypedPaths|TypedURLs|RunMRU|OpenSave|LastVisited|DosDevices|Ven_"
    ),
    (
        (_rx(r"Pwd Fail"), "Senha incorreta digitada na conta do Windows"),
        (_rx(r"Pwd Reset"), "Senha da conta do Windows definida/redefinida"),
        (_rx(r"Login Count\s*[=:]\s*(\d+)"), lambda m, s, c: f"Total de logins registrados na conta do Windows: {m[1]}"),
        (_rx(r"(?:fail\w*|invalid)[^\r\n]{0,20}log[io]n|log[io]n[^\r\n]{0,20}fail"), "Falha de login no Windows"),
        (_rx(r"Last Login|Last Logon|\bLogon\b"), lambda m, s, c: "Login da conta no Windows" + (f" (usuário {u[1]})" if (u := _ACCOUNT.search(s)) else "")),
        (_rx(r"\bLogoff\b"), "Logoff (saída) da conta no Windows"),
        (_rx(r"DateLastConnected"), lambda m, s, c: "Última conexão registrada no perfil de rede Wi-Fi" + (f" {t}" if (t := wifi_target(s)) else "")),
        (_rx(r"DateCreated"), lambda m, s, c: "Criação do perfil de rede Wi-Fi" + (f" {t}" if (t := wifi_target(s)) else "")),
        (_rx(r"NetworkList"), lambda m, s, c: "Perfil de rede Wi-Fi registrado" + (f" {t}" if (t := wifi_target(s)) else "")),
        (
            _rx(r"USBSTOR|MountedDevices|DosDevices|Ven_\w"),
            lambda m, s, c: (
                "Dispositivo USB conectado/registrado"
                + (f" ({u[1].replace('_', ' ')} {u[2].replace('_', ' ')})" if (u := _USB.search(s)) else "")
                + (f" como unidade {d[1]}" if (d := _DRIVE.search(s)) else "")
            ),
        ),
        (_rx(r"UserAssist"), lambda m, s, c: "Execução/abertura de programa pelo usuário (UserAssist)" + (f": {f}" if (f := file_of(s)) else "")),
        (_rx(r"RecentDocs"), lambda m, s, c: "Abertura recente de arquivo pelo usuário (RecentDocs)" + (f": {f}" if (f := file_of(s)) else "")),
        (_rx(r"TypedPaths"), lambda m, s, c: _mru(m, s, "Caminho digitado pelo usuário no Explorer (TypedPaths)")),
        (_rx(r"TypedURLs"), lambda m, s, c: "URL digitada pelo usuário (TypedURLs)" + (f": {clip(u[0], 80)}" if (u := _URL.search(s)) else "")),
        (_rx(r"RunMRU"), lambda m, s, c: _mru(m, s, "Comando digitado na janela Executar (RunMRU)")),
        (
            _rx(r"OpenSave|LastVisited"),
            lambda m, s, c: "Arquivo aberto/salvo por janela de diálogo (OpenSave/LastVisited)" + (f": {f}" if (f := file_of(s)) else ""),
        ),
    ),
)


def _bio_kind(text: str, face: str, iris: str, finger: str) -> str:
    if re.search("face", text, re.I):
        return face
    return iris if re.search("iris", text, re.I) else finger


_BIOMETRY = RuleGroup(
    "Biometria e desbloqueio",
    _rx(r"finger|enroll|touch ?id|face ?id|passcode|keyguard|SCREEN_|WAKE_REASON|lock ?state|unlock|biometr|\bFP\b|fp_|iris|screen\s*(?:turned\s*)?(?:on|off)"),
    (
        (
            _rx(r"(?:finger(?:print)?|\bFP\b|biometr\w*|face|iris)[^\r\n]{0,80}?\benroll\w*|\benroll\w*\b[^\r\n]{0,80}?(?:finger|\bFP\b|face|iris)"),
            lambda m, s, c: (
                _bio_kind(m[0], "Cadastro de rosto (reconhecimento facial)", "Cadastro de íris", "Cadastro de nova digital") + _outcome(s) + _code(s)
            ),
        ),
        (_rx(r"\benroll\w*\b"), lambda m, s, c: "Cadastro biométrico (enroll)" + _outcome(s) + _code(s)),
        (
            _rx(r"(?:finger(?:print)?|\bFP\b|face|iris)[^\r\n]{0,80}?\b(?:remov\w*|delet\w*)\b|\b(?:remov\w*|delet\w*)\b[^\r\n]{0,80}?(?:finger|\bFP\b)"),
            lambda m, s, c: _bio_kind(m[0], "Remoção de rosto cadastrado", "Remoção de íris cadastrada", "Remoção de digital") + _outcome(s) + _code(s),
        ),
        (re.compile(r"WAKE_REASON_FINGERPRINT"), "Tela acordada pelo sensor de digital"),
        (re.compile(r"WAKE_REASON_POWER(?:_BUTTON)?\b"), "Tela acordada pelo botão liga/desliga"),
        (re.compile(r"WAKE_REASON_(\w+)"), lambda m, s, c: f"Tela acordada (motivo registrado: {m[1]})"),
        (_rx(r"\bTouch ?ID\b"), lambda m, s, c: "Uso do Touch ID (leitura de digital)" + app_suffix(s) + _outcome(s) + _code(s)),
        (_rx(r"\bFace ?ID\b"), lambda m, s, c: "Uso do Face ID (reconhecimento facial)" + app_suffix(s) + _outcome(s) + _code(s)),
        (
            _rx(
                r"(?:finger(?:print)?|\bFP\b|biometr\w*)[^\r\n]{0,80}?(?:auth\w*|verif\w*|identif\w*|match\w*|acquired|prompt)"
                r"|(?:auth\w*|verif\w*|identif\w*)[^\r\n]{0,80}?(?:finger|biometr)"
            ),
            lambda m, s, c: "Autenticação biométrica (digital)" + app_suffix(s) + _outcome(s) + _code(s),
        ),
        (
            _rx(r"(?:face|iris)[^\r\n]{0,40}?(?:auth\w*|unlock\w*|verif\w*)"),
            lambda m, s, c: "Autenticação por reconhecimento facial/íris" + app_suffix(s) + _outcome(s) + _code(s),
        ),
        (_rx(r"\bKEYGUARD_HIDDEN\b|keyguard\s*(?:hidden|dismissed|gone)"), "Tela desbloqueada (tela de bloqueio ocultada)"),
        (_rx(r"\bKEYGUARD_SHOWN\b|keyguard\s*(?:shown|showing|visible)"), "Tela de bloqueio exibida"),
        (_rx(r"\bSCREEN_NON_INTERACTIVE\b|screen\s*(?:turned\s*)?off\b"), "Tela desligada"),
        (_rx(r"\bSCREEN_INTERACTIVE\b|screen\s*(?:turned\s*)?on\b"), "Tela ligada"),
        (
            _rx(r"passcode[^\r\n]{0,40}?(?:fail\w*|incorrect|wrong|invalid|mismatch)|(?:fail\w*|incorrect|wrong|invalid)[^\r\n]{0,40}?passcode"),
            "Senha (código) do aparelho digitada incorretamente",
        ),
        (_rx(r"passcode\s*(?:entered|accepted|success\w*|verified|valid)"), "Senha (código) do aparelho digitada"),
        (_rx(r"unlocked by user|device unlocked|\bunlock(?:ed)?\b[^\r\n]{0,30}\b(?:device|screen|user)\b|SpringBoard[^\r\n]*unlock"), "Aparelho desbloqueado"),
        (_rx(r"lock ?state\s*[=:]?\s*([\w-]+)?"), lambda m, s, c: "Mudança no estado de bloqueio do aparelho" + (f" (estado: {m[1]})" if m[1] else "")),
        (_rx(r"\bpasscode\b"), lambda m, s, c: "Evento de senha (código) do aparelho" + _code(s)),
        (_rx(r"\bfinger(?:print)?\b|biometr"), lambda m, s, c: "Evento do sensor biométrico (digital)" + _code(s)),
    ),
)

_CRASH_PATH = _rx(r"CrashReports|\.ips$")


def _crash(m: re.Match[str], s: str, c: Context) -> str | None:
    bt = re.search(r"""bug_type["']?\s*[:=]\s*["']?(\w+)""", s, re.I)
    if not bt and not _CRASH_PATH.search(c.path):
        return None
    app = app_label(app_of(s))
    text = f"Relatório de falha/execução do app {app}" if app else "Relatório de falha/diagnóstico do sistema"
    return text + (f" (bug_type: {bt[1]})" if bt else "")


def _opened(m: re.Match[str], s: str, c: Context) -> str:
    app = app_label(app_of(s))
    return f"Abriu ou trouxe o app {app} para a tela" if app else "Abriu ou trouxe um app para a tela (nome do app não aparece na linha)"


def _call(m: re.Match[str], s: str, c: Context) -> str:
    phone = _PHONE.search(s)
    word = m[0].lower()
    kind = "Chamada recebida" if re.search("incoming|recebida", word) else "Chamada efetuada" if re.search("outgoing|efetuada", word) else "Chamada iniciada"
    return kind + (f": {phone[0]}" if phone else "")


_APPS_GATE = _rx(
    r"ACTIVITY_|MOVE_TO_|START\s+u\d|Launch|SpringBoard|FrontBoard|bundleID|bug_type|Posted pkg|Dismissed|USER_INTERACTION"
    r"|SHORTCUT_INVOCATION|PACKAGE_|package\s*(?:added|removed|replaced|installed|uninstalled)|install|action_(?:called_)?account"
    r"|action_set_password|SiriSearch|Search(?:ed)?\s*query|search_query|\bcall|chamada|playback|\bplay(?:ed|ing)\b|media"
)

_APPS = RuleGroup(
    "Aplicativos e uso",
    lambda s, c: bool(_APPS_GATE.search(s) or _CRASH_PATH.search(c.path)),
    (
        (_rx(r"\bbundleID\b|\bbug_type\b"), _crash),
        (
            re.compile(r"\bSTART\s+u\d+\s*\{[^}]*\bcmp="),
            lambda m, s, c: f"Sistema iniciou uma tela (atividade) do app {app_label(app_of(s)) or '(nome não aparece na linha)'}",
        ),
        (
            _rx(
                r"\b(?:ACTIVITY_RESUMED|MOVE_TO_FOREGROUND)\b|\bLaunch(?:ed)?\s*(?:pkg|app)\b|\bLaunching\b"
                r"|FrontBoard[^\r\n]*(?:launch|bootstrap)|SpringBoard[^\r\n]*(?:activat|launch|foreground)"
            ),
            _opened,
        ),
        (
            re.compile(r"\b(?:ACTIVITY_PAUSED|ACTIVITY_STOPPED|MOVE_TO_BACKGROUND)\b"),
            lambda m, s, c: f"App {app_label(app_of(s)) or '(nome não aparece na linha)'} saiu da tela (foi para segundo plano)",
        ),
        (_rx(r"\bPosted pkg\b|notification[^\r\n]{0,20}\bposted\b"), lambda m, s, c: "Notificação publicada" + app_suffix(s, " pelo app ")),
        (re.compile(r"\bDismissed\b"), lambda m, s, c: "Notificação/alerta dispensado (Dismissed)" + app_suffix(s, ", app ")),
        (re.compile(r"\bUSER_INTERACTION\b"), lambda m, s, c: "Interação do usuário" + app_suffix(s, " com o app ")),
        (re.compile(r"\bSHORTCUT_INVOCATION\b"), lambda m, s, c: "Atalho acionado" + app_suffix(s)),
        (_rx(r"\bPACKAGE_REPLACED\b|package\s*replaced"), lambda m, s, c: "Atualização de app" + app_suffix(s, ": ")),
        (
            _rx(r"\bPACKAGE_(?:FULLY_)?REMOVED\b|package\s*(?:removed|uninstalled)|\buninstall(?:ed)?\b"),
            lambda m, s, c: "Remoção (desinstalação) de app" + app_suffix(s, ": "),
        ),
        (
            _rx(r"\bPACKAGE_ADDED\b|package\s*(?:added|installed)|\binstalled\b[^\r\n]{0,30}\b(?:app|package|pkg)\b"),
            lambda m, s, c: "Instalação de app" + app_suffix(s, ": "),
        ),
        (_rx(r"action_(?:called_)?account_add"), lambda m, s, c: "Conta adicionada ao aparelho" + (f": {e[0]}" if (e := _EMAIL.search(s)) else "")),
        (_rx(r"action_(?:called_)?account_remove"), lambda m, s, c: "Conta removida do aparelho" + (f": {e[0]}" if (e := _EMAIL.search(s)) else "")),
        (_rx(r"action_set_password"), "Senha de bloqueio definida ou alterada"),
        (
            _rx(r"SiriSearch|Search(?:ed)?\s*query|search_query"),
            lambda m, s, c: "Pesquisa feita pelo usuário" + (f': "{clip(_first(q[1], q[2], q[3]) or "", 50)}"' if (q := _QUERY.search(s)) else ""),
        ),
        (_rx(r"\b(?:incoming|outgoing)\s+call\b|\bcall\s*(?:started|incoming|outgoing|answered)\b|chamada\s*(?:iniciada|recebida|efetuada)"), _call),
        (
            _rx(r"\bcall\s*(?:ended|disconnected)\b|chamada\s*encerrada"),
            lambda m, s, c: "Chamada encerrada" + (f" (duração registrada: {d[1]})" if (d := re.search(r"\bduration\s*[=:]\s*([\w:.]+)", s, re.I)) else ""),
        ),
        (_rx(r"\bcall_log\b|\bcall history\b"), lambda m, s, c: "Registro no histórico de chamadas" + (f": {p[0]}" if (p := _PHONE.search(s)) else "")),
        (_rx(r"\bplayback\b|\bmedia[^\r\n]{0,20}\bplay|\bplay(?:ed|ing)\b"), lambda m, s, c: "Reprodução de mídia (áudio/vídeo)" + app_suffix(s)),
    ),
)

_SECURITY = RuleGroup(
    "Contas e segurança",
    lambda s, c: bool(c.tags & Tag.SEGURANCA),
    (
        (
            _rx(r"\b(?:log ?in|sign ?in|signed in)\b"),
            lambda m, s, c: (
                ("Falha de login em conta" if _FAIL.search(s) else "Login (acesso) em conta")
                + app_suffix(s)
                + (f" ({e[0]})" if (e := _EMAIL.search(s)) else "")
            ),
        ),
        (_rx(r"\b(?:log ?out|logged out|sign ?out|signed out)\b"), lambda m, s, c: "Saída (logout) de conta" + app_suffix(s)),
        (_rx(r"password\s*(?:changed|reset|updated)|senha\s*alterada"), "Senha alterada/redefinida"),
    ),
)


def _hotspot(m: re.Match[str], s: str, c: Context) -> str:
    mac = mac_of(s)
    if re.search(r"client|station|\bsta\b", s, re.I) and _CONNECTED.search(s):
        return "Aparelho conectado ao ponto de acesso (hotspot)" + (f": MAC {mac}" if mac else "")
    if _DISC.search(s):
        return "Aparelho desconectado do ponto de acesso (hotspot)" + (f": MAC {mac}" if mac else "")
    return _toggle(s, "Ponto de acesso (hotspot) ligado", "Ponto de acesso (hotspot) desligado", "Evento de ponto de acesso (hotspot)")


def _netstats(m: re.Match[str], s: str, c: Context) -> str:
    r = re.search(r"\b(?:rx\w*|rb)\s*[=:]\s*(\d+)[^\r\n]*?\b(?:tx\w*|tb)\s*[=:]\s*(\d+)", s, re.I)
    return "Estatística de uso de dados de rede (netstats)" + app_suffix(s, ", app ") + (f" (recebidos {r[1]} B, enviados {r[2]} B)" if r else "")


_NETWORK = RuleGroup(
    "Rede e conexões",
    lambda s, c: bool(c.tags & Tag.REDE) or bool(re.search(r"USB|netstats|BD_ADDR|DHCP|VPN", s, re.I)),
    (
        (_rx(r"\bUSB\b[^\r\n]{0,40}?\b(?:un ?mount(?:ed)?|removed|detached|disconnected|ejected)\b"), "Dispositivo USB desconectado/desmontado"),
        (
            _rx(r"\bUSB\s*device\s*mounted\b|\bUSB\b[^\r\n]{0,40}?\b(?:mounted|attached|connected|inserted)\b"),
            lambda m, s, c: "Dispositivo USB conectado/montado" + (f': "{n}"' if (n := name_of(s)) else ""),
        ),
        (_rx(r"\bnetstats\b"), _netstats),
        (_rx(r"airdrop"), lambda m, s, c: "Evento de AirDrop (compartilhamento por proximidade)" + (f": {t}" if (t := target_of(s)) else "")),
        (_rx(r"hotspot|tether\w*|SoftAp"), _hotspot),
        (_rx(r"\blink\s*(?:loss|lost)\b"), lambda m, s, c: "Perda da conexão Bluetooth com o aparelho pareado" + (f" ({t})" if (t := target_of(s)) else "")),
        (_BT, lambda m, s, c: _connection(s, "Bluetooth", target_of(s))),
        (_WIFI, lambda m, s, c: _connection(s, "Wi-Fi", wifi_target(s))),
        (_rx(r"\bVPN\b"), lambda m, s, c: "VPN desconectada" if _DISC.search(s) else "VPN conectada" if _CONNECTED.search(s) else "Evento de VPN"),
        (_rx(r"\bDHCP\b[^\r\n]*?\b((?:\d{1,3}\.){3}\d{1,3})\b"), lambda m, s, c: f"Endereço IP obtido por DHCP: {m[1]}"),
        (_rx(r"\b(?:LTE|cellular|baseband|modem|RIL|telephony|carrier)\b"), "Evento da rede celular (modem/operadora)"),
    ),
)


def _sim(m: re.Match[str], s: str, c: Context) -> str:
    if re.search(r"\b(?:removed|absent)\b", s, re.I):
        return "Chip (SIM) removido ou ausente"
    if re.search(r"\binserted\b", s, re.I):
        return "Chip (SIM) inserido"
    st = re.search(r"\b(?:state|SIM_STATE)\s*[=:]?\s*([A-Z_]{3,})", s)
    return "Evento do chip (SIM)" + (f" (estado: {st[1]})" if st else "")


_SYSTEM = RuleGroup(
    "Sistema Android/iOS",
    _rx(
        r"BOOT|boot|shutdown|shutting|reboot|restart|power(?:ing)? off|factory|MASTER_CLEAR|wipe|erase all|airplane|\bSIM|ICCID"
        r"|TIME_SET|TIMEZONE|time ?zone|time changed|date changed|clock|\bOTA\b|update"
    ),
    (
        (
            _rx(r"\bSYSTEM_BOOT\b|\b(?:LOCKED_)?BOOT_COMPLETED\b|\bboot(?:ing)?\s*(?:completed?|finished)\b|\bBooting\b|\bsystem boot\b"),
            "Inicialização do sistema / adaptador",
        ),
        (_rx(r"factory ?reset|MASTER_CLEAR|wipe ?data|erase all content"), "Restauração de fábrica / apagamento de dados"),
        (_rx(r"\b(?:ACTION_REBOOT|reboot(?:ing|ed)?|restart(?:ing)? (?:system|device))\b"), "Reinício do sistema"),
        (_rx(r"\b(?:ACTION_SHUTDOWN|shutdown|shutting down|power(?:ing)? off)\b"), "Desligamento do sistema"),
        (_rx(r"airplane[_ ]?mode"), lambda m, s, c: _toggle(s, "Modo avião ligado", "Modo avião desligado", "Mudança no modo avião")),
        (_rx(r"\bSIM_STATE\w*|\bSIM card\b|\bICCID\b|\bsim(?:card)?\s*(?:removed|inserted|absent)\b"), _sim),
        (
            _rx(r"\b(?:TIME_SET|TIMEZONE_CHANGED|time ?zone (?:changed|set)|time changed|date changed|clock (?:changed|set))\b"),
            "Alteração da data/hora ou do fuso do aparelho",
        ),
        (_rx(r"\b(?:OTA|software update|system update|firmware update)\b"), "Atualização de sistema/firmware"),
    ),
)

_ENERGY = RuleGroup(
    "Bateria e energia",
    lambda s, c: bool(c.tags & Tag.ENERGIA) or bool(re.search(r"low battery|battery low", s, re.I)),
    (
        (_rx(r"Low battery|Battery\s*LOW|BATTERY_LOW"), lambda m, s, c: "Bateria fraca" + _pct(s)),
        (
            _rx(r"\b(?:unplugged|ACTION_POWER_DISCONNECTED|POWER_DISCONNECTED|charger (?:disconnected|removed)|discharging)\b"),
            lambda m, s, c: "Carregador desconectado" + (f", bateria{_pct(s)}" if _PCT.search(s) else ""),
        ),
        (
            _rx(r"\b(?:plugged|ACTION_POWER_CONNECTED|POWER_CONNECTED|charger connected|charging)\b"),
            lambda m, s, c: "Carregador conectado (carregando)" + (f", bateria{_pct(s)}" if _PCT.search(s) else ""),
        ),
        (
            _rx(r"\b(?:battery saver|power ?save|low power mode)\b"),
            lambda m, s, c: _toggle(s, "Modo de economia de bateria ligado", "Modo de economia de bateria desligado", "Evento do modo de economia de bateria"),
        ),
        (_rx(r"\b(?:battery|bateria|BAT%?|level)\D{0,12}?(\d{1,3})\s*%"), lambda m, s, c: f"Nível de bateria registrado: {m[1]}%"),
        (_rx(r"\bvolt\w*\D{0,8}(\d+(?:[.,]\d+)?)\s*V\b"), lambda m, s, c: f"Tensão elétrica registrada: {m[1]} V"),
    ),
)

_ERRORS = RuleGroup(
    "Erros e alertas",
    lambda s, c: bool(c.tags & Tag.ERRO),
    (
        (_rx(r"\bkernel panic\b|\bpanic\b"), "Travamento grave do sistema (kernel panic)"),
        (re.compile(r"\bANR\b"), lambda m, s, c: f"{'App/processo ' + w if (w := _who(s)) else 'Um app'} travou e não respondeu (ANR)"),
        (
            _rx(r"FATAL EXCEPTION|\bcrash(?:ed|ing)?\b|\bhas died\b|SIGSEGV|SIGABRT"),
            lambda m, s, c: "Falha (crash) " + (f"do app/processo {w}" if (w := _who(s)) else "de app/processo"),
        ),
        (_rx(r"\bexception\b"), lambda m, s, c: "Exceção (erro de programa) registrada" + (f" por {w}" if (w := _who(s)) else "")),
        (re.compile(r"<Fault>"), lambda m, s, c: "Falha grave (<Fault>) registrada" + (f" por {w}" if (w := _who(s)) else "")),
        (re.compile(r"<Error>|\bERROR\b|\bERR\b"), lambda m, s, c: "Erro registrado" + (f" por {w}" if (w := _who(s)) else "") + _code(s)),
        (re.compile(r"\bWARN(?:ING)?\b"), lambda m, s, c: "Aviso (alerta) registrado" + (f" por {w}" if (w := _who(s)) else "")),
        (_rx(r"\bfail(?:ed|ure)?\b|\bfault\b"), lambda m, s, c: "Falha registrada" + (f" por {w}" if (w := _who(s)) else "") + _code(s)),
    ),
)


def _geofence(m: re.Match[str], s: str, c: Context) -> str:
    if re.search(r"\b(?:enter(?:ed)?|entry)\b", s, re.I):
        text = "Entrada em área delimitada (geofence)"
    elif re.search(r"\b(?:exit(?:ed)?|left|leave)\b", s, re.I):
        text = "Saída de área delimitada (geofence)"
    else:
        text = "Evento de área delimitada (geofence)"
    return text + _coord_text(s)


def _position(m: re.Match[str], s: str, c: Context) -> str | None:
    pos = _COORD_A.search(s) or _COORD_B.search(s)
    return f"Posição registrada: {pos[1]}, {pos[2]}" if pos and coord_of(s) else None


_LOCATION = RuleGroup(
    "Localização",
    lambda s, c: bool(c.tags & Tag.LOCALIZACAO),
    (
        (_rx(r"geofence"), _geofence),
        (_rx(r"\b(?:GPS|GNSS)\b[^\r\n]{0,30}\b(?:lost|no fix)\b"), "Sinal de GPS perdido"),
        (_rx(r"\b(?:GPS|GNSS)\b[^\r\n]{0,30}\b(?:fix|lock(?:ed)?)\b"), lambda m, s, c: "Sinal de GPS obtido" + _coord_text(s)),
        (
            _rx(r"location[^\r\n]{0,40}\b(?:request\w*|access\w*|update\w*)\b"),
            lambda m, s, c: "Solicitação/atualização de localização" + app_suffix(s, " pelo app ") + _coord_text(s),
        ),
        (re.compile(r"(?s)."), _position),
    ),
)

_MEDIA = RuleGroup(
    "Mídia e arquivos",
    lambda s, c: bool(c.tags & Tag.MIDIA),
    (
        (
            _rx(r"\bdownload(?:ed)?\b[^\r\n]{0,40}\b(?:complete\w*|finished|success\w*)\b"),
            lambda m, s, c: "Download concluído" + (f": {f}" if (f := file_of(s)) else ""),
        ),
        (_rx(r"\bdownload"), lambda m, s, c: "Evento de download" + (f": {f}" if (f := file_of(s)) else "")),
        (_rx(r"MediaScanner|media ?scan"), "Indexação de arquivos de mídia (MediaScanner)"),
        (
            _rx(r"\bSD ?CARD\b[^\r\n]{0,30}\b(un ?mount\w*|removed|eject\w*|mount\w*|inserted)\b"),
            lambda m, s, c: "Cartão de memória removido/desmontado" if re.match(r"un|removed|eject", m[1], re.I) else "Cartão de memória montado",
        ),
        (_rx(r"\b(?:saved|created|written|new file|added)\b"), lambda m, s, c: f"Arquivo salvo/criado: {clip(f[1], 60)}" if (f := _FILE.search(s)) else None),
    ),
)

GROUPS: tuple[RuleGroup, ...] = (
    _VEHICLE,
    _WINDOWS,
    _BIOMETRY,
    _APPS,
    _SECURITY,
    _NETWORK,
    _SYSTEM,
    _ENERGY,
    _ERRORS,
    _LOCATION,
    _MEDIA,
)
CATEGORIES: tuple[str, ...] = (*(g.category for g in GROUPS), UNTRANSLATED_CATEGORY)


def translate(msg: str, tags: int = 0, device: str = "", path: str = "") -> Translation:
    ctx = Context(tags, device, path)
    for group in GROUPS:
        if not group.admits(msg, ctx):
            continue
        for pattern, handler in group.rules:
            m = pattern.search(msg)
            if not m:
                continue
            text = handler if isinstance(handler, str) else handler(m, msg, ctx)
            if text:
                if "<private>" in msg:
                    text += _PRIVATE_SUFFIX
                return Translation(text, group.category, False)
    if "<private>" in msg:
        return Translation(PRIVATE_ONLY, "Sistema Android/iOS", True)
    names = tag_names(tags)
    return Translation(FALLBACK + (f" (marcador: {', '.join(names)})" if names else ""), UNTRANSLATED_CATEGORY, True)
