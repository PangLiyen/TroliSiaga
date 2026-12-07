from datetime import datetime, timezone

import pytest

from app import db
from app.config import ROOT, load_config

NOW = datetime(2026, 12, 8, 9, 0, tzinfo=timezone.utc)


@pytest.fixture
def cfg():
    return load_config(ROOT / "config.yaml")


@pytest.fixture
def conn(tmp_path):
    connection = db.connect(str(tmp_path / "test.db"))
    yield connection
    connection.close()
