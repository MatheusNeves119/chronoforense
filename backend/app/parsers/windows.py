"""Saídas em texto do RegRipper: networklist, mountdev, usbstor, samparse, winver, timezone e
plugins de atividade do usuário (userassist, recentdocs, typedpaths, typedurls, runmru).

Os valores DateCreated/DateLastConnected do NetworkList são SYSTEMTIME em horário local do
sistema (sem fuso): ficam como horário de parede e são convertidos com o fuso do dispositivo,
detectado pelo plugin ``timezone`` quando presente.
"""

from __future__ import annotations

import re

from ..config import WINDOWS_TZ_TO_IANA
from ..core.timestamps import parse_timestamp
from ..models import Alert, AlertLevel, Fact, ParsedTime, Record
from .base import MAX_SCAN, ParseOutput, Parser, SourceText, message, register

PLUGINS = ("networklist", "mountdev2", "mountdev", "usbstor", "samparse", "winver", "timezone", "userassist", "recentdocs", "typedpaths", "typedurls", "runmru")
_PLUGIN_HEADER = re.compile(rf"^\s*(?:Launching\s+)?({'|'.join(PLUGINS)})\b(?:\s+v\.?\s*[\d.]+)?", re.I)
_FIELD = re.compile(r"^\s*([A-Za-z][\w /]*?)\s*(?::|=|->)\s*(.*?)\s*$")
_USB_HEAD = re.compile(r"^\s*(?:Disk|CdRom)&Ven_([^&]*)&Prod_([^&\[]*)(?:&Rev_[^\s\[]*)?\s*(?:\[(.+?)\])?\s*$", re.I)
_USB_SN = re.compile(r"^\s*S/N:\s*(\S+?)(?:&\d)?\s*(?:\[(.+?)\])?\s*$", re.I)
_SAM_USER = re.compile(r"^\s*Username\s*:\s*(.+?)\s*(?:\[(\d+)\])?\s*$", re.I)
_DIRTY = re.compile(r"\bdirty\b|transaction log|\.LOG[12]\b", re.I)
_NEVER = re.compile(r"^\s*(?:never|0|n/?a|-)\s*$", re.I)
_MRU_PREFIX = re.compile(r"^(?:\d+\s*=\s*|[a-z]\s{2,})", re.I)
_LASTWRITE = re.compile(r"^\s*(?:Key\s+)?LastWrite(?:\s+time)?\s*(?::|=|->)?\s*(\S.*?)\s*$", re.I)
_LEADING_TS = re.compile(
    r"^\s*(?:LastWrite(?:\s+Time)?\s*:?\s*)?(?:\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}(?:\.\d+)?Z?"
    r"|(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)\s+\w{3}\s+\d{1,2}\s+\d{2}:\d{2}:\d{2}\s+\d{4}(?:\s*Z)?)\s*[-|:]?\s*",
    re.I,
)

_SAM_EVENTS = {
    "last login date": ("Login da conta '{u}' no Windows (último registrado)", True),
    "pwd reset date": ("Senha da conta '{u}' definida/redefinida", False),
    "pwd fail date": ("Senha incorreta digitada na conta '{u}' (última falha registrada)", True),
    "account created": ("Conta '{u}' criada no Windows", False),
    "account expires": ("Expiração configurada para a conta '{u}'", False),
}
_USB_EVENTS = {
    "first installdate": "Dispositivo USB {d} instalado pela primeira vez no sistema",
    "installdate": "Dispositivo USB {d} instalado (registro de driver)",
    "last arrival": "Dispositivo USB {d} conectado (última chegada registrada)",
    "last removal": "Dispositivo USB {d} removido (última remoção registrada)",
}
_ACTIVITY = {
    "userassist": "Execução/abertura de programa pelo usuário (UserAssist)",
    "recentdocs": "Abertura recente de arquivo pelo usuário (RecentDocs)",
    "typedpaths": "Caminho digitado pelo usuário no Explorer (TypedPaths)",
    "typedurls": "URL digitada pelo usuário (TypedURLs)",
    "runmru": "Comando digitado na janela Executar (RunMRU)",
}
_CATEGORY = "Windows (RegRipper)"


