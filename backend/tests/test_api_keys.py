"""Partner API keys on GET /api/events and GET /api/events/{id} (#62).

These run without a database, like the rest of the unit suite: the key lookup and the
usage upsert are replaced with stand-ins, so what is tested here is the gate's order and
its answers. test_api_keys_db.py runs the real SQL against Postgres.
"""

import logging
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from app import api_keys
from app.api_keys import KeyInfo, MinuteLimiter
from app.config import settings
from app.main import app
from app.redaction import redact_credentials

GATED = ["/api/events", "/api/events/1"]


@pytest.fixture
def client():
    return TestClient(app, raise_server_exceptions=False)


class _NoSession:
    """Stands in for async_session(): the stubs below never touch it."""

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


@pytest.fixture
def keys(monkeypatch):
    """A fake key store: `keys.live` maps key -> KeyInfo; `keys.used` counts per key id."""

    class Store:
        live: dict = {}
        used: dict = {}
        lookups = 0

    store = Store()
    store.live = {}
    store.used = {}

    async def lookup(session, key):
        store.lookups += 1
        return store.live.get(key)

    async def record(session, info, now=None):
        if store.used.get(info.id, 0) >= info.daily_limit:
            return False
        store.used[info.id] = store.used.get(info.id, 0) + 1
        return True

    monkeypatch.setattr(api_keys, "lookup_key", lookup)
    monkeypatch.setattr(api_keys, "record_request", record)
    monkeypatch.setattr("app.database.async_session", lambda: _NoSession())
    api_keys.minute_limiter.reset()
    yield store
    api_keys.minute_limiter.reset()


def _add(store, key_id=1, daily=5000, minute=60):
    key, prefix, _ = api_keys.generate_key()
    store.live[key] = KeyInfo(
        id=key_id, partner_name="Partner", prefix=prefix, daily_limit=daily, minute_limit=minute
    )
    return key


def _auth(key):
    return {"Authorization": f"Bearer {key}"}


# --- Keys themselves ---

class TestKeyFormat:
    def test_shape(self):
        key, prefix, digest = api_keys.generate_key()
        assert key.startswith("tsk_") and len(key) >= 40
        assert key.startswith(prefix) and len(prefix) == 10
        assert len(digest) == 64 and key not in digest

    def test_keys_are_unique(self):
        assert len({api_keys.generate_key()[0] for _ in range(200)}) == 200

    def test_hash_is_sha256_and_stable(self):
        import hashlib

        assert api_keys.hash_key("tsk_abc") == hashlib.sha256(b"tsk_abc").hexdigest()

    @pytest.mark.parametrize("header,expected", [
        ("Bearer tsk_x", "tsk_x"),
        ("bearer   tsk_x  ", "tsk_x"),
        ("Basic dXNlcg==", None),
        ("Bearer", None),
        ("", None),
        (None, None),
    ])
    def test_bearer_parsing(self, header, expected):
        assert api_keys.bearer_key(header) == expected


# --- The gate ---

class TestWithoutAKey:
    @pytest.mark.parametrize("path", GATED)
    def test_closed(self, client, keys, path):
        response = client.get(path)
        assert response.status_code == 403
        assert "Authorization: Bearer" in response.json()["detail"]

    @pytest.mark.parametrize("path", GATED)
    def test_does_not_look_anything_up(self, client, keys, path):
        client.get(path)
        assert keys.lookups == 0


class TestKeyInTheUrl:
    @pytest.mark.parametrize("param", ["api_key", "apikey", "key", "access_token", "token", "API_KEY"])
    def test_refused_with_400(self, client, keys, param):
        key = _add(keys)
        response = client.get(f"/api/events?{param}={key}")
        assert response.status_code == 400
        assert "header" in response.json()["detail"]

    def test_refused_even_alongside_a_valid_header(self, client, keys):
        key = _add(keys)
        response = client.get(f"/api/events?api_key={key}", headers=_auth(key))
        assert response.status_code == 400

    def test_never_looked_up(self, client, keys):
        key = _add(keys)
        client.get(f"/api/events?api_key={key}")
        assert keys.lookups == 0
        assert keys.used == {}


class TestAValidKey:
    @pytest.mark.parametrize("path", GATED)
    def test_reaches_the_handler(self, client, keys, path):
        # No database in this harness, so the handler itself fails with 500 — which is
        # the proof the gate let the request through.
        response = client.get(path, headers=_auth(_add(keys)))
        assert response.status_code not in (400, 401, 403, 429)

    def test_counts_the_request(self, client, keys):
        client.get("/api/events", headers=_auth(_add(keys)))
        assert keys.used == {1: 1}


