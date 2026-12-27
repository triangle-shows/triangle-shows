"""Tests for marking several events live or non-live in one request (#135).

The promise the bulk endpoint makes is narrow and worth pinning: a bulk mark means
exactly what the same single marks, made one at a time, would. That is what lets the
admin reason about it without learning a second set of rules — in particular, that each
event gets its own manual override (so a series rule or a later scrape cannot undo it)
and that nothing here creates a series rule.

The handlers are called with a stand-in session, as test_admin_manual_edit.py does, so
the file runs in CI's unit-test step before any schema exists. The HTTP tests go through
TestClient with get_session overridden, which exercises the real auth dependency, body
validation and routing without a database.
"""

import asyncio
from datetime import date, datetime

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.api import admin
from app.api.admin import (
    MAX_BULK_IDS,
    BulkOverrideBody,
    OverrideBody,
    bulk_override,
    set_override,
)
from app.config import settings
from app.database import get_session
from app.main import app
from app.models import Event


def run(coro):
    return asyncio.run(coro)


# --- Stand-ins ---------------------------------------------------------------


class _Session:
    """Answers get() by id and execute() with every stored event whose id was asked for.

    execute() does not parse the statement; it returns the events whose ids appear in the
    IN list, which it reads from the compiled statement's parameters.
    """

    def __init__(self, events=()):
        self.events = {e.id: e for e in events}
        self.commits = 0
        self.executed = 0

    async def get(self, model, pk):
        return self.events.get(pk)

    async def execute(self, statement, *a, **kw):
        self.executed += 1
        params = statement.compile().params
        wanted = set()
        for value in params.values():
            if isinstance(value, (list, tuple)):
                wanted.update(value)
        rows = [e for i, e in self.events.items() if i in wanted]

        class _Scalars:
            def all(self_inner):
                return rows

        class _Result:
            def scalars(self_inner):
                return _Scalars()

        return _Result()

    async def commit(self):
        self.commits += 1


def _event(id, **kw):
    e = Event()
    e.id = id
    e.venue_id = kw.get("venue_id", 1)
    e.name = kw.get("name", f"Show {id}")
    e.date = kw.get("date", date(2026, 10, 1))
    e.is_live_music = kw.get("is_live_music", False)
    e.is_manual_override = kw.get("is_manual_override", False)
    e.classification_reason = kw.get("classification_reason", "keyword: trivia")
    e.approved_at = kw.get("approved_at")
    e.duplicate_of_id = kw.get("duplicate_of_id")
    return e


FIELDS = ("is_live_music", "is_manual_override", "classification_reason")


# --- Same meaning as the single mark -----------------------------------------


@pytest.mark.parametrize("is_live", [True, False])
def test_a_bulk_mark_leaves_each_event_as_a_single_mark_would(is_live):
    """The core promise. Two identical events, one marked singly and one in bulk, must end
    up indistinguishable in every field the override touches."""
    single = _event(1, is_live_music=not is_live)
    bulk = _event(2, is_live_music=not is_live)

    run(set_override(1, OverrideBody(is_live_music=is_live), session=_Session([single])))
    run(bulk_override(BulkOverrideBody(event_ids=[2], is_live_music=is_live),
                      session=_Session([bulk])))

    for field in FIELDS:
        assert getattr(bulk, field) == getattr(single, field), field
    assert bulk.is_live_music is is_live
    assert bulk.is_manual_override is True, "without this a re-scrape would undo it"
    assert bulk.classification_reason == "manual"
    assert isinstance(bulk.approved_at, datetime), "a hand mark is also the review"
    assert single.approved_at is not None


def test_every_selected_event_is_marked():
    events = [_event(i) for i in (1, 2, 3)]
    session = _Session(events)

    out = run(bulk_override(BulkOverrideBody(event_ids=[1, 2, 3], is_live_music=True),
                            session=session))

    assert all(e.is_live_music and e.is_manual_override for e in events)
    assert out["updated"] == [1, 2, 3]
    assert out["missing"] == []
    assert out["is_live_music"] is True


