from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[2]
FRONTEND_DIR = ROOT_DIR / "frontend"

DEFAULT_TZ = "America/Sao_Paulo"

DISPLAY_TIMEZONES: tuple[tuple[str, str], ...] = (
    ("America/Sao_Paulo", "Brasília (America/Sao_Paulo)"),
    ("UTC", "UTC"),
    ("America/Noronha", "Fernando de Noronha (America/Noronha)"),
    ("America/Manaus", "Amazonas (America/Manaus)"),
    ("America/Cuiaba", "Mato Grosso (America/Cuiaba)"),
    ("America/Rio_Branco", "Acre (America/Rio_Branco)"),
    ("America/New_York", "Nova York (America/New_York)"),
    ("America/Los_Angeles", "Los Angeles (America/Los_Angeles)"),
    ("Europe/Lisbon", "Lisboa (Europe/Lisbon)"),
    ("Europe/London", "Londres (Europe/London)"),
    ("Europe/Berlin", "Europa Central (Europe/Berlin)"),
    ("Asia/Shanghai", "China (Asia/Shanghai)"),
    ("Asia/Tokyo", "Tóquio (Asia/Tokyo)"),
)

# Nomes de fuso do Windows (chave TimeZoneKeyName) -> IANA, para os fusos relevantes ao Brasil e a casos comuns.
WINDOWS_TZ_TO_IANA: dict[str, str] = {
    "E. South America Standard Time": "America/Sao_Paulo",
    "SA Eastern Standard Time": "America/Fortaleza",
    "Bahia Standard Time": "America/Bahia",
    "Tocantins Standard Time": "America/Araguaina",
    "Central Brazilian Standard Time": "America/Cuiaba",
    "SA Western Standard Time": "America/Manaus",
    "SA Pacific Standard Time": "America/Rio_Branco",
    "UTC-02": "America/Noronha",
    "UTC": "UTC",
    "Coordinated Universal Time": "UTC",
    "GMT Standard Time": "Europe/London",
    "W. Europe Standard Time": "Europe/Berlin",
    "Eastern Standard Time": "America/New_York",
    "Pacific Standard Time": "America/Los_Angeles",
    "China Standard Time": "Asia/Shanghai",
    "Tokyo Standard Time": "Asia/Tokyo",
}


def _env_path(name: str, default: Path) -> Path:
    value = os.environ.get(name)
    return Path(value).expanduser().resolve() if value else default


@dataclass(frozen=True, slots=True)
class Settings:
    data_dir: Path = field(default_factory=lambda: _env_path("CHRONOFORENSE_DATA", ROOT_DIR / "data"))
    host: str = field(default_factory=lambda: os.environ.get("CHRONOFORENSE_HOST", "127.0.0.1"))
    port: int = field(default_factory=lambda: int(os.environ.get("CHRONOFORENSE_PORT", "8765")))
    default_tz: str = DEFAULT_TZ
    max_file_bytes: int = 256 * 1024**2
    max_archive_total_bytes: int = 4 * 1024**3
    max_archive_entries: int = 100_000
    max_compression_ratio: int = 250
    max_archive_depth: int = 2
    max_scan_chars: int = 600
    max_message_chars: int = 1000
    insert_batch: int = 5000

    @property
    def db_path(self) -> Path:
        return self.data_dir / "chronoforense.db"

    @property
    def evidence_dir(self) -> Path:
        return self.data_dir / "evidence"

    @property
    def manifest_dir(self) -> Path:
        return self.data_dir / "manifests"

    @property
    def staging_dir(self) -> Path:
        return self.data_dir / "staging"

    def ensure_dirs(self) -> None:
        for path in (self.data_dir, self.evidence_dir, self.manifest_dir, self.staging_dir):
            path.mkdir(parents=True, exist_ok=True)


def get_settings() -> Settings:
    return Settings()
