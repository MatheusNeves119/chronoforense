from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.database import Database
from app.main import create_app


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    s = Settings(data_dir=tmp_path / "data")
    s.ensure_dirs()
    return s


@pytest.fixture
def db(settings: Settings) -> Database:
    return Database(settings.db_path)


@pytest.fixture(scope="session")
def sample_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    from generate_sample_data import generate

    out = tmp_path_factory.mktemp("amostra") / "sample_data"
    generate(out)
    return out


@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    app = create_app(settings, allowed_hosts=["testserver"])
    with TestClient(app) as c:
        yield c
