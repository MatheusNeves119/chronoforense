"""Extração e normalização temporal.

Todo instante é guardado em milissegundos desde 1970-01-01 UTC. Horários sem fuso no log
são mantidos também como "horário de parede" (``wall_ms``) para poderem ser reinterpretados
quando o fuso de origem do dispositivo/caso for alterado. A conversão usa ``zoneinfo`` com a
base ``tzdata``, que respeita as regras históricas (ex.: horário de verão brasileiro até 2019).
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from ..models import ParsedTime, TimeSource

EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
NAIVE_EPOCH = datetime(1970, 1, 1)
FILETIME_EPOCH_MS = 11_644_473_600_000
MAC_EPOCH_S = 978_307_200
MIN_YEAR, MAX_YEAR = 1990, 2040
MS = timedelta(milliseconds=1)

MONTHS = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}
_MON = "Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec"


@lru_cache(maxsize=64)
def zone(tz: str) -> ZoneInfo:
    return ZoneInfo(tz)


def is_valid_tz(tz: str) -> bool:
    try:
        zone(tz)
    except (ZoneInfoNotFoundError, ValueError):
        return False
    return True


def ms_from_parts(y: int, mo: int, d: int, h: int = 0, mi: int = 0, s: int = 0, ms: int = 0) -> int | None:
    try:
        dt = datetime(y, mo, d, h, mi, s, ms * 1000, tzinfo=UTC)
    except ValueError:
        return None
    return (dt - EPOCH) // MS


def year_of(ms: int) -> int:
    return (EPOCH + timedelta(milliseconds=ms)).year


def year_ok(y: int) -> bool:
    return MIN_YEAR <= y <= MAX_YEAR


def filetime_to_ms(value: int) -> int:
    return value // 10_000 - FILETIME_EPOCH_MS


def mac_absolute_to_ms(seconds: float) -> int:
    return round((seconds + MAC_EPOCH_S) * 1000)


def unix_to_ms(value: float) -> int:
    """Aceita segundos ou milissegundos (decide pela magnitude)."""
    return int(value) if value >= 1e11 else round(value * 1000)


def wall_to_utc_ms(wall_ms: int, tz: str) -> int:
    """Horário de parede em ``tz`` -> instante UTC. Em horários ambíguos (fim do horário de verão)
    usa a primeira ocorrência (fold=0), como o padrão do ``zoneinfo``."""
    if tz == "UTC":
        return wall_ms
    local = (NAIVE_EPOCH + timedelta(milliseconds=wall_ms)).replace(tzinfo=zone(tz))
    return (local - EPOCH) // MS


def to_local(utc_ms: int, tz: str) -> datetime:
    return (EPOCH + timedelta(milliseconds=utc_ms)).astimezone(zone(tz))


def format_local(utc_ms: int, tz: str, millis: bool = True) -> str:
    dt = to_local(utc_ms, tz)
    base = dt.strftime("%Y-%m-%d %H:%M:%S")
    return f"{base}.{dt.microsecond // 1000:03d}" if millis else base


def offset_label(utc_ms: int, tz: str) -> str:
    off = to_local(utc_ms, tz).utcoffset() or timedelta(0)
    minutes = int(off.total_seconds() // 60)
    sign = "−" if minutes < 0 else "+"
    minutes = abs(minutes)
    return f"UTC{sign}{minutes // 60:02d}:{minutes % 60:02d}"


def iso_utc(utc_ms: int) -> str:
    dt = EPOCH + timedelta(milliseconds=utc_ms)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z"


def parse_user_datetime(text: str | None, tz: str) -> int | None:
    """Interpreta datas digitadas na interface/CLI. Sem fuso explícito -> horário de ``tz``."""
    if not text:
        return None
    try:
        dt = datetime.fromisoformat(text.strip().replace(" ", "T", 1))
    except ValueError as exc:
        raise ValueError(f"data/hora inválida: {text}") from exc
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=zone(tz))
    return (dt - EPOCH) // MS


def _frac_ms(frac: str | None) -> int:
    return int((frac or "").ljust(3, "0")[:3])


def _offset_minutes(token: str) -> int:
    if token[0].isalpha():
        return 0
    digits = token.replace(":", "")
    sign = -1 if digits[0] == "-" else 1
    return sign * (int(digits[1:3]) * 60 + int(digits[3:5]))


_SYSLOG = re.compile(rf"^\s*({_MON})\s+(\d{{1,2}})\s+(\d{{2}}):(\d{{2}}):(\d{{2}})(?:\.(\d{{1,6}}))?")
_ISO = re.compile(
    r"(?<!\d)(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2}):(\d{2})(?:[.,](\d{1,9}))?"
    r"(?:\s?((?:Z|UTC|GMT)(?![A-Za-z])|[+-]\d{2}:?\d{2}(?![\d.])))?"
)
_ANDROID_MD = re.compile(r"(?<![\d\-:.])(\d{2})-(\d{2})\s+(\d{2}):(\d{2}):(\d{2})(?:\.(\d{1,3}))?")
_DOW = re.compile(
    rf"\b(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)\s+({_MON})\s+(\d{{1,2}})\s+(\d{{2}}):(\d{{2}}):(\d{{2}})\s+(\d{{4}})"
    r"(\s*(?:Z|UTC|GMT)(?![A-Za-z]))?"
)
_ANDROID_SLASH = re.compile(r"(?<![\d/])(\d{2})/(\d{2})\s+(\d{2}):(\d{2}):(\d{2})(?:\.(\d{1,3}))?")
_EXIF = re.compile(r"(?<![\d:])(\d{4}):(\d{2}):(\d{2}) (\d{2}):(\d{2}):(\d{2})(?:[.,](\d{1,6}))?(?:\s?([+-]\d{2}:\d{2}))?")
_FILETIME = re.compile(r"\bFILETIME\b[^\d\r\n]{0,16}(?:0x([0-9A-F]{15,16})\b|(\d{17,18})\b)", re.I)
_MAC_ABS = re.compile(
    r"\b(?:Mac\s?Absolute(?:\s?Time)?|CFAbsoluteTime|Cocoa\s?(?:Core\s?Data\s?)?(?:time(?:stamp)?|date)|NSDate"
    r"|Apple\s?Absolute(?:\s?Time)?)\b[^\d\r\n]{0,16}(\d{8,10}(?:\.\d+)?)(?![\d.])",
    re.I,
)
_UNIX = re.compile(
    r"\b(?:unix(?:_?time)?|epoch(?:_?ms)?|timestamp|time_?ms|wall_?time|ts)\s*[=:]\s*(\d{13}|\d{10})(?:\.(\d{1,6}))?(?![\d.])",
    re.I,
)
_EPOCH_HINT = re.compile(r"filetime|absolute|cocoa|nsdate|unix|epoch|timestamp|time_?ms|wall_?time|\bts\s*[=:]", re.I)


def _naive_or_explicit(y: int, mo: int, d: int, h: int, mi: int, s: int, ms: int, tz_token: str | None) -> ParsedTime | None:
    if not year_ok(y) or h > 23:
        return None
    wall = ms_from_parts(y, mo, d, h, mi, s, ms)
    if wall is None:
        return None
    if tz_token:
        return ParsedTime(TimeSource.EXPLICIT, utc_ms=wall - _offset_minutes(tz_token.strip()) * 60_000, year=y)
    return ParsedTime(TimeSource.NAIVE, wall_ms=wall, year=y)


def _partial(mo: int, d: int, h: int, mi: int, s: int, ms: int) -> ParsedTime | None:
    if not (1 <= mo <= 12 and 1 <= d <= 31 and h <= 23 and mi <= 59 and s <= 60):
        return None
    return ParsedTime(TimeSource.NAIVE, partial=(mo, d, h, mi, s, ms))


def _absolute(ms: int, source: TimeSource) -> ParsedTime | None:
    y = year_of(ms)
    return ParsedTime(source, utc_ms=ms, year=y) if year_ok(y) else None


_Converter = Callable[[re.Match[str]], ParsedTime | None]

_CONVERTERS: dict[str, _Converter] = {
    "syslog": lambda m: _partial(MONTHS[m[1].lower()], int(m[2]), int(m[3]), int(m[4]), int(m[5]), _frac_ms(m[6])),
    "iso": lambda m: _naive_or_explicit(int(m[1]), int(m[2]), int(m[3]), int(m[4]), int(m[5]), int(m[6]), _frac_ms(m[7]), m[8]),
    "android_md": lambda m: _partial(int(m[1]), int(m[2]), int(m[3]), int(m[4]), int(m[5]), _frac_ms(m[6])),
    "dow": lambda m: _naive_or_explicit(int(m[7]), MONTHS[m[1].lower()], int(m[2]), int(m[3]), int(m[4]), int(m[5]), 0, m[8] and "Z"),
    "android_slash": lambda m: _partial(int(m[1]), int(m[2]), int(m[3]), int(m[4]), int(m[5]), _frac_ms(m[6])),
    "exif": lambda m: _naive_or_explicit(int(m[1]), int(m[2]), int(m[3]), int(m[4]), int(m[5]), int(m[6]), _frac_ms(m[7]), m[8]),
    "filetime": lambda m: _absolute(filetime_to_ms(int(m[1], 16) if m[1] else int(m[2])), TimeSource.FILETIME),
    "mac": lambda m: _absolute(mac_absolute_to_ms(float(m[1])), TimeSource.MAC_ABSOLUTE),
    "unix": lambda m: _absolute(unix_to_ms(float(m[1] + ("." + m[2] if m[2] else ""))), TimeSource.UNIX),
}

_LINE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("syslog", _SYSLOG),
    ("iso", _ISO),
    ("android_md", _ANDROID_MD),
    ("dow", _DOW),
    ("android_slash", _ANDROID_SLASH),
    ("exif", _EXIF),
)
_EPOCH_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("filetime", _FILETIME),
    ("mac", _MAC_ABS),
    ("unix", _UNIX),
)


def parse_timestamp(line: str) -> ParsedTime | None:
    """Retorna o carimbo válido mais à esquerda da linha (o do próprio registro, em geral)."""
    found: list[tuple[int, str, re.Match[str]]] = []
    for kind, rx in _LINE_PATTERNS:
        m = rx.search(line)
        if m:
            found.append((m.start(), kind, m))
            if m.start() == 0:
                break
    if _EPOCH_HINT.search(line):
        for kind, rx in _EPOCH_PATTERNS:
            m = rx.search(line)
            if m:
                found.append((m.start(), kind, m))
    found.sort(key=lambda item: item[0])
    for _, kind, m in found:
        parsed = _CONVERTERS[kind](m)
        if parsed is not None:
            return parsed
    return None


def resolve_partial(partial: tuple[int, int, int, int, int, int], year: int) -> int | None:
    mo, d, h, mi, s, ms = partial
    return ms_from_parts(year, mo, d, h, mi, min(s, 59), ms)


@dataclass(slots=True, frozen=True)
class YearGuess:
    year: int
    basis: str


def infer_year(
    file_years: Counter[int],
    device_years: Counter[int],
    path_year: int | None,
    mtime_year: int | None,
    fallback_year: int,
) -> YearGuess:
    """Ano para registros sem ano (syslog, logcat): predominante no arquivo (com amostra mínima),
    depois no dispositivo, depois o ano no nome do arquivo, a data de modificação e por fim o ano atual."""
    if sum(file_years.values()) >= 20:
        return YearGuess(file_years.most_common(1)[0][0], "ano predominante no próprio arquivo")
    if device_years:
        return YearGuess(device_years.most_common(1)[0][0], "ano predominante nos demais arquivos do dispositivo")
    if path_year and year_ok(path_year):
        return YearGuess(path_year, "ano presente no nome/caminho do arquivo")
    if mtime_year and year_ok(mtime_year):
        return YearGuess(mtime_year, "ano da data de modificação do arquivo")
    return YearGuess(fallback_year, "ano corrente (sem outra referência)")


_DURATION = re.compile(r"^([+-])?(?:(\d+)d)?(?:(\d+)h)?(?:(\d+)m(?!s))?(?:(\d+)s)?(?:(\d+)ms)?$")
_HMS = re.compile(r"^(?:(\d+)\s*days?,?\s*)?(\d{1,3}):(\d{2}):(\d{2})(?:\.(\d{1,3}))?$")


def parse_android_duration(text: str) -> int | None:
    """Durações do dumpsys: ``+1d2h3m4s5ms``, ``-5m3s``."""
    m = _DURATION.match(text.strip())
    if not m or not any(m.groups()[1:]):
        return None
    d, h, mi, s, ms = (int(g or 0) for g in m.groups()[1:])
    total = (((d * 24 + h) * 60 + mi) * 60 + s) * 1000 + ms
    return -total if m[1] == "-" else total


def parse_hms_duration(text: str) -> int | None:
    """Durações ``HH:MM:SS.mmm`` (opcionalmente precedidas de ``N days``)."""
    m = _HMS.match(text.strip())
    if not m:
        return None
    days, h, mi, s = (int(g or 0) for g in m.groups()[:4])
    return (((days * 24 + h) * 60 + mi) * 60 + s) * 1000 + _frac_ms(m[5])


_NOW_RTC = re.compile(r"nowRTC=(\d{12,13})(?:=\d{4}-\d{2}-\d{2}(?:\s+\d{2}:\d{2}:\d{2}(?:\.\d+)?)?)?\s+nowELAPSED=([+-]?[\dhdms]+)")


@dataclass(slots=True, frozen=True)
class ElapsedAnchor:
    """Relaciona o relógio de tempo real (RTC) ao tempo decorrido desde o boot (elapsedRealtime)."""

    rtc_ms: int
    elapsed_ms: int

    @property
    def boot_ms(self) -> int:
        return self.rtc_ms - self.elapsed_ms

    def from_elapsed(self, elapsed_ms: int) -> int:
        return self.boot_ms + elapsed_ms

    def from_relative(self, delta_ms: int) -> int:
        return self.rtc_ms + delta_ms

    @classmethod
    def find(cls, text: str) -> ElapsedAnchor | None:
        m = _NOW_RTC.search(text)
        if not m:
            return None
        elapsed = int(m[2]) if m[2].lstrip("+-").isdigit() else parse_android_duration(m[2])
        return cls(int(m[1]), elapsed) if elapsed is not None else None


def boot_from_uptime(reference_utc_ms: int, uptime_ms: int) -> int:
    return reference_utc_ms - uptime_ms