class TestAnInvalidKey:
    @pytest.mark.parametrize("header", [
        "Bearer tsk_" + "x" * 43,   # well-formed, unknown (or revoked)
        "Bearer not-one-of-ours",
        "Basic dXNlcjpwYXNz",
        "Bearer",
    ])
    def test_401(self, client, keys, header):
        response = client.get("/api/events", headers={"Authorization": header})
        assert response.status_code == 401
        assert response.headers["www-authenticate"] == "Bearer"

    def test_revoked_is_the_same_as_unknown(self, client, keys):
        key = _add(keys)
        assert client.get("/api/events", headers=_auth(key)).status_code != 401
        del keys.live[key]  # what revoked_at IS NULL in the real lookup amounts to
        assert client.get("/api/events", headers=_auth(key)).status_code == 401

    def test_a_key_opens_nothing_when_the_flag_is_on_either(self, client, keys, monkeypatch):
        monkeypatch.setattr(settings, "PUBLIC_QUERY_API_ENABLED", True)
        response = client.get("/api/events", headers=_auth("tsk_" + "y" * 43))
        assert response.status_code == 401


class TestLimits:
    def test_daily_cap(self, client, keys):
        key = _add(keys, daily=3, minute=100)
        codes = [client.get("/api/events", headers=_auth(key)).status_code for _ in range(5)]
        assert [c == 429 for c in codes] == [False, False, False, True, True]
        refused = client.get("/api/events", headers=_auth(key))
        assert "Daily limit" in refused.json()["detail"]
        assert 0 < int(refused.headers["retry-after"]) <= 86400

    def test_minute_limit(self, client, keys):
        key = _add(keys, daily=100, minute=2)
        codes = [client.get("/api/events", headers=_auth(key)).status_code for _ in range(4)]
        assert [c == 429 for c in codes] == [False, False, True, True]
        refused = client.get("/api/events", headers=_auth(key))
        assert "a minute" in refused.json()["detail"]
        assert 0 < int(refused.headers["retry-after"]) <= 60

    def test_minute_refusals_do_not_use_up_the_day(self, client, keys):
        key = _add(keys, daily=100, minute=2)
        for _ in range(6):
            client.get("/api/events", headers=_auth(key))
        assert keys.used == {1: 2}

    def test_limits_are_per_key(self, client, keys):
        a = _add(keys, key_id=1, minute=1)
        b = _add(keys, key_id=2, minute=1)
        assert client.get("/api/events", headers=_auth(a)).status_code != 429
        assert client.get("/api/events", headers=_auth(a)).status_code == 429
        assert client.get("/api/events", headers=_auth(b)).status_code != 429


class TestMinuteLimiter:
    def test_resets_on_the_next_minute(self):
        now = [120.0]
        limiter = MinuteLimiter(clock=lambda: now[0])
        assert limiter.allow(1, 1) == (True, 60)
        assert limiter.allow(1, 1)[0] is False
        now[0] = 180.0
        assert limiter.allow(1, 1)[0] is True

    def test_retry_after_counts_down(self):
        limiter = MinuteLimiter(clock=lambda: 150.0)
        assert limiter.allow(1, 1)[1] == 30

    def test_seconds_until_utc_midnight(self):
        assert api_keys.seconds_until_utc_midnight(datetime(2026, 1, 1, 23, 59, 30)) == 30
        assert api_keys.seconds_until_utc_midnight(datetime(2026, 1, 1, 0, 0, 0)) == 86400


class TestNoStore:
    """A response that depends on who asked must never be cached at the edge."""

    @pytest.mark.parametrize("make_request", [
        lambda c, k: c.get("/api/events"),
        lambda c, k: c.get("/api/events?api_key=x"),
        lambda c, k: c.get("/api/events", headers=_auth("tsk_" + "z" * 43)),
    ])
    def test_on_every_refusal(self, client, keys, make_request):
        response = make_request(client, keys)
        assert response.headers["cache-control"] == "private, no-store"

    def test_on_a_429(self, client, keys):
        key = _add(keys, minute=1)
        client.get("/api/events", headers=_auth(key))
        response = client.get("/api/events", headers=_auth(key))
        assert response.status_code == 429
        assert response.headers["cache-control"] == "private, no-store"

    def test_the_gate_sets_it_on_the_success_response(self, keys):
        import asyncio
        from starlette.requests import Request
        from starlette.responses import Response

        key = _add(keys)
        request = Request({
            "type": "http", "method": "GET", "path": "/api/events", "query_string": b"",
            "headers": [(b"authorization", f"Bearer {key}".encode())],
        })
        response = Response()
        info = asyncio.run(api_keys.check_request(request, response))
        assert info.id == 1
        assert response.headers["cache-control"] == "private, no-store"


