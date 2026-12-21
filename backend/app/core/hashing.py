"""Hashes SHA-256 em streaming e manifesto de cadeia de custódia."""

from __future__ import annotations

import hashlib
import json
import platform
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import BinaryIO

from .. import TOOL_NAME, __version__

CHUNK = 1024 * 1024


def sha256_stream(fp: BinaryIO, chunk: int = CHUNK) -> str:
    h = hashlib.sha256()
    while block := fp.read(chunk):
        h.update(block)
    return h.hexdigest()


def sha256_file(path: Path) -> str:
    with path.open("rb") as fp:
        return sha256_stream(fp)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def utc_now_iso() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass(slots=True)
class ManifestEntry:
    path: str
    device: str
    size: int
    sha256: str
    modified: str | None
    status: str
    parser: str | None
    encoding: str | None
    events: int
    note: str | None = None


def build_manifest(
    case_id: int,
    case_name: str,
    ingest_id: int,
    started_at: str,
    finished_at: str,
    entries: Iterable[ManifestEntry],
    alerts: Iterable[dict[str, str | None]],
) -> dict[str, object]:
    items = [asdict(e) for e in entries]
    return {
        "ferramenta": TOOL_NAME,
        "versao": __version__,
        "ambiente": {"python": platform.python_version(), "sistema": platform.system()},
        "caso": {"id": case_id, "nome": case_name},
        "ingestao": {"id": ingest_id, "inicio_utc": started_at, "fim_utc": finished_at},
        "algoritmo_hash": "SHA-256",
        "total_arquivos": len(items),
        "arquivos": items,
        "alertas": list(alerts),
    }


def canonical_json(data: object) -> bytes:
    return json.dumps(data, ensure_ascii=False, sort_keys=True, indent=2).encode("utf-8")


def write_manifest(directory: Path, case_id: int, ingest_id: int, manifest: dict[str, object]) -> tuple[Path, str]:
    """Grava o manifesto e um arquivo ``.sha256`` irmão, no formato do ``sha256sum``."""
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"caso{case_id:04d}_ingestao{ingest_id:04d}.json"
    data = canonical_json(manifest)
    digest = sha256_bytes(data)
    path.write_bytes(data)
    path.with_suffix(".json.sha256").write_text(f"{digest}  {path.name}\n", encoding="ascii")
    return path, digest
