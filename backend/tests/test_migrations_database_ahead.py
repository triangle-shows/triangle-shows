"""
Startup when the database is ahead of the code: the rollback case.

The app applies migrations at startup (app/main.py's lifespan). After a release that
adds a migration, rolling traffic back to the previous release means older code meets a
database stamped with a revision it has no script for. Alembic cannot upgrade from
there and raises, so every instance of the rolled-back revision used to fail to boot,
taking the whole site down rather than restoring it.

Startup now skips the upgrade in exactly that case, with a warning. These tests pin
both directions:

* a database stamped with a later, unknown revision lets the app start, and its
  revision is left alone;
* any other migration failure still stops startup, and the Alembic CLI (which deploys
  and people use by hand) still refuses outright.

Each test boots the app in a subprocess, because app.database builds its engine from
DATABASE_URL at import and these need their own scratch database. Like
test_migrations.py they need a real Postgres and skip cleanly without one.
"""

import os
import subprocess
import sys

import pytest

from tests.test_migrations import BACKEND, _alembic, _sync_url, _with_database

SCRATCH_DB = "alembic_ahead_test"
FUTURE_REVISION = "9999_from_a_newer_release"

# Boots the real app (lifespan included) and asks it for its health, then prints the
# revision the database was left at. Exit status is the verdict: a lifespan failure
# raises out of TestClient's context manager and exits non-zero.
BOOT = """
from fastapi.testclient import TestClient
from app.main import app

with TestClient(app) as client:
    assert client.get("/api/health").status_code == 200
print("APP STARTED")
"""


@pytest.fixture
def scratch_db():
    """Yield a URL for an empty throwaway database, dropped afterwards."""
    url = os.getenv("DATABASE_URL")
    if not url:
        pytest.skip("DATABASE_URL is not set")
    try:
        import psycopg2
    except ImportError:
        pytest.skip("psycopg2 is not installed")

    try:
        conn = psycopg2.connect(
            _with_database(_sync_url(url), "postgres"), connect_timeout=5
        )
    except Exception as exc:
        pytest.skip(f"no reachable database: {exc}")

    conn.autocommit = True
    try:
        with conn.cursor() as cur:
            cur.execute(f"DROP DATABASE IF EXISTS {SCRATCH_DB} WITH (FORCE)")
            cur.execute(f"CREATE DATABASE {SCRATCH_DB}")
        yield _with_database(url, SCRATCH_DB)
    finally:
        with conn.cursor() as cur:
            cur.execute(f"DROP DATABASE IF EXISTS {SCRATCH_DB} WITH (FORCE)")
        conn.close()


def _execute(url: str, sql: str, *params) -> list:
    import psycopg2

    conn = psycopg2.connect(_sync_url(url), connect_timeout=5)
    try:
        with conn, conn.cursor() as cur:
            cur.execute(sql, params)
            return cur.fetchall() if cur.description else []
    finally:
        conn.close()


def _stamp(url: str, revision: str) -> None:
    """Set alembic_version directly, as a newer release's migration would have."""
    _execute(url, "UPDATE alembic_version SET version_num = %s", revision)


def _version(url: str) -> list:
    return [row[0] for row in _execute(url, "SELECT version_num FROM alembic_version")]


def _boot(url: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-c", BOOT],
        cwd=BACKEND,
        env={
            **os.environ,
            "DATABASE_URL": url,
            "ENABLE_STARTUP_SCRAPE": "false",
            "ENABLE_SCHEDULER": "false",
            "LOG_LEVEL": "INFO",
        },
        capture_output=True,
        text=True,
        timeout=180,
    )


def _describe(result: subprocess.CompletedProcess) -> str:
    return f"exit {result.returncode}\n--- stdout ---\n{result.stdout}\n--- stderr ---\n{result.stderr}"


@pytest.fixture
def migrated_db(scratch_db):
    """A scratch database at this code's head."""
    result = _alembic(scratch_db, "upgrade", "head")
    assert result.returncode == 0, result.stderr
    return scratch_db


# --- The rollback case starts ---

def test_app_starts_when_the_database_is_ahead_of_the_code(migrated_db):
    _stamp(migrated_db, FUTURE_REVISION)

    result = _boot(migrated_db)

    assert result.returncode == 0, _describe(result)
    assert "APP STARTED" in result.stdout, _describe(result)


def test_it_says_why_it_skipped(migrated_db):
    _stamp(migrated_db, FUTURE_REVISION)

    result = _boot(migrated_db)

    logs = result.stdout + result.stderr
    assert "[WARNING]" in logs and FUTURE_REVISION in logs, _describe(result)
    assert "ahead of the code" in logs, _describe(result)
    assert "Migrations applied" not in logs, _describe(result)


def test_the_database_revision_is_left_alone(migrated_db):
    _stamp(migrated_db, FUTURE_REVISION)

    _boot(migrated_db)

    assert _version(migrated_db) == [FUTURE_REVISION]


def test_a_normal_boot_still_reports_migrations_applied(scratch_db):
    """The guard must not swallow the ordinary path: an empty database is migrated."""
    result = _boot(scratch_db)

    assert result.returncode == 0, _describe(result)
    assert "Migrations applied" in result.stdout + result.stderr, _describe(result)
    assert "ahead of the code" not in result.stdout + result.stderr
    head = _alembic(scratch_db, "current")
    assert "(head)" in head.stdout, head.stdout + head.stderr


# --- Every other failure still stops startup ---

def test_any_other_migration_failure_still_stops_startup(migrated_db):
    """A known revision whose next migration fails must not be skipped.

    Stamping 0006 over a schema that already has 0007's table makes the 0007 migration
    fail on a table that already exists, which is an ordinary migration error.
    """
    _stamp(migrated_db, "0006")

    result = _boot(migrated_db)

    assert result.returncode != 0, _describe(result)
    assert "APP STARTED" not in result.stdout
    assert "already exists" in result.stderr, _describe(result)


def test_the_cli_still_refuses_a_database_ahead_of_it(migrated_db):
    """Only startup skips. `alembic upgrade head` run by hand or by a deploy step from
    older code must still fail loudly, not report success having done nothing."""
    _stamp(migrated_db, FUTURE_REVISION)

    result = _alembic(migrated_db, "upgrade", "head")

    assert result.returncode != 0, result.stdout + result.stderr
    assert FUTURE_REVISION in result.stderr
