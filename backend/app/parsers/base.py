from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import ClassVar

from ..core.timestamps import parse_timestamp
from ..models import Alert, Fact, Record

MAX_SCAN = 600
MAX_MESSAGE = 1000


@dataclass(slots=True)
class SourceText:
    path: str
    device: str
    text: str
    _lines: list[str] | None = field(default=None, repr=False)

    @property
    def lines(self) -> list[str]:
        if self._lines is None:
            self._lines = self.text.splitlines()
        return self._lines

    @property
    def name(self) -> str:
        return self.path.rsplit("/", 1)[-1]


@dataclass(slots=True)
class ParseOutput:
    records: list[Record] = field(default_factory=list)
    facts: list[Fact] = field(default_factory=list)
    alerts: list[Alert] = field(default_factory=list)
    timezone: str | None = None


_REGISTRY: list[type[Parser]] = []


def register(cls: type[Parser]) -> type[Parser]:
    _REGISTRY.append(cls)
    return cls


def registered() -> tuple[type[Parser], ...]:
    return tuple(_REGISTRY)


class Parser:
    """Parser linha a linha. Subclasses ajustam ``detect`` e os ganchos ``begin``/``line``/``end``."""

    name: ClassVar[str] = "generic"
    label: ClassVar[str] = "Texto genérico"
    device_kind: ClassVar[str] = "desconhecido"
    content_hints: ClassVar[re.Pattern[str] | None] = None
    path_hints: ClassVar[re.Pattern[str] | None] = None

    @classmethod
    def detect(cls, path: str, head: str) -> float:
        score = 0.0
        if cls.path_hints is not None and cls.path_hints.search(path):
            score += 0.4
        if cls.content_hints is not None:
            hits = len(cls.content_hints.findall(head))
            score += min(0.6, hits * 0.1)
        return score

    def parse(self, src: SourceText) -> ParseOutput:
        out = ParseOutput()
        self.begin(src, out)
        for no, line in enumerate(src.lines):
            if len(line) < 8:
                continue
            record = self.line(no, line, out)
            if record is not None:
                out.records.append(record)
        self.end(src, out)
        return out

    def begin(self, src: SourceText, out: ParseOutput) -> None:
        return None

    def end(self, src: SourceText, out: ParseOutput) -> None:
        return None

    def line(self, no: int, line: str, out: ParseOutput) -> Record | None:
        parsed = parse_timestamp(line[:MAX_SCAN])
        if parsed is None:
            return None
        return Record(no, message(line), parsed)


def message(line: str) -> str:
    return line.strip()[:MAX_MESSAGE]
