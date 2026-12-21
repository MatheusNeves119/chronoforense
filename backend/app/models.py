from __future__ import annotations

from dataclasses import dataclass, field
from enum import IntEnum, StrEnum
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from .config import DEFAULT_TZ


class TimeSource(IntEnum):
    NAIVE = 0
    EXPLICIT = 1
    FILETIME = 2
    MAC_ABSOLUTE = 3
    UNIX = 4
    ANCHORED = 5

    @property
    def label(self) -> str:
        return TIME_SOURCE_LABELS[self]


TIME_SOURCE_LABELS: dict[TimeSource, str] = {
    TimeSource.NAIVE: "sem fuso no log, interpretado no fuso de origem do dispositivo/caso",
    TimeSource.EXPLICIT: "fuso explícito no log (Z/UTC/offset), convertido para UTC",
    TimeSource.FILETIME: "FILETIME do Windows (100 ns desde 1601-01-01 UTC)",
    TimeSource.MAC_ABSOLUTE: "Mac Absolute Time da Apple (segundos desde 2001-01-01 UTC)",
    TimeSource.UNIX: "Unix epoch (desde 1970-01-01 UTC)",
    TimeSource.ANCHORED: "ancorado em relógio de referência (nowRTC / boot / tempo desde ativação)",
}


class AlertLevel(StrEnum):
    INFO = "info"
    AVISO = "aviso"
    CRITICO = "critico"


@dataclass(slots=True, frozen=True)
class ParsedTime:
    """Carimbo extraído de uma linha.

    ``utc_ms``  instante absoluto conhecido;
    ``wall_ms`` horário de parede sem fuso, codificado como milissegundos "UTC";
    ``partial`` (mês, dia, hora, min, seg, ms) quando o log não traz o ano.
    """

    source: TimeSource
    utc_ms: int | None = None
    wall_ms: int | None = None
    partial: tuple[int, int, int, int, int, int] | None = None
    year: int | None = None

    @property
    def needs_year(self) -> bool:
        return self.partial is not None


@dataclass(slots=True)
class Record:
    line_no: int
    raw: str
    time: ParsedTime
    translation: str | None = None
    category: str | None = None
    is_user: bool | None = None


@dataclass(slots=True, frozen=True)
class Fact:
    key: str
    value: str


@dataclass(slots=True, frozen=True)
class Alert:
    level: AlertLevel
    code: str
    message: str
    path: str | None = None


@dataclass(slots=True)
class EventFilter:
    q: str | None = None
    kind: Literal["all", "user", "system"] = "all"
    device_ids: list[int] = field(default_factory=list)
    source_ids: list[int] = field(default_factory=list)
    tags: int = 0
    category: str | None = None
    start_ms: int | None = None
    end_ms: int | None = None
    bookmarked: bool = False
    entity_id: int | None = None


def _check_tz(value: str | None) -> str | None:
    if value is None:
        return None
    from .core.timestamps import is_valid_tz

    if not is_valid_tz(value):
        raise ValueError(f"fuso IANA inválido: {value}")
    return value


class CaseCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=4000)
    source_tz: str = DEFAULT_TZ

    _tz = field_validator("source_tz")(_check_tz)


class CasePatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=4000)
    source_tz: str | None = None

    _tz = field_validator("source_tz")(_check_tz)


class DevicePatch(BaseModel):
    source_tz: str | None = None

    _tz = field_validator("source_tz")(_check_tz)


class BookmarkCreate(BaseModel):
    event_id: int
    label: str = Field(default="", max_length=120)
    note: str = Field(default="", max_length=4000)


class BookmarkPatch(BaseModel):
    label: str | None = Field(default=None, max_length=120)
    note: str | None = Field(default=None, max_length=4000)
