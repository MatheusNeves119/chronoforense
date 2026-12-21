"""Leitura segura de arquivos, pastas e .zip.

Nada é extraído para o disco a partir de nomes vindos do arquivo compactado: os membros são lidos
em memória com limite de tamanho e os nomes passam por ``safe_member_name`` (proteção Zip Slip).
"""

from __future__ import annotations

import codecs
import io
import posixpath
import stat
import zipfile
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

from ..config import Settings
from ..models import Alert, AlertLevel


class IngestionError(Exception):
    pass


class LimitExceeded(IngestionError):
    pass


@dataclass(slots=True, frozen=True)
class Limits:
    max_file_bytes: int
    max_archive_total_bytes: int
    max_archive_entries: int
    max_compression_ratio: int
    max_archive_depth: int

    @classmethod
    def from_settings(cls, s: Settings) -> Limits:
        return cls(s.max_file_bytes, s.max_archive_total_bytes, s.max_archive_entries, s.max_compression_ratio, s.max_archive_depth)


@dataclass(slots=True)
class Member:
    path: str
    size: int
    mtime: datetime | None
    reader: Callable[[], bytes] = field(repr=False)

    def read(self) -> bytes:
        return self.reader()


@dataclass(slots=True, frozen=True)
class InputItem:
    """Entrada de ingestão: um caminho real no disco e o nome lógico com que deve aparecer no caso."""

    disk_path: Path
    logical_name: str | None = None


_ARCHIVE_JUNK = ("__MACOSX/", ".DS_Store", "Thumbs.db", "desktop.ini")


def safe_member_name(name: str) -> str | None:
    """Normaliza um nome de membro/caminho relativo. Retorna ``None`` se for inseguro."""
    if not name or "\x00" in name:
        return None
    name = name.replace("\\", "/")
    if name.startswith("/") or (len(name) > 1 and name[1] == ":"):
        return None
    parts = PurePosixPath(name).parts
    if any(p in ("..",) for p in parts):
        return None
    clean = posixpath.normpath(name)
    if clean in (".", "") or clean.startswith("../"):
        return None
    return clean


def read_limited(fp: io.BufferedIOBase | zipfile.ZipExtFile | io.BytesIO, limit: int) -> bytes:
    data = fp.read(limit + 1)
    if len(data) > limit:
        raise LimitExceeded(f"excede o limite de {limit // (1024 * 1024)} MB")
    return data


def _is_junk(name: str) -> bool:
    return any(j in name for j in _ARCHIVE_JUNK)


@dataclass(slots=True)
class _Budget:
    limits: Limits
    entries: int = 0
    total: int = 0

    def take(self, size: int) -> None:
        self.entries += 1
        self.total += size
        if self.entries > self.limits.max_archive_entries:
            raise LimitExceeded(f"mais de {self.limits.max_archive_entries} entradas em arquivos compactados")
        if self.total > self.limits.max_archive_total_bytes:
            raise LimitExceeded("volume descompactado acima do limite configurado")


def _iter_zip(source: Path | bytes, prefix: str, budget: _Budget, alerts: list[Alert], depth: int) -> Iterator[Member]:
    limits = budget.limits
    try:
        zf = zipfile.ZipFile(source if isinstance(source, Path) else io.BytesIO(source))
    except zipfile.BadZipFile:
        alerts.append(Alert(AlertLevel.AVISO, "zip_invalido", "Arquivo .zip corrompido ou inválido.", prefix or None))
        return
    with zf:
        for info in zf.infolist():
            if info.is_dir() or _is_junk(info.filename):
                continue
            name = safe_member_name(info.filename)
            if name is None:
                alerts.append(Alert(AlertLevel.CRITICO, "zip_slip", f"Entrada com caminho inseguro ignorada: {info.filename!r}", prefix))
                continue
            full = f"{prefix}/{name}" if prefix else name
            mode = info.external_attr >> 16
            if stat.S_ISLNK(mode):
                alerts.append(Alert(AlertLevel.AVISO, "zip_symlink", "Link simbólico dentro do .zip ignorado.", full))
                continue
            if info.flag_bits & 0x1:
                alerts.append(Alert(AlertLevel.AVISO, "zip_criptografado", "Entrada criptografada ignorada.", full))
                continue
            if info.file_size > limits.max_file_bytes:
                alerts.append(Alert(AlertLevel.AVISO, "arquivo_grande", "Entrada acima do limite de tamanho.", full))
                continue
            ratio = info.file_size / max(info.compress_size, 1)
            if info.file_size > 1024 * 1024 and ratio > limits.max_compression_ratio:
                alerts.append(
                    Alert(
                        AlertLevel.CRITICO,
                        "zip_bomb",
                        f"Taxa de compressão suspeita ({ratio:.0f}:1); entrada ignorada.",
                        full,
                    )
                )
                continue
            budget.take(info.file_size)
            mtime = datetime(*info.date_time, tzinfo=UTC) if info.date_time[0] >= 1980 else None

            if name.lower().endswith(".zip") and depth < limits.max_archive_depth:
                with zf.open(info) as fp:
                    nested = read_limited(fp, limits.max_file_bytes)
                yield from _iter_zip(nested, full.rsplit(".", 1)[0], budget, alerts, depth + 1)
                continue

            def reader(info: zipfile.ZipInfo = info, src: Path | bytes = source) -> bytes:
                with zipfile.ZipFile(src if isinstance(src, Path) else io.BytesIO(src)) as z, z.open(info) as fp:
                    return read_limited(fp, min(info.file_size, limits.max_file_bytes))

            yield Member(full, info.file_size, mtime, reader)


