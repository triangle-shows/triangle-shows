"""
Admin writes must come from the admin pages on this site.

Hardening for every state-changing /admin request: when the browser labels a request as
coming from another origin (Sec-Fetch-Site present and not same-origin, or an Origin
that is not one of the site's own), enforce_admin_access refuses it before any handler
runs. Reads are untouched, and so are clients that send neither header.

The site's own origins are ALLOWED_ORIGINS, not the request's Host: production sits
behind a Cloudflare Worker that rewrites Host, and answers on several domains.

No database is touched. Unauthenticated requests stop at require_admin, and the login
route only compares a string.
"""

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from app.config import settings
from app.main import ALLOWED_ORIGINS, app

PASSWORD = "s3cret-for-tests"
REFUSAL = "Admin changes must come from the admin pages on this site."

# Headers a browser sends on the admin UI's own fetches.
SAME_ORIGIN = {"Origin": "https://triangle-shows.net", "Sec-Fetch-Site": "same-origin"}

PRODUCTION_ORIGINS = [o for o in ALLOWED_ORIGINS if o.startswith("https://")]


@pytest.fixture
def client():
    return TestClient(app, raise_server_exceptions=False)


@pytest.fixture(autouse=True)
def password_login(monkeypatch):
    """Access gate off (it would 403 everything first), password login on."""
    monkeypatch.setattr(settings, "CF_ACCESS_TEAM_DOMAIN", "")
    monkeypatch.setattr(settings, "CF_ACCESS_AUD", "")
    monkeypatch.setattr(settings, "ADMIN_PASSWORD", PASSWORD)
    monkeypatch.setattr(settings, "SESSION_SECRET", "test-signing-key")


def _refused(response) -> bool:
    if response.status_code != 403:
        return False
    try:
        return response.json().get("detail") == REFUSAL
    except ValueError:
        return False


def _login(client, headers=None):
    return client.post("/admin/login", json={"password": PASSWORD}, headers=headers or {})


def _admin_writes():
    """Every state-changing route under /admin, with a concrete path."""
    found = []
    for route in app.routes:
        if not isinstance(route, APIRoute) or not route.path.startswith("/admin"):
            continue
        path = route.path
        for name in route.param_convertors:
            path = path.replace("{" + name + "}", "1")
        for method in sorted(route.methods - {"GET", "HEAD"}):
            found.append((method, path))
    return found


ADMIN_WRITES = _admin_writes()


def test_the_route_list_is_not_empty():
    """Guards the parametrized tests below against passing over nothing."""
    assert ("POST", "/admin/login") in ADMIN_WRITES
    assert len(ADMIN_WRITES) > 10


# --- Refused ---

@pytest.mark.parametrize("method,path", ADMIN_WRITES)
def test_every_admin_write_is_refused_cross_site(client, method, path):
    response = client.request(
        method, path, headers={"Origin": "https://elsewhere.example", "Sec-Fetch-Site": "cross-site"}
    )
    assert _refused(response), (response.status_code, response.text)


@pytest.mark.parametrize("fetch_site", ["cross-site", "same-site", "none"])
def test_sec_fetch_site_other_than_same_origin_is_refused(client, fetch_site):
    response = _login(client, {"Sec-Fetch-Site": fetch_site})
    assert _refused(response)


@pytest.mark.parametrize(
    "origin", ["https://elsewhere.example", "null", "http://triangle-shows.net",
               "https://triangle-shows.net.elsewhere.example"],
)
def test_an_origin_that_is_not_the_sites_is_refused(client, origin):
    response = _login(client, {"Origin": origin})
    assert _refused(response)


def test_a_foreign_origin_is_refused_even_when_fetch_site_claims_same_origin(client):
    response = _login(
        client, {"Origin": "https://elsewhere.example", "Sec-Fetch-Site": "same-origin"}
    )
    assert _refused(response)


def test_a_cross_site_write_is_refused_even_with_a_valid_session(client):
    assert _login(client).status_code == 200
    response = client.post(
        "/admin/api/events/1/override",
        json={"is_live_music": True},
        headers={"Sec-Fetch-Site": "cross-site"},
    )
    assert _refused(response)


# --- Allowed ---

@pytest.mark.parametrize("method,path", ADMIN_WRITES)
def test_every_admin_write_still_works_same_origin(client, method, path):
    """Unauthenticated, so the handler answers 401 or 422; what matters is that the
    cross-site check did not answer for it."""
    response = client.request(method, path, headers=SAME_ORIGIN)
    assert not _refused(response), (response.status_code, response.text)


def test_the_login_form_still_logs_in_from_the_browser(client):
    response = _login(client, SAME_ORIGIN)
    assert response.status_code == 200
    assert response.json()["ok"] is True


@pytest.mark.parametrize("origin", PRODUCTION_ORIGINS)
def test_each_of_the_sites_domains_is_accepted_behind_the_host_rewriting_worker(
    client, monkeypatch, origin
):
    """Production: Host is the Cloud Run hostname the Worker rewrote it to, and the
    Origin is whichever public domain the admin is on. Both must be accepted."""
    monkeypatch.setattr(settings, "APP_ENV", "production")
    response = client.post(
        "/admin/login",
        json={"password": PASSWORD},
        headers={"Host": "triangle-shows-abc123-ue.a.run.app",
                 "Origin": origin, "Sec-Fetch-Site": "same-origin"},
    )
    assert response.status_code == 200, response.text


def test_production_does_not_trust_the_request_host(client, monkeypatch):
    monkeypatch.setattr(settings, "APP_ENV", "production")
    response = client.post(
        "/admin/login",
        json={"password": PASSWORD},
        # http, matching the scheme the app sees behind the proxy, so the only thing
        # refusing it is that production does not compare against Host.
        headers={"Host": "elsewhere.example", "Origin": "http://elsewhere.example",
                 "Sec-Fetch-Site": "same-origin"},
    )
    assert _refused(response)


@pytest.mark.parametrize("origin", ["http://localhost:8000", "http://127.0.0.1:8000"])
def test_local_development_is_accepted(client, monkeypatch, origin):
    monkeypatch.setattr(settings, "APP_ENV", "development")
    host = origin.split("://", 1)[1]
    response = client.post(
        "/admin/login",
        json={"password": PASSWORD},
        headers={"Host": host, "Origin": origin, "Sec-Fetch-Site": "same-origin"},
    )
    assert response.status_code == 200, response.text


def test_a_client_sending_neither_header_still_works(client):
    """curl, scripts: no ambient browser cookies to misuse, and they still authenticate."""
    response = _login(client)
    assert response.status_code == 200


@pytest.mark.parametrize("method", ["GET", "HEAD"])
def test_reads_are_never_refused(client, method):
    response = client.request(
        method, "/admin/login",
        headers={"Origin": "https://elsewhere.example", "Sec-Fetch-Site": "cross-site"},
    )
    assert not _refused(response)
    if method == "GET":
        assert response.status_code == 200


def test_paths_outside_admin_are_untouched(client):
    response = client.post(
        "/api/health",
        headers={"Origin": "https://elsewhere.example", "Sec-Fetch-Site": "cross-site"},
    )
    assert not _refused(response)
