"""
Requests after the database has closed the app's pooled connections (issue #78).

A live instance keeps connections in its pool: startup's seed_venues() and every request
leave one there. While the instance sits idle, the server can close them; Neon does when
its compute suspends. Without a check on checkout, the next request was handed a dead
connection and failed within milliseconds with asyncpg's "connection is closed". The
scheduled POST /api/scrape is often that next request, so scrapes were lost too.

The integration test reproduces this against a real Postgres by terminating the app's
server connections (pg_terminate_backend) between requests. Like test_migrations.py it
boots the app in a subprocess with its own scratch database, and skips cleanly when no
server is reachable. The first test needs no database, so the setting is checked in CI's
unit-test step either way.
"""

import os
import subprocess
import sys

import pytest

from tests.test_migrations import BACKEND, _alembic, _sync_url, _with_database

SCRATCH_DB = "stale_pool_test"

# Boots the real app (lifespan included, so the pool already holds seed_venues()'s
# connection), then before each request makes sure the pool holds a working connection and
# terminates every server connection the app holds.
# Prints one line per request; exit status is non-zero if any request was not a 200.
SCRIPT = """
import os, sys
import psycopg2
from fastapi.testclient import TestClient
from app.main import app

def terminate_app_connections():
    conn = psycopg2.connect(os.environ["ADMIN_URL"], connect_timeout=5)
    conn.autocommit = True
    with conn.cursor() as cur:
        # The timeout form waits for each backend to exit. The plain form returns at once,
        # so the next request could check a connection out before the server had closed it,
        # which is not the idle-then-closed case this reproduces.
        cur.execute(
            "SELECT pg_terminate_backend(pid, 5000) FROM pg_stat_activity "
            "WHERE datname = %s AND pid <> pg_backend_pid()",
            (os.environ["SCRATCH_DB"],),
        )
        killed = cur.rowcount
    conn.close()
    return killed

failures = 0
with TestClient(app, raise_server_exceptions=False) as client:
    assert client.get("/api/health").status_code == 200, "app did not come up healthy"
    for method, path in [
        ("GET", "/api/health"),
        ("GET", "/api/venues"),
        # A scraper_type that matches no venue: runs the venue query and the reclassify
        # pass, which is everything the scheduled scrape does with the database before
        # any network fetch, without reaching any venue's site.
        ("POST", "/api/scrape?scraper_type=no-such-scraper"),
    ]:
        # Put a live connection back in the pool first. Without the fix a terminated
        # connection lingers there and fails more than one request, so warm until one
        # succeeds; that way each request below starts from the same state.
        for _ in range(5):
            if client.get("/api/health").status_code == 200:
                break
        killed = terminate_app_connections()
        status = client.request(method, path).status_code
        print(f"{method} {path} after terminating {killed} connection(s): {status}")
        if killed == 0:
            print("  nothing was terminated, so this request proves nothing")
            failures += 1
        if status != 200:
            failures += 1
sys.exit(1 if failures else 0)
"""


@pytest.fixture
def migrated_db():
    """A scratch database at this code's head, dropped afterwards."""
    url = os.getenv("DATABASE_URL")
    if not url:
        pytest.skip("DATABASE_URL is not set")
    try:
        import psycopg2
    except ImportError:
        pytest.skip("psycopg2 is not installed")

    admin_url = _with_database(_sync_url(url), "postgres")
    try:
        conn = psycopg2.connect(admin_url, connect_timeout=5)
    except Exception as exc:
        pytest.skip(f"no reachable database: {exc}")

    conn.autocommit = True
    try:
        with conn.cursor() as cur:
            cur.execute(f"DROP DATABASE IF EXISTS {SCRATCH_DB} WITH (FORCE)")
            cur.execute(f"CREATE DATABASE {SCRATCH_DB}")
        scratch = _with_database(url, SCRATCH_DB)
        result = _alembic(scratch, "upgrade", "head")
        assert result.returncode == 0, result.stderr
        yield scratch, admin_url
    finally:
        with conn.cursor() as cur:
            cur.execute(f"DROP DATABASE IF EXISTS {SCRATCH_DB} WITH (FORCE)")
        conn.close()


def test_engine_checks_pooled_connections_before_use():
    """The setting itself, so its removal fails even where no database is reachable."""
    from app.database import engine

    assert engine.pool._pre_ping is True


def test_requests_succeed_after_the_server_closes_pooled_connections(migrated_db):
    url, admin_url = migrated_db
    result = subprocess.run(
        [sys.executable, "-c", SCRIPT],
        cwd=BACKEND,
        env={
            **os.environ,
            "DATABASE_URL": url,
            "ADMIN_URL": admin_url,
            "SCRATCH_DB": SCRATCH_DB,
            "ENABLE_STARTUP_SCRAPE": "false",
            "ENABLE_SCHEDULER": "false",
            # Leave the scrape trigger's token gate inert, as in local dev and CI.
            "SCRAPE_ALLOWED_SERVICE_ACCOUNTS": "",
            "LOG_LEVEL": "WARNING",
        },
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert result.returncode == 0, (
        f"exit {result.returncode}\n--- stdout ---\n{result.stdout}\n"
        f"--- stderr ---\n{result.stderr[-4000:]}"
    )