def _file_member(path: Path, logical: str, limits: Limits) -> Member:
    st = path.stat()

    def reader() -> bytes:
        with path.open("rb") as fp:
            return read_limited(fp, limits.max_file_bytes)

    return Member(logical, st.st_size, datetime.fromtimestamp(st.st_mtime, UTC), reader)


def iter_inputs(items: Iterable[InputItem], limits: Limits, alerts: list[Alert]) -> Iterator[Member]:
    budget = _Budget(limits)
    for item in items:
        path = item.disk_path
        logical = safe_member_name(item.logical_name or path.name)
        if logical is None:
            alerts.append(Alert(AlertLevel.CRITICO, "caminho_inseguro", f"Nome de entrada inseguro: {item.logical_name!r}"))
            continue
        if path.is_symlink():
            alerts.append(Alert(AlertLevel.AVISO, "symlink", "Link simbólico ignorado.", logical))
            continue
        if path.is_dir():
            for child in sorted(path.rglob("*")):
                if child.is_symlink() or not child.is_file() or _is_junk(child.as_posix()):
                    continue
                rel = f"{logical}/{child.relative_to(path).as_posix()}"
                if child.suffix.lower() == ".zip":
                    yield from _iter_zip(child, rel[:-4], budget, alerts, 1)
                else:
                    yield _file_member(child, rel, limits)
        elif path.is_file():
            if path.suffix.lower() == ".zip":
                yield from _iter_zip(path, logical[:-4] if logical.lower().endswith(".zip") else logical, budget, alerts, 1)
            else:
                yield _file_member(path, logical, limits)
        else:
            alerts.append(Alert(AlertLevel.AVISO, "nao_encontrado", f"Caminho não encontrado: {path}"))


def strip_common_root(paths: list[str]) -> str:
    """Prefixo de pasta comum a todos os caminhos (para não virar um "dispositivo" artificial)."""
    if not paths or any("/" not in p for p in paths):
        return ""
    first = {p.split("/", 1)[0] for p in paths}
    return first.pop() + "/" if len(first) == 1 else ""


# conteúdo
MAGIC: tuple[tuple[bytes, str, str], ...] = (
    (b"regf", "hive", "Hive de registro do Windows em formato bruto: processe com o RegRipper e importe a saída em texto."),
    (b"ElfFile\x00", "evtx", "Log de eventos do Windows (.evtx) binário: exporte para texto/CSV antes de importar."),
    (b"SQLite format 3\x00", "sqlite", "Banco SQLite: extraia as tabelas relevantes para texto/CSV antes de importar."),
    (b"bplist00", "bplist", "Property list binária da Apple: converta para XML/texto (plutil) antes de importar."),
    (b"\x89PNG", "imagem", "Imagem PNG não é log de texto."),
    (b"\xff\xd8\xff", "imagem", "Imagem JPEG não é log de texto (extraia o EXIF com exiftool, se necessário)."),
)


def sniff_binary(data: bytes) -> tuple[str, str] | None:
    """Retorna (tipo, explicação) se o conteúdo não for texto."""
    for magic, kind, why in MAGIC:
        if data.startswith(magic):
            return kind, why
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE, codecs.BOM_UTF8)):
        return None
    head = data[:8192]
    if not head:
        return None
    if _looks_utf16le(head):
        return None
    if head.count(0) > len(head) * 0.01:
        return "binario", "Conteúdo binário sem formato de texto reconhecido."
    return None


def _looks_utf16le(head: bytes) -> bool:
    odd = head[1::2]
    return len(odd) > 16 and odd.count(0) > len(odd) * 0.9 and head[0::2].count(0) < len(odd) * 0.1


def decode_text(data: bytes) -> tuple[str, str]:
    """Decodifica com BOM, UTF-8 estrito e, em último caso, CP1252 (comum em saídas do Windows)."""
    if data.startswith(codecs.BOM_UTF8):
        return data[3:].decode("utf-8", errors="replace"), "utf-8-sig"
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return data.decode("utf-16", errors="replace"), "utf-16"
    if _looks_utf16le(data[:8192]):
        return data.decode("utf-16-le", errors="replace"), "utf-16-le"
    try:
        return data.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace"), "cp1252"


def dirty_hive_alerts(members: Iterable[Member]) -> list[Alert]:
    """Hives acompanhadas de .LOG1/.LOG2 não vazios podem ter transações pendentes ("dirty")."""
    alerts = []
    for m in members:
        lower = m.path.lower()
        if lower.endswith((".log1", ".log2")) and m.size > 0:
            hive = m.path.rsplit(".", 1)[0]
            alerts.append(
                Alert(
                    AlertLevel.AVISO,
                    "hive_suja",
                    f"Hive '{hive.rsplit('/', 1)[-1]}' acompanhada de log de transação não vazio ({m.size} bytes). "
                    "A hive pode estar 'suja' (transações não aplicadas): reprocesse aplicando .LOG1/.LOG2 antes de "
                    "confiar na saída do RegRipper.",
                    m.path,
                )
            )
    return alerts


GENERIC_DIRS = frozenset({"crashreports", "retired", "baseband", "com.apple.appstored", "logs", "log", "data", "regripper", "saida", "output"})


def device_of(path: str, fallback: str = "") -> str:
    """Dispositivo = primeira pasta (de cima para baixo) que não seja um nome genérico.

    Arquivos soltos na raiz herdam ``fallback`` (a pasta comum removida), para que ingerir só a
    pasta ``android/`` continue gerando o dispositivo "android"."""
    for seg in [p for p in path.split("/") if p][:-1]:
        if seg.lower() not in GENERIC_DIRS:
            return seg
    return fallback or "(raiz)"
