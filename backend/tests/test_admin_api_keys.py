"""The admin's partner-key endpoints: create (shown once), list with usage, limits, revoke.

Two halves. The first runs without a database and pins the auth: every key endpoint is
behind require_admin like every other admin write, so an unauthenticated caller gets
401 before anything is read or written. The second runs the handlers against a real
Postgres (skipping without one, like test_api_keys_db.py) and checks what the admin sees:
that the key appears in exactly one response, that the list never carries a hash, and that
the usage columns count what the gate let through.
"""

import asyncio
from datetime import datetime, timedelta

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.api import admin
from app.main import app

from tests.test_api_keys_db import db_url  # noqa: F401  (fixture: scratch DB at head)


@pytest.fixture
def client():
    return TestClient(app, raise_server_exceptions=False)


class TestAuth:
    @pytest.mark.parametrize("method,path,body", [
        ("get", "/admin/api/keys", None),
        ("post", "/admin/api/keys", {"partner_name": "x"}),
        ("post", "/admin/api/keys/1/revoke", None),
        ("post", "/admin/api/keys/1/limits", {"daily_limit": 1, "minute_limit": 1}),
    ])
    def test_unauthenticated_is_401(self, client, method, path, body):
        response = getattr(client, method)(path, json=body) if body else getattr(client, method)(path)
        assert response.status_code == 401

    def test_every_key_route_is_guarded(self):
        """A new key route added without require_admin would fail here."""
        routes = [r for r in app.routes if getattr(r, "path", "").startswith("/admin/api/keys")]
        assert len(routes) == 4
        for route in routes:
            calls = [d.call for d in route.dependant.dependencies]
            assert admin.require_admin in calls, route.path


class TestLimitsValidation:
    @pytest.mark.parametrize("daily,minute", [(0, 60), (5000, 0), (-1, 60), (10**9, 60), (5000, 10**6)])
    def test_out_of_range_is_refused(self, daily, minute):
        with pytest.raises(HTTPException) as exc:
            admin._check_limits(daily, minute)
        assert exc.value.status_code == 400

    def test_defaults_are_accepted(self):
        admin._check_limits(5000, 60)


# --- Against Postgres ---

def _run(db_url, fn):
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

    async def main():
        engine = create_async_engine(db_url)
        try:
            maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
            async with maker() as s:
                return await fn(s)
        finally:
            await engine.dispose()

    return asyncio.run(main())


def test_create_returns_the_key_once_and_the_list_never_does(db_url):
    import json
    from app import api_keys

    async def go(s):
        created = await admin.create_api_key(
            admin.ApiKeyCreateBody(partner_name="  Shown Once  ", contact="a@example.org",
                                   daily_limit=100, minute_limit=5),
            who="owner@example.org", session=s,
        )
        listed = await admin.list_api_keys(session=s)
        return created, listed

    created, listed = _run(db_url, go)
    assert created.headers["cache-control"] == "no-store"
    body = json.loads(created.body)
    key = body["key"]
    assert key.startswith(body["prefix"]) and key.startswith("tsk_")
    assert body["partner_name"] == "Shown Once"
    assert (body["daily_limit"], body["minute_limit"]) == (100, 5)
    assert body["created_by"] == "owner@example.org"
    assert "key_hash" not in body

    text = json.dumps(listed)
    assert key not in text
    assert api_keys.hash_key(key) not in text
    assert all("key" not in k and "key_hash" not in k for k in listed["keys"])


def test_list_shows_today_and_30_day_usage(db_url):
    from app import api_keys

    async def go(s):
        row, key = await api_keys.create_key(s, partner_name="Usage")
        info = await api_keys.lookup_key(s, key)
        now = datetime.utcnow()
        for _ in range(3):
            await api_keys.record_request(s, info, now)
        await api_keys.record_request(s, info, now - timedelta(days=10))
        await api_keys.record_request(s, info, now - timedelta(days=40))  # outside 30 days
        listed = await admin.list_api_keys(session=s)
        return row.id, listed

    key_id, listed = _run(db_url, go)
    entry = next(k for k in listed["keys"] if k["id"] == key_id)
    assert entry["requests_today"] == 3
    assert entry["requests_30_days"] == 4
    assert entry["last_used_at"] is not None


def test_revoke_records_who_and_stops_the_key(db_url):
    from app import api_keys

    async def go(s):
        row, key = await api_keys.create_key(s, partner_name="Revoke via admin")
        out = await admin.revoke_api_key(row.id, who="owner@example.org", session=s)
        again = await admin.revoke_api_key(row.id, who="someone-else@example.org", session=s)
        still = await api_keys.lookup_key(s, key)
        listed = await admin.list_api_keys(session=s)
        return row.id, out, again, still, listed

    key_id, out, again, still, listed = _run(db_url, go)
    assert out["revoked_at"] and out["revoked_by"] == "owner@example.org"
    assert again["revoked_by"] == "owner@example.org", "revoking twice keeps the first record"
    assert still is None
    # Revoked keys sort after live ones.
    states = [k["revoked_at"] is not None for k in listed["keys"]]
    assert states == sorted(states)


def test_limits_can_be_changed_but_not_on_a_revoked_key(db_url):
    from app import api_keys

    async def go(s):
        row, key = await api_keys.create_key(s, partner_name="Limits")
        out = await admin.set_api_key_limits(
            row.id, admin.ApiKeyLimitsBody(daily_limit=10, minute_limit=2), who="o", session=s
        )
        info = await api_keys.lookup_key(s, key)
        await api_keys.revoke_key(s, row.id)
        try:
            await admin.set_api_key_limits(
                row.id, admin.ApiKeyLimitsBody(daily_limit=20, minute_limit=2), who="o", session=s
            )
            refused = None
        except HTTPException as exc:
            refused = exc.status_code
        return out, info, refused

    out, info, refused = _run(db_url, go)
    assert (out["daily_limit"], out["minute_limit"]) == (10, 2)
    assert (info.daily_limit, info.minute_limit) == (10, 2), "the gate sees new limits at once"
    assert refused == 400


def test_unknown_key_is_404(db_url):
    async def go(s):
        codes = []
        for call in (
            admin.revoke_api_key(999999, who="o", session=s),
            admin.set_api_key_limits(999999, admin.ApiKeyLimitsBody(daily_limit=1, minute_limit=1), who="o", session=s),
        ):
            try:
                await call
            except HTTPException as exc:
                codes.append(exc.status_code)
        return codes

    assert _run(db_url, go) == [404, 404]


def test_blank_partner_name_is_refused(db_url):
    async def go(s):
        try:
            await admin.create_api_key(admin.ApiKeyCreateBody(partner_name="   "), who="o", session=s)
        except HTTPException as exc:
            return exc.status_code

    assert _run(db_url, go) == 400