class TestNoKeyInLogs:
    def test_no_log_record_carries_the_key(self, client, keys, caplog):
        key = _add(keys, minute=1)
        with caplog.at_level(logging.DEBUG):
            client.get("/api/events", headers=_auth(key))
            client.get("/api/events", headers=_auth(key))  # 429, which is logged
            client.get(f"/api/events?api_key={key}")  # 400, which is logged
            client.get("/api/events", headers=_auth(key + "x"))  # 401, which is logged
        assert caplog.records, "expected the refusals to be logged"
        for record in caplog.records:
            assert key not in record.getMessage()
            assert key[len("tsk_"):][:20] not in record.getMessage()

    def test_redaction_backstop_removes_key_shaped_strings(self):
        key = api_keys.generate_key()[0]
        for text in (f"Authorization: Bearer {key}", f"GET /api/events?api_key={key}", f"'{key}'"):
            out = redact_credentials(text)
            assert key not in out
            assert redact_credentials(out) == out

    def test_redaction_keeps_the_display_prefix(self):
        assert redact_credentials("limit reached (tsk_Ab12Cd…)") == "limit reached (tsk_Ab12Cd…)"


class TestOtherEndpointsUntouched:
    @pytest.mark.parametrize("path", ["/api/events/fullcalendar", "/api/venues", "/feeds/events.ics"])
    def test_a_bad_key_does_not_affect_them(self, client, keys, path):
        response = client.get(path, headers=_auth("tsk_" + "q" * 43))
        assert response.status_code not in (400, 401, 403, 429)
        assert keys.lookups == 0


def test_a_key_in_a_query_string_is_redacted_once():
    key = api_keys.generate_key()[0]
    assert redact_credentials(f"GET /api/events?api_key={key} HTTP/1.1") == (
        "GET /api/events?api_key=<redacted> HTTP/1.1"
    )


# --- Review follow-ups: a key anywhere in the URL (L2), no-store on every status (L3) ---

class TestKeyAnywhereInTheUrl:
    """Cloud Run's request log records the full URL, and the app cannot redact it, so a key
    is refused wherever in the URL it appears, under any parameter name — and never echoed."""

    @pytest.mark.parametrize("make_url", [
        lambda k: f"/api/events?auth={k}",           # an unlisted parameter name
        lambda k: f"/api/events?search={k}",         # a real parameter of the endpoint
        lambda k: f"/api/events?{k}=1",              # the key as a parameter name
        lambda k: f"/api/events?q=x%20{k}",          # inside a longer value
        lambda k: f"/api/events/{k}",                # the path, which used to 422 with the key as `input`
        lambda k: f"/api/events/{k}/",
        lambda k: "/api/events/" + k.replace("_", "%5F"),  # %-encoded
    ])
    def test_refused_and_not_echoed(self, client, keys, make_url):
        key = _add(keys)
        response = client.get(make_url(key), headers=_auth(key))
        assert response.status_code == 400
        assert key not in response.text
        assert key[4:20] not in response.text
        assert response.headers["cache-control"] == "private, no-store"
        assert keys.lookups == 0 and keys.used == {}

    def test_a_short_tsk_word_is_not_a_key(self, client, keys):
        """Only the full key shape is refused, so a search for "tsk_" itself still works."""
        key = _add(keys)
        response = client.get("/api/events?search=tsk_abc", headers=_auth(key))
        assert response.status_code != 400

    def test_the_calendar_feed_is_untouched(self, client, keys):
        response = client.get("/api/events/fullcalendar?x=" + _add(keys))
        assert response.status_code != 400
        assert response.headers.get("cache-control") != "private, no-store"


class TestNoStoreOnEveryStatus:
    """The gate's header lives on the injected Response, which FastAPI drops when a later
    error is raised. The middleware puts it on every response from the pair instead."""

    def test_on_a_422_from_validation(self, client, keys):
        response = client.get("/api/events?page=0", headers=_auth(_add(keys)))
        assert response.status_code == 422
        assert response.headers["cache-control"] == "private, no-store"

    def test_on_a_malformed_id(self, client, keys):
        response = client.get("/api/events/not-a-number", headers=_auth(_add(keys)))
        assert response.status_code in (403, 422)
        assert response.headers["cache-control"] == "private, no-store"

    def test_on_an_exception_raised_by_the_handler(self, keys, monkeypatch):
        """A 404 from the handler, like an unknown id with a valid key."""
        from fastapi import HTTPException
        from app.database import get_session

        async def no_such_event():
            class S:
                async def execute(self, *a, **k):
                    raise HTTPException(status_code=404, detail="Event not found")
            yield S()

        app.dependency_overrides[get_session] = no_such_event
        try:
            response = TestClient(app).get("/api/events/999", headers=_auth(_add(keys)))
        finally:
            app.dependency_overrides.pop(get_session, None)
        assert response.status_code == 404
        assert response.headers["cache-control"] == "private, no-store"

    def test_the_paths_it_covers(self):
        assert api_keys.is_query_api_path("/api/events")
        assert api_keys.is_query_api_path("/api/events/")
        assert api_keys.is_query_api_path("/api/events/12")
        assert not api_keys.is_query_api_path("/api/events/fullcalendar")
        assert not api_keys.is_query_api_path("/api/venues")
        assert not api_keys.is_query_api_path("/api/eventsx")