def test_events_not_selected_are_untouched():
    """Bulk is per event, not a series rule: a sibling with the same name stays as it was."""
    picked = _event(1, name="Trivia Night")
    sibling = _event(2, name="Trivia Night")
    session = _Session([picked, sibling])

    run(bulk_override(BulkOverrideBody(event_ids=[1], is_live_music=True), session=session))

    assert picked.is_live_music is True
    assert sibling.is_live_music is False
    assert sibling.is_manual_override is False
    assert sibling.approved_at is None


def test_an_existing_override_can_be_flipped_in_bulk():
    """The single endpoint accepts a row that is already overridden, so bulk does too."""
    e = _event(1, is_live_music=True, is_manual_override=True, classification_reason="manual")

    run(bulk_override(BulkOverrideBody(event_ids=[1], is_live_music=False),
                      session=_Session([e])))

    assert e.is_live_music is False
    assert e.is_manual_override is True


def test_it_does_not_reclassify_or_touch_series_rules():
    """One query to load the rows and one commit. A reclassify_all() here would be the sign
    of a series-style action, and would also be a needless full-table pass."""
    session = _Session([_event(1), _event(2)])

    run(bulk_override(BulkOverrideBody(event_ids=[1, 2], is_live_music=True), session=session))

    assert session.executed == 1
    assert session.commits == 1


# --- Missing ids and partial failure -----------------------------------------


def test_missing_ids_are_skipped_and_reported():
    """An event can be deleted, or dropped by a scrape, between the page loading and the
    click. The rest of the selection still reflects the admin's intent."""
    present = _event(1)
    session = _Session([present])

    out = run(bulk_override(BulkOverrideBody(event_ids=[1, 99, 98], is_live_music=True),
                            session=session))

    assert present.is_live_music is True
    assert out["updated"] == [1]
    assert out["missing"] == [99, 98]
    assert session.commits == 1


def test_all_missing_is_not_an_error():
    session = _Session([])

    out = run(bulk_override(BulkOverrideBody(event_ids=[5], is_live_music=False),
                            session=session))

    assert out["updated"] == []
    assert out["missing"] == [5]


def test_repeated_ids_are_counted_once():
    e = _event(1)

    out = run(bulk_override(BulkOverrideBody(event_ids=[1, 1, 1], is_live_music=True),
                            session=_Session([e])))

    assert out["updated"] == [1]


def test_every_row_shares_one_commit():
    """All found rows are written in one commit, so a database failure applies none of
    them rather than an arbitrary prefix of the selection."""
    class _Failing(_Session):
        async def commit(self):
            raise RuntimeError("db down")

    events = [_event(1), _event(2)]
    with pytest.raises(RuntimeError):
        run(bulk_override(BulkOverrideBody(event_ids=[1, 2], is_live_music=True),
                          session=_Failing(events)))


# --- Request body limits -----------------------------------------------------


def test_an_empty_selection_is_refused():
    with pytest.raises(ValidationError):
        BulkOverrideBody(event_ids=[], is_live_music=True)


def test_the_size_limit_is_enforced():
    BulkOverrideBody(event_ids=list(range(MAX_BULK_IDS)), is_live_music=True)
    with pytest.raises(ValidationError):
        BulkOverrideBody(event_ids=list(range(MAX_BULK_IDS + 1)), is_live_music=True)


def test_the_limit_covers_a_full_page_of_the_queue():
    """"select all" on a page the list endpoint returned by default must fit in one request."""
    import inspect

    default_limit = inspect.signature(admin.admin_events).parameters["limit"].default.default
    assert MAX_BULK_IDS >= default_limit


def test_the_flag_is_required():
    with pytest.raises(ValidationError):
        BulkOverrideBody(event_ids=[1])


# --- Over HTTP: auth, CSRF shape, routing ------------------------------------


