"""Each service is its own main.py, so load them by path under distinct names."""

import importlib.util
import os
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent


def load(service):
    spec = importlib.util.spec_from_file_location(service.replace("-", "_"), ROOT / service / "main.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="session")
def prices():
    return load("ingest-prices")


@pytest.fixture(scope="session")
def news():
    return load("ingest-news")


@pytest.fixture(scope="session")
def api():
    return load("api")


@pytest.fixture
def db():
    """A fresh database with the real schema. Needs TEST_DATABASE_URL pointing at TimescaleDB."""
    import psycopg2

    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is not set")
    assert url.rsplit("/", 1)[1].endswith("_test"), "refusing to wipe a database not named *_test"
    admin = psycopg2.connect(url.rsplit("/", 1)[0] + "/postgres")
    admin.autocommit = True
    name = url.rsplit("/", 1)[1]
    with admin.cursor() as cur:
        cur.execute(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)")
        cur.execute(f"CREATE DATABASE {name}")
    admin.close()
    conn = psycopg2.connect(url)
    conn.autocommit = True  # continuous aggregates cannot be created inside a transaction
    with conn.cursor() as cur:
        for statement in split_sql((ROOT / "infra" / "schema.sql").read_text()):
            cur.execute(statement)
    conn.autocommit = False
    yield conn
    conn.close()


def split_sql(text):
    lines = [line.split("--")[0] for line in text.splitlines()]
    return [s for s in "\n".join(lines).split(";") if s.strip()]