@register
class WindowsRegRipperParser(Parser):
    name = "windows"
    label = "Windows (saída do RegRipper)"
    device_kind = "windows"

    @classmethod
    def detect(cls, path: str, head: str) -> float:
        score = 0.0
        if any(_PLUGIN_HEADER.match(line) for line in head.splitlines()[:40]):
            score += 0.7
        if re.search(r"regripper|rip[_-]|" + "|".join(PLUGINS), path, re.I):
            score += 0.3
        if re.search(r"Key LastWrite|LastWrite Time|DateLastConnected|USBSTOR|Username\s*:", head, re.I):
            score += 0.2
        return min(score, 1.0)

    def begin(self, src: SourceText, out: ParseOutput) -> None:
        self.plugin = next((p for p in PLUGINS if p in src.name.lower()), "")
        self.profile = ""
        self.user = ""
        self.usb = ""
        self.pending: ParsedTime | None = None
        if _DIRTY.search(src.text[:20000]):
            out.alerts.append(
                Alert(
                    AlertLevel.AVISO,
                    "hive_suja",
                    "A saída do RegRipper menciona hive 'suja'/logs de transação: confirme se .LOG1/.LOG2 foram aplicados.",
                    src.path,
                )
            )

    def line(self, no: int, line: str, out: ParseOutput) -> Record | None:
        if m := _PLUGIN_HEADER.match(line):
            self.plugin = m[1].lower().rstrip("2")
            return None
        handler = getattr(self, f"_{self.plugin}", None)
        if handler is not None:
            return handler(no, line, out)
        return super().line(no, line, out)

    def _record(self, no: int, line: str, value: str, translation: str, user: bool = False) -> Record | None:
        if _NEVER.match(value):
            return None
        parsed = parse_timestamp(value[:MAX_SCAN])
        if parsed is None:
            return None
        return Record(no, message(line), parsed, translation=translation, category=_CATEGORY, is_user=user)

    def _networklist(self, no: int, line: str, out: ParseOutput) -> Record | None:
        stripped = line.strip()
        if stripped and not line[:1].isspace() and not stripped.startswith(("-", "(", "Network", "Launching")) and ":" not in stripped:
            self.profile = stripped
            return None
        m = _FIELD.match(line)
        if not m:
            return None
        key, value = m[1].strip().lower(), m[2]
        p = f"'{self.profile}'" if self.profile else "(nome não informado)"
        if key == "datelastconnected":
            return self._record(no, line, value, f"Perfil de rede {p}: última conexão registrada (horário local do sistema)")
        if key == "datecreated":
            return self._record(no, line, value, f"Perfil de rede {p}: criação do perfil (horário local do sistema)")
        if key == "key lastwrite":
            return self._record(no, line, value, f"Perfil de rede {p}: última alteração da chave no registro")
        if key in ("defaultgatewaymac", "type", "dnssuffix", "firstnetwork"):
            out.facts.append(Fact(f"Rede {p}: {m[1].strip()}", value))
        return None

    def _usbstor(self, no: int, line: str, out: ParseOutput) -> Record | None:
        if m := _USB_HEAD.match(line):
            self.usb = f"{m[1].replace('_', ' ')} {m[2].replace('_', ' ')}".strip()
            return self._record(no, line, m[3], f"Dispositivo USB {self.usb}: última alteração da chave USBSTOR") if m[3] else None
        if m := _USB_SN.match(line):
            out.facts.append(Fact(f"USB {self.usb}: número de série", m[1]))
            return self._record(no, line, m[2], f"Dispositivo USB {self.usb} (S/N {m[1]}) registrado") if m[2] else None
        m = _FIELD.match(line)
        if not m:
            return None
        key, value = m[1].strip().lower(), m[2]
        if key in _USB_EVENTS:
            return self._record(no, line, value, _USB_EVENTS[key].format(d=self.usb or "(sem descrição)"), user=key == "last arrival")
        if key == "friendlyname":
            out.facts.append(Fact(f"USB {self.usb}: FriendlyName", value))
        return None

    def _mountdev(self, no: int, line: str, out: ParseOutput) -> Record | None:
        if m := re.search(r"\\DosDevices\\([A-Z]:)", line, re.I):
            out.facts.append(Fact("Ponto de montagem registrado", f"{m[1]}: {line.strip()[:200]}"))
            return None
        if "USBSTOR" in line.upper():
            out.facts.append(Fact("Volume USB em MountedDevices", line.strip()[:300]))
            return None
        if m := _LASTWRITE.match(line):
            return self._record(no, line, m[1], "Chave MountedDevices alterada (volume montado/registrado)")
        return None

    def _samparse(self, no: int, line: str, out: ParseOutput) -> Record | None:
        if m := _SAM_USER.match(line):
            self.user = m[1] + (f" (RID {m[2]})" if m[2] else "")
            out.facts.append(Fact("Conta local do Windows", self.user))
            return None
        m = _FIELD.match(line)
        if not m:
            return None
        key, value = m[1].strip().lower(), m[2]
        if key in _SAM_EVENTS:
            text, user = _SAM_EVENTS[key]
            return self._record(no, line, value, text.format(u=self.user or "?"), user=user)
        if key in ("login count", "full name", "comment"):
            out.facts.append(Fact(f"Conta {self.user or '?'}: {m[1].strip()}", value))
        return None

    def _winver(self, no: int, line: str, out: ParseOutput) -> Record | None:
        m = _FIELD.match(line) or re.match(r"^\s*(\w+)\s{2,}(.+?)\s*$", line)
        if not m:
            return None
        key, value = m[1].strip(), m[2]
        if key.lower() in ("installdate", "installtime"):
            return self._record(no, line, value, "Instalação do Windows (data registrada em InstallDate)")
        if key.lower() in (
            "productname",
            "currentversion",
            "currentbuild",
            "currentbuildnumber",
            "displayversion",
            "releaseid",
            "editionid",
            "registeredowner",
            "buildlab",
        ):
            out.facts.append(Fact(f"Windows: {key}", value))
        return None

    def _timezone(self, no: int, line: str, out: ParseOutput) -> Record | None:
        if lw := _LASTWRITE.match(line):
            return self._record(no, line, lw[1], "Chave de fuso horário do Windows alterada")
        m = _FIELD.match(line)
        if not m:
            return None
        key, value = m[1].strip(), m[2]
        if key.lower() in ("timezonekeyname", "standardname", "activetimebias", "bias", "daylightname"):
            out.facts.append(Fact(f"Fuso do Windows: {key}", value))
        if key.lower() in ("timezonekeyname", "standardname") and value in WINDOWS_TZ_TO_IANA and not out.timezone:
            out.timezone = WINDOWS_TZ_TO_IANA[value]
            out.alerts.append(Alert(AlertLevel.INFO, "fuso_dispositivo", f"Fuso do Windows '{value}' mapeado para {out.timezone}."))
        return None

    def _activity(self, no: int, line: str, out: ParseOutput) -> Record | None:
        """Aceita "data  valor" na mesma linha ou o formato do RegRipper com a data numa linha e o
        valor na seguinte. Nesse caso a data só é atribuída ao primeiro valor (o mais recente da lista),
        pois os demais itens da MRU não têm horário próprio."""
        label = _ACTIVITY[self.plugin]
        parsed = parse_timestamp(line[:MAX_SCAN])
        if parsed is None:
            pending, self.pending = self.pending, None
            value = _MRU_PREFIX.sub("", line.strip())
            if pending is None or not value or not line[:1].isspace():
                return None
            note = "" if self.plugin == "userassist" else " (horário = LastWrite da chave, válido só para o item mais recente)"
            return Record(no, message(line), pending, translation=f"{label}: {value[:120]}{note}", category=_CATEGORY, is_user=True)
        value = _LEADING_TS.sub("", line).strip()
        if not value or value.lower().startswith("lastwrite"):
            self.pending = parsed
            return None
        self.pending = None
        return Record(no, message(line), parsed, translation=f"{label}: {value[:120]}", category=_CATEGORY, is_user=True)

    _userassist = _recentdocs = _typedpaths = _typedurls = _runmru = _activity
