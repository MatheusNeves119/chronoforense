"""Android: dumpsys (fingerprint, alarm/nowRTC, bluetooth_manager, usagestats, netstats, wifi,
time_detector) e logcat."""

from __future__ import annotations

import json
import re

from ..core.timestamps import ElapsedAnchor, iso_utc, parse_android_duration, parse_hms_duration, parse_timestamp
from ..core.translator import app_label, app_of
from ..models import Alert, AlertLevel, Fact, ParsedTime, Record, TimeSource
from .base import MAX_SCAN, ParseOutput, Parser, SourceText, message, register

_SECTION = re.compile(r"DUMP OF SERVICE (?:CRITICAL )?([\w.\-]+)")
_DUMPSTATE = re.compile(r"^\s*== dumpstate:")
_PRINTS = re.compile(r'\{\s*"prints"\s*:')
_SINCE_ENABLED = re.compile(r"time since enabled\s*:\s*([\d:.]+(?:\s*days?,?\s*[\d:.]+)?)", re.I)
_TOGGLED = re.compile(r"\b(Enabled|Disabled)\s+by\s+([\w.]+)", re.I)
_REL_WHEN = re.compile(r"\b(?:whenElapsed|origWhen|when)\s*=\s*([+-](?:\d+d)?(?:\d+h)?(?:\d+m)?(?:\d+s)?(?:\d+ms)?)(?![\w:])")
_ALARM_HEAD = re.compile(r"^\s*(?:RTC|RTC_WAKEUP|ELAPSED|ELAPSED_WAKEUP)\s+#\d+:\s*Alarm\{")
_NET_IDENT = re.compile(r"ident=\[(.*?)\]\s*uid=(-?\d+)")
_NET_ID = re.compile(r'networkId="([^"]+)"|type=(\w+)')
_NET_BUCKET = re.compile(r"\bst=(\d{10})\s+rb=(\d+)\s+rp=\d+\s+tb=(\d+)")


@register
class AndroidParser(Parser):
    name = "android"
    label = "Android (dumpsys / logcat)"
    device_kind = "android"
    content_hints = re.compile(
        r"DUMP OF SERVICE|nowRTC=|Current Alarm Manager|usagestats|NetworkStats|mWifiInfo|time_detector|FingerprintService"
        r"|BluetoothManagerService|bluetooth_manager|ActivityManager|beginning of (?:main|system)|ACTIVITY_RESUMED"
        r"|WAKE_REASON|KEYGUARD|\s[VDIWEF]\s+[\w.$-]+\s*:",
        re.I,
    )
    path_hints = re.compile(r"dumpsys|logcat|bugreport|dumpstate|android", re.I)

    def begin(self, src: SourceText, out: ParseOutput) -> None:
        self.anchor = ElapsedAnchor.find(src.text)
        self.section = ""
        self.alarm_owner: str | None = None
        self.net_label = ""
        if self.anchor:
            out.facts.append(Fact("Relógio de referência (nowRTC)", iso_utc(self.anchor.rtc_ms)))
            out.facts.append(Fact("Boot estimado (nowRTC − nowELAPSED)", iso_utc(self.anchor.boot_ms)))

    def line(self, no: int, line: str, out: ParseOutput) -> Record | None:
        if "nowRTC=" in line:
            return None
        if _DUMPSTATE.match(line):
            parsed = parse_timestamp(line)
            if parsed is None:
                return None
            return Record(
                no,
                message(line),
                parsed,
                translation="Geração do relatório de diagnóstico (dumpstate): momento da coleta",
                category="Sistema Android/iOS",
                is_user=False,
            )
        if m := _SECTION.search(line):
            self.section = m[1].lower()
            return None

        if _PRINTS.search(line):
            self._fingerprint_stats(line, out)
            return None

        if m := _NET_IDENT.search(line):
            ident = " ".join(filter(None, (g1 or g2 for g1, g2 in _NET_ID.findall(m[1]))))
            self.net_label = f"uid {m[2]}" + (f", rede {ident}" if ident else "")
            return None
        if m := _NET_BUCKET.search(line):
            t = ParsedTime(TimeSource.UNIX, utc_ms=int(m[1]) * 1000)
            return Record(
                no,
                message(line),
                t,
                translation=f"Uso de dados de rede (netstats, {self.net_label or 'sem identificação'}): "
                f"recebidos {m[2]} B, enviados {m[3]} B no intervalo iniciado neste horário",
                category="Rede e conexões",
            )

        if self.anchor and (m := _SINCE_ENABLED.search(line)):
            dur = parse_hms_duration(m[1])
            if dur is not None:
                t = ParsedTime(TimeSource.ANCHORED, utc_ms=self.anchor.rtc_ms - dur)
                return Record(
                    no,
                    message(line),
                    t,
                    translation="Bluetooth ativado (instante calculado: horário da coleta − tempo desde a ativação)",
                    category="Rede e conexões",
                )

        if _ALARM_HEAD.search(line):
            self.alarm_owner = app_of(line)
            return None

        record = super().line(no, line, out)
        if record is not None:
            if "bluetooth" in self.section and (m := _TOGGLED.search(line)):
                verb = "ligado" if m[1].lower() == "enabled" else "desligado"
                record.translation = f"Bluetooth {verb} por {app_label(m[2]) or m[2]}"
                record.category = "Rede e conexões"
            return record

        if self.anchor and (m := _REL_WHEN.search(line[:MAX_SCAN])):
            delta = parse_android_duration(m[1])
            if delta is not None:
                owner = app_label(self.alarm_owner)
                t = ParsedTime(TimeSource.ANCHORED, utc_ms=self.anchor.from_relative(delta))
                return Record(
                    no,
                    message(line),
                    t,
                    translation=f"Alarme agendado{' pelo app ' + owner if owner else ''}, disparo previsto (relativo a nowRTC)",
                    category="Aplicativos e uso",
                    is_user=False,
                )
        return None

    def _fingerprint_stats(self, line: str, out: ParseOutput) -> None:
        try:
            data = json.loads(line[line.index("{") :])
        except (ValueError, json.JSONDecodeError):
            out.alerts.append(Alert(AlertLevel.INFO, "fingerprint_json", "Estatística de digitais ilegível no dumpsys."))
            return
        for entry in data.get("prints", []):
            uid = entry.get("id", "?")
            out.facts.append(Fact(f"Digitais cadastradas (usuário {uid})", str(entry.get("count", "?"))))
            for key, label in (
                ("accept", "aceitas"),
                ("reject", "rejeitadas"),
                ("lockout", "bloqueios temporários"),
                ("permanentLockout", "bloqueios permanentes"),
            ):
                if key in entry:
                    out.facts.append(Fact(f"Leituras de digital {label} (usuário {uid})", str(entry[key])))
