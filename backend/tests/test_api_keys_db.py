"""Partner API keys against a real Postgres: the lookup, revocation and the daily-cap upsert.

test_api_keys.py stubs these out to test the gate's order. Here the SQL itself runs:
the conditional ON CONFLICT upsert is what makes the daily cap exact across Cloud Run
instances, and a stub cannot show that Postgres skips the update at the limit.

Needs a reachable database, like test_migrations.py; skips cleanly without one. CI's
Postgres service runs it. Uses its own scratch database, built by `alembic upgrade head`,
so it also proves migration 0008 creates what the model expects.
"""

import asyncio
import os
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import pytest

BACKEND = Path(__file__).resolve().parent.parent
SCRATCH_DB = "api_keys_test"


def _sync_url(url: str) -> str:
    return url.replace("postgresql+asyncpg://", "postgresql://").replace("ssl=require", "sslmode=require")


def _with_database(url: str, dbname: str) -> str:
    return urlunsplit(urlsplit(url)._replace(path=f"/{dbname}"))


@pytest.fixture(scope="module")
def db_url():
    url = os.getenv("DATABASE_URL")
    if not url:
        pytest.skip("DATABASE_URL is not set")
    try:
        import psycopg2
    except ImportError:
        pytest.skip("psycopg2 is not installed")
    try:
        conn = psycopg2.connect(_with_database(_sync_url(url), "postgres"), connect_timeout=5)
    except Exception as exc:
        pytest.skip(f"no reachable database: {exc}")
    conn.autocommit = True
    with conn.cursor() as cur:
        cur.execute(f"DROP DATABASE IF EXISTS {SCRATCH_DB} WITH (FORCE)")
        cur.execute(f"CREATE DATABASE {SCRATCH_DB}")
    scratch = _with_database(url, SCRATCH_DB)
    try:
        upgraded = subprocess.run(
            [sys.executable, "-m", "alembic", "upgrade", "head"],
            cwd=BACKEND, env={**os.environ, "DATABASE_URL": scratch},
            capture_output=True, text=True, timeout=180,
        )
        assert upgraded.returncode == 0, upgraded.stderr
        yield scratch
    finally:
        with conn.cursor() as cur:
            cur.execute(f"DROP DATABASE IF EXISTS {SCRATCH_DB} WITH (FORCE)")
        conn.close()


def _run(db_url, fn):
    """Run `fn(session)` in a fresh engine bound to the scratch database."""
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

    async def main():
        engine = create_async_engine(db_url)
        try:
            async with async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)() as s:
                return await fn(s)
        finally:
            await engine.dispose()

    return asyncio.run(main())


def api_keys_hash(key):
    from app.api_keys import hash_key
    return hash_key(key)


def test_only_the_hash_is_stored(db_url):
    from sqlalchemy import text
    from app import api_keys

    async def go(s):
        row, key = await api_keys.create_key(s, partner_name="Stored", created_by="owner@example.org")
        stored = (await s.execute(text("SELECT * FROM api_keys WHERE id = :id"), {"id": row.id})).mappings().one()
        return key, dict(stored)

    key, stored = _run(db_url, go)
    assert key not in str(stored.values())
    assert stored["key_hash"] == api_keys_hash(key)
    assert key.startswith(stored["prefix"])
    assert (stored["daily_limit"], stored["minute_limit"]) == (5000, 60)


def test_lookup_and_revocation(db_url):
    from app import api_keys

    async def go(s):
        row, key = await api_keys.create_key(s, partner_name="Revoked")
        before = await api_keys.lookup_key(s, key)
        await api_keys.revoke_key(s, row.id, revoked_by="owner@example.org")
        after = await api_keys.lookup_key(s, key)
        wrong = await api_keys.lookup_key(s, key + "x")
        return row, before, after, wrong

    row, before, after, wrong = _run(db_url, go)
    assert before is not None and before.id == row.id and before.partner_name == "Revoked"
    assert after is None, "a revoked key must stop working on the next lookup"
    assert wrong is None


def test_daily_cap_is_exact_and_refusals_are_not_counted(db_url):
    from sqlalchemy import text
    from app import api_keys

    async def go(s):
        row, key = await api_keys.create_key(s, partner_name="Capped", daily_limit=3)
        info = await api_keys.lookup_key(s, key)
        now = datetime(2026, 12, 27, 12, 0, 0)
        results = [await api_keys.record_request(s, info, now) for _ in range(5)]
        count = (await s.execute(
            text("SELECT requests FROM api_key_usage WHERE key_id = :id AND day = :d"),
            {"id": row.id, "d": now.date()},
        )).scalar_one()
        # A new UTC day starts a new count.
        tomorrow = await api_keys.record_request(s, info, now + timedelta(days=1))
        return results, count, tomorrow

    results, count, tomorrow = _run(db_url, go)
    assert results == [True, True, True, False, False]
    assert count == 3
    assert tomorrow is True


def test_concurrent_requests_cannot_overshoot_the_cap(db_url):
    """Several connections at once, as two Cloud Run instances would be."""
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
    from app import api_keys

    async def main():
        engine = create_async_engine(db_url, pool_size=10)
        maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
        try:
            async with maker() as s:
                _, key = await api_keys.create_key(s, partner_name="Racing", daily_limit=7)
                info = await api_keys.lookup_key(s, key)

            async def one():
                async with maker() as s:
                    return await api_keys.record_request(s, info)

            return await asyncio.gather(*[one() for _ in range(20)])
        finally:
            await engine.dispose()

    results = asyncio.run(main())
    assert sum(results) == 7