@pytest.fixture
def http(monkeypatch):
    """A client with the origin gate off, a password configured, and a stand-in session.

    Yields (client, session). TestClient is used without its context manager so the
    lifespan handler (migrations, seeding) does not run.
    """
    monkeypatch.setattr(settings, "CF_ACCESS_TEAM_DOMAIN", "")
    monkeypatch.setattr(settings, "CF_ACCESS_AUD", "")
    monkeypatch.setattr(settings, "ADMIN_PASSWORD", "pw")
    session = _Session([_event(1), _event(2)])

    async def _fake_session():
        yield session

    app.dependency_overrides[get_session] = _fake_session
    try:
        yield TestClient(app), session
    finally:
        app.dependency_overrides.pop(get_session, None)


URL = "/admin/api/events/bulk-override"


def _login(client):
    assert client.post("/admin/login", json={"password": "pw"}).status_code == 200


def test_an_unauthenticated_request_is_refused(http):
    client, session = http

    r = client.post(URL, json={"event_ids": [1], "is_live_music": True})

    assert r.status_code == 401
    assert session.commits == 0
    assert session.events[1].is_manual_override is False


def test_a_forged_cookie_is_refused(http):
    client, session = http
    client.cookies.set(admin.COOKIE_NAME, "not-a-signed-token", path="/admin")

    r = client.post(URL, json={"event_ids": [1], "is_live_music": True})

    assert r.status_code == 401
    assert session.commits == 0


def test_a_logged_in_admin_can_mark_in_bulk(http):
    client, session = http
    _login(client)

    r = client.post(URL, json={"event_ids": [1, 2, 3], "is_live_music": True})

    assert r.status_code == 200
    assert r.json()["updated"] == [1, 2]
    assert r.json()["missing"] == [3]
    assert session.events[1].is_live_music is True
    assert session.events[2].is_manual_override is True


def test_a_form_encoded_post_is_refused(http):
    """A cross-site HTML form can only send form encodings. Requiring a JSON body, as every
    admin write does, is half of the CSRF protection (SameSite=Lax is the other half)."""
    client, session = http
    _login(client)

    r = client.post(URL, data={"event_ids": "1", "is_live_music": "true"})

    assert r.status_code == 422
    assert session.commits == 0


def test_an_oversized_request_is_refused_over_http(http):
    client, session = http
    _login(client)

    r = client.post(URL, json={"event_ids": list(range(MAX_BULK_IDS + 1)),
                               "is_live_music": True})

    assert r.status_code == 422
    assert session.commits == 0


def test_the_session_cookie_is_samesite_lax(http):
    client, _ = http
    r = client.post("/admin/login", json={"password": "pw"})
    assert "samesite=lax" in r.headers["set-cookie"].lower()


def test_the_origin_gate_covers_the_bulk_route(monkeypatch, http):
    """With Cloudflare Access configured, a tokenless request is stopped by the middleware
    before any handler — the bulk route included, even with a valid password session."""
    client, session = http
    _login(client)
    monkeypatch.setattr(settings, "CF_ACCESS_TEAM_DOMAIN", "team.cloudflareaccess.com")
    monkeypatch.setattr(settings, "CF_ACCESS_AUD", "aud123")

    r = client.post(URL, json={"event_ids": [1], "is_live_music": True})

    assert r.status_code == 403
    assert session.commits == 0


# --- Dashboard wiring --------------------------------------------------------


class TestDashboardWiring:
    """Structural guards over the JS in admin_ui.py, which nothing type-checks.
    Behaviour of the selection logic itself is covered in frontend/tests/admin_select.test.js."""

    @pytest.fixture(scope="class")
    def html(self):
        from app.admin_ui import ADMIN_HTML
        return ADMIN_HTML

    def test_the_dashboard_calls_the_bulk_route(self, html):
        assert "'/admin/api/events/bulk-override'" in html

    def test_the_client_limit_matches_the_server(self, html):
        assert f"const BULK_MAX = {MAX_BULK_IDS};" in html

    def test_the_help_text_explains_bulk_marking(self, html):
        assert "Marking several at once" in html
        assert "<i>not</i> a series rule" in html
