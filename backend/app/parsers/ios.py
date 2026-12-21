"""iOS: idevicesyslog, ideviceinfo, ideviceinstaller e relatórios CrashReports/*.ips (JSON)."""

from __future__ import annotations

import json
import re

from ..core.timestamps import is_valid_tz, parse_timestamp
from ..core.translator import app_label
from ..models import Alert, AlertLevel, Fact, Record
from .base import ParseOutput, Parser, SourceText, message, register

_INFO_LINE = re.compile(r"^([A-Za-z][\w]{2,60}):\s?(.*)$")
_INSTALLER_LINE = re.compile(r'^([A-Za-z][\w-]*(?:\.[\w-]+)+),\s*"([^"]*)",\s*"([^"]*)"')
_SYSLOG_LEVEL = re.compile(r"<(?:Notice|Error|Fault|Default|Info|Debug|Warning)>")

INFO_LABELS = {
    "DeviceName": "Nome do aparelho",
    "ProductType": "Modelo (ProductType)",
    "ProductVersion": "Versão do iOS",
    "BuildVersion": "Build do iOS",
    "SerialNumber": "Número de série",
    "UniqueDeviceID": "UDID",
    "InternationalMobileEquipmentIdentity": "IMEI",
    "InternationalMobileEquipmentIdentity2": "IMEI (2º slot)",
    "PhoneNumber": "Número de telefone",
    "WiFiAddress": "MAC Wi-Fi",
    "BluetoothAddress": "MAC Bluetooth",
    "TimeZone": "Fuso horário configurado",
    "ActivationState": "Estado de ativação",
}


@register
class IOSParser(Parser):
    name = "ios"
    label = "iOS (libimobiledevice / CrashReports)"
    device_kind = "ios"

    @classmethod
    def detect(cls, path: str, head: str) -> float:
        lower = path.lower()
        if lower.endswith(".ips"):
            return 1.0
        if "UniqueDeviceID:" in head or ("ProductType:" in head and "ProductVersion:" in head):
            return 0.95
        if head.lstrip().startswith("CFBundleIdentifier") or len(_INSTALLER_LINE.findall(head)) >= 2:
            return 0.9
        levels = len(_SYSLOG_LEVEL.findall(head))
        score = min(0.8, levels * 0.08)
        if re.search(r"idevicesyslog|iphone|ios", lower):
            score += 0.2
        return score

    def parse(self, src: SourceText) -> ParseOutput:
        head = src.text[:4096]
        if src.path.lower().endswith(".ips"):
            return self._ips(src)
        if "UniqueDeviceID:" in head or ("ProductType:" in head and "ProductVersion:" in head):
            return self._info(src)
        if head.lstrip().startswith("CFBundleIdentifier") or len(_INSTALLER_LINE.findall(head)) >= 2:
            return self._installer(src)
        out = super().parse(src)
        hidden = src.text.count("<private>")
        if hidden:
            out.facts.append(Fact("Campos <private> no syslog", str(hidden)))
            out.alerts.append(
                Alert(
                    AlertLevel.INFO,
                    "ios_private",
                    f"{hidden} campo(s) <private> ocultados pelo iOS na coleta lógica: o conteúdo original não é recuperável por esse método de extração.",
                    src.path,
                )
            )
        return out

    def _ips(self, src: SourceText) -> ParseOutput:
        out = ParseOutput()
        first, _, rest = src.text.partition("\n")
        try:
            header = json.loads(first)
        except json.JSONDecodeError:
            return super().parse(src)
        try:
            body = json.loads(rest) if rest.strip() else {}
        except json.JSONDecodeError:
            body = {}
        when = parse_timestamp(str(header.get("timestamp") or body.get("captureTime") or ""))
        bundle = header.get("bundleID") or body.get("bundleInfo", {}).get("CFBundleIdentifier")
        app = app_label(bundle) or header.get("app_name") or header.get("name")
        bug = header.get("bug_type")
        exc = body.get("exception") or {}
        detail = ""
        if exc.get("type"):
            detail = f", exceção {exc['type']}" + (f" ({exc['signal']})" if exc.get("signal") else "")
        translation = (
            (f"Relatório de falha/execução do app {app}" if app else "Relatório de falha/diagnóstico do iOS") + (f" (bug_type: {bug})" if bug else "") + detail
        )
        if when is not None:
            out.records.append(Record(0, message(first), when, translation=translation, category="Aplicativos e uso", is_user=False))
        else:
            out.alerts.append(Alert(AlertLevel.AVISO, "ips_sem_data", "Relatório .ips sem campo timestamp legível.", src.path))
        for key, label in (
            ("os_version", "Versão do iOS (relatório .ips)"),
            ("incident_id", "ID do incidente (.ips)"),
            ("app_version", "Versão do app (.ips)"),
        ):
            if header.get(key):
                out.facts.append(Fact(label, str(header[key])))
        return out

    def _info(self, src: SourceText) -> ParseOutput:
        out = ParseOutput()
        for line in src.lines:
            m = _INFO_LINE.match(line.strip())
            if not m or not m[2] or len(m[2]) > 200:
                continue
            key, value = m[1], m[2].strip()
            out.facts.append(Fact(f"{INFO_LABELS[key]} ({key})" if key in INFO_LABELS else key, value))
            if key == "TimeZone" and is_valid_tz(value):
                out.timezone = value
        if out.timezone:
            out.alerts.append(Alert(AlertLevel.INFO, "fuso_dispositivo", f"Fuso do aparelho lido do ideviceinfo: {out.timezone}.", src.path))
        return out

    def _installer(self, src: SourceText) -> ParseOutput:
        out = ParseOutput()
        for line in src.lines:
            m = _INSTALLER_LINE.match(line.strip())
            if m:
                out.facts.append(Fact("App instalado", f"{m[3] or m[1]} ({m[1]}) v{m[2]}"))
        out.facts.append(Fact("Total de apps listados (ideviceinstaller)", str(sum(f.key == "App instalado" for f in out.facts))))
        return out
