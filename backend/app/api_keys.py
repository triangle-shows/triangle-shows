"""
Partner API keys: making them, checking them, and limiting what each one may do (#62).

Role: The owner issues keys by hand to a few known partners. There is no sign-up. A key
opens exactly two read endpoints, GET /api/events and GET /api/events/{id}, which stay
closed to everyone else while PUBLIC_QUERY_API_ENABLED is off (its default).
:func:`check_request` is the whole gate; app.api.events applies it to both routes.

How a key travels, and why:

* **Made** by :func:`generate_key`: ``tsk_`` plus 32 random bytes, base64url. The prefix
  makes a leaked key recognisable to a person or a secret scanner.
* **Stored** as its SHA-256 only (see the ApiKey docstring for why not bcrypt). The key
  is shown once at creation and never again.
* **Sent** in ``Authorization: Bearer tsk_...``, and only there. Cloud Run's request log
  and uvicorn's access log both record the full URL, so a key in a query string would be
  written to a log by infrastructure this code does not control. A request that puts one
  there is refused with a 400 and the key is not even looked up.
* **Revoked** by setting ``revoked_at``. Every request looks the key up afresh, with no
  cache, so revocation takes effect on the next request.

Limits, and why they are split in two:

* **Per day, exact.** :func:`record_request` is one conditional upsert that both counts
  the request and refuses it once the day's count reaches the key's limit. It runs in
  Postgres, so two Cloud Run instances share a single exact count with nothing added.
* **Per minute, approximate.** Counted in memory on each instance, because a database
  write per request just to stop a runaway loop is not worth it, and Redis is not worth
  adding for it. With ``max-instances=2`` a partner can therefore reach up to twice the
  minute limit. The daily cap is the one that holds exactly.

Requests refused for any reason are not counted toward usage.

Requires: app.database (async_session), app.models (ApiKey, ApiKeyUsage), app.config.
"""

import hashlib
import logging
import re
import secrets
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import HTTPException, Request, Response
from fastapi.responses import JSONResponse
from urllib.parse import unquote
from sqlalchemy import select, text

from app.config import settings

logger = logging.getLogger(__name__)

# --- Key format ---

KEY_PREFIX = "tsk_"
# Characters of the key, after "tsk_", kept in the clear for display.
DISPLAY_CHARS = 6

DEFAULT_DAILY_LIMIT = 5000
DEFAULT_MINUTE_LIMIT = 60

# Query parameters that look like an attempt to authenticate in the URL. None of them
# is a real parameter of either endpoint, so refusing them costs a correct caller nothing.
URL_KEY_PARAMS = frozenset({"api_key", "apikey", "api-key", "key", "access_token", "token"})

# Every keyed response, and every refusal, carries this. A response that depends on who
# is asking must never be stored by Cloudflare or any other cache: one partner's response
# handed to a caller without a key would make the key pointless.
NO_STORE = {"Cache-Control": "private, no-store"}

# A partner key by shape, the same shape app.redaction removes from logs. Used to refuse a
# key found anywhere in a URL — any query parameter's name or value, or the path — not just
# under the names above. Cloud Run's request log records the full URL and this app cannot
# redact it, so the only defence is to refuse, and to never echo the URL back.
KEY_SHAPE = re.compile(r"tsk_[A-Za-z0-9_-]{16,}")


def url_carries_key(request: Request) -> bool:
    """Whether the request URL holds a partner key, or a parameter named like one."""
    if any(name.lower() in URL_KEY_PARAMS for name in request.query_params.keys()):
        return True
    # Decoded, so %-encoding a key does not slip it past; the raw forms are checked too.
    raw_query = request.url.query or ""
    for text in (request.url.path, unquote(request.url.path), raw_query, unquote(raw_query)):
        if KEY_SHAPE.search(text):
            return True
    return False


def is_query_api_path(path: str) -> bool:
    """GET /api/events and /api/events/{id}, but not the open calendar feed."""
    path = path.rstrip("/")
    if path == "/api/events":
        return True
    return path.startswith("/api/events/") and path != "/api/events/fullcalendar"


async def query_api_middleware(request: Request, call_next):
    """Two rules for every response from the queryable pair, whatever produced it.

    The gate (check_request) runs as a route dependency, so it cannot cover what happens
    outside it: FastAPI's 422 for a malformed id, the handler's own 404, or a 400 for a
    key in the path, which would otherwise come back as a 422 echoing the key as `input`.
    Doing both here means they hold for every status code.

    1. A key anywhere in the URL is refused with 400 before routing, so no handler or
       validator sees it and no response repeats it.
    2. Every response carries Cache-Control: private, no-store. /api/events/fullcalendar
       is not one of these paths and is untouched.

    An unhandled exception's 500 is produced by Starlette outside this middleware and so
    has no header; it also carries no data.
    """
    if not is_query_api_path(request.url.path):
        return await call_next(request)
    if url_carries_key(request):
        logger.info("[api] refused a request with a key in the URL")
        return JSONResponse({"detail": URL_KEY_DETAIL}, status_code=400, headers=NO_STORE)
    response = await call_next(request)
    response.headers["Cache-Control"] = NO_STORE["Cache-Control"]
    return response



def generate_key() -> tuple[str, str, str]:
    """Return a new (key, display_prefix, sha256_hex). Only the last two are stored."""
    key = KEY_PREFIX + secrets.token_urlsafe(32)
    return key, display_prefix(key), hash_key(key)


def display_prefix(key: str) -> str:
    return key[: len(KEY_PREFIX) + DISPLAY_CHARS]


def hash_key(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def bearer_key(authorization: Optional[str]) -> Optional[str]:
    """The key from an ``Authorization: Bearer ...`` header, or None if malformed."""
    if not authorization:
        return None
    scheme, _, value = authorization.strip().partition(" ")
    value = value.strip()
    if scheme.lower() != "bearer" or not value:
        return None
    return value


# --- The key a request authenticated with ---

@dataclass(frozen=True)
class KeyInfo:
    """What the gate needs about a live key. Never carries the key or its hash."""
    id: int
    partner_name: str
    prefix: str
    daily_limit: int
    minute_limit: int


async def lookup_key(session, key: str) -> Optional[KeyInfo]:
    """The live (unrevoked) key matching `key`, or None. Looks it up every time."""
    from app.models import ApiKey

    row = (await session.execute(
        select(ApiKey).where(ApiKey.key_hash == hash_key(key), ApiKey.revoked_at.is_(None))
    )).scalar_one_or_none()
    if row is None:
        return None
    return KeyInfo(
        id=row.id,
        partner_name=row.partner_name,
        prefix=row.prefix,
        daily_limit=row.daily_limit,
        minute_limit=row.minute_limit,
    )


async def create_key(
    session,
    *,
    partner_name: str,
    contact: Optional[str] = None,
    note: Optional[str] = None,
    daily_limit: int = DEFAULT_DAILY_LIMIT,
    minute_limit: int = DEFAULT_MINUTE_LIMIT,
    created_by: Optional[str] = None,
):
    """Create and commit a key. Returns (row, key): the key exists only in this return value.

    The caller shows the key to the owner once and must not log or store it.
    """
    from app.models import ApiKey

    key, prefix, digest = generate_key()
    row = ApiKey(
        partner_name=partner_name,
        contact=contact,
        note=note,
        prefix=prefix,
        key_hash=digest,
        daily_limit=daily_limit,
        minute_limit=minute_limit,
        created_by=created_by,
        created_at=datetime.utcnow(),
    )
    session.add(row)
    await session.commit()
    return row, key


async def revoke_key(session, key_id: int, revoked_by: Optional[str] = None):
    """Revoke a key. Idempotent: revoking a revoked key keeps the first revocation."""
    from app.models import ApiKey

    row = await session.get(ApiKey, key_id)
    if row is None:
        return None
    if row.revoked_at is None:
        row.revoked_at = datetime.utcnow()
        row.revoked_by = revoked_by
        await session.commit()
    return row


# The upsert that counts a request and enforces the daily cap in one statement. The
# WHERE on the DO UPDATE branch makes Postgres skip the update once the cap is reached,
# and a skipped update returns no row — which is how "over the limit" is detected. The
# insert branch always succeeds, which is correct because daily_limit is at least 1.
_RECORD_SQL = text(
    """
    INSERT INTO api_key_usage (key_id, day, requests, last_seen_at)
    VALUES (:key_id, :day, 1, :now)
    ON CONFLICT (key_id, day) DO UPDATE
        SET requests = api_key_usage.requests + 1, last_seen_at = :now
        WHERE api_key_usage.requests < :daily_limit
    RETURNING requests
    """
)


async def record_request(session, info: KeyInfo, now: Optional[datetime] = None) -> bool:
    """Count one request against today's (UTC) usage. False if the daily cap is reached."""
    now = now or datetime.utcnow()
    result = await session.execute(
        _RECORD_SQL,
        {"key_id": info.id, "day": now.date(), "now": now, "daily_limit": info.daily_limit},
    )
    counted = result.first() is not None
    await session.commit()
    return counted


# --- Per-minute limit (per instance) ---

class MinuteLimiter:
    """A fixed one-minute window per key, in this process's memory.

    Not shared between instances; see the module docstring for why that is acceptable.
    The event loop runs one coroutine at a time and this does no awaiting, so it needs no
    lock.
    """

    def __init__(self, clock=time.time):
        self._clock = clock
        self._windows: dict[int, tuple[int, int]] = {}

    def allow(self, key_id: int, limit: int) -> tuple[bool, int]:
        """Count a request. Returns (allowed, seconds until the window resets)."""
        now = self._clock()
        window = int(now // 60)
        retry_after = max(1, 60 - int(now % 60))
        current, count = self._windows.get(key_id, (window, 0))
        if current != window:
            count = 0
        if count >= limit:
            self._windows[key_id] = (window, count)
            return False, retry_after
        self._windows[key_id] = (window, count + 1)
        if len(self._windows) > 1000:
            # Old windows from keys that have gone quiet; never more than a handful.
            self._windows = {k: v for k, v in self._windows.items() if v[0] == window}
        return True, retry_after

    def reset(self) -> None:
        self._windows.clear()


minute_limiter = MinuteLimiter()


def seconds_until_utc_midnight(now: Optional[datetime] = None) -> int:
    now = now or datetime.now(timezone.utc).replace(tzinfo=None)
    tomorrow = datetime(now.year, now.month, now.day) + timedelta(days=1)
    return max(1, int((tomorrow - now).total_seconds()))


# --- The gate ---

CLOSED_DETAIL = (
    "This endpoint needs a partner API key, sent as 'Authorization: Bearer <key>'. "
    "Keys are issued by hand to known partners; there is no registration. "
    "The calendar itself stays open at /api/events/fullcalendar and /feeds/events.ics. "
    "To ask about access, open an issue at "
    "https://github.com/triangle-shows/triangle-shows/issues."
)
URL_KEY_DETAIL = (
    "Send the API key in the 'Authorization: Bearer <key>' header, not in the URL. "
    "URLs are written to server logs, so a key sent there should be treated as exposed: "
    "ask for it to be replaced."
)
INVALID_DETAIL = "The API key is not valid, or has been revoked."


def _refuse(status: int, detail: str, extra: Optional[dict] = None) -> HTTPException:
    return HTTPException(status_code=status, detail=detail, headers={**NO_STORE, **(extra or {})})


async def check_request(request: Request, response: Response) -> Optional[KeyInfo]:
    """Let a request through to the queryable endpoints, or refuse it.

    Order matters, and each step is cheaper than the next:

    1. A key in the URL: 400, before anything else, and never looked up. (query_api_middleware
       normally refuses these first; this is the same check, kept for safety.)
    2. No Authorization header: allowed only if PUBLIC_QUERY_API_ENABLED is on, otherwise
       403 — without touching the database, so a closed endpoint costs nothing.
    3. A key that is malformed, unknown or revoked: 401.
    4. Over the key's minute limit: 429. Checked before the daily count, so a request
       refused here does not use up the day's allowance.
    5. Over the key's daily limit: 429, until UTC midnight.

    Nothing derived from the presented key is ever logged — not even its prefix when it
    fails, since a revoked key's prefix is still a piece of a real key. Successful
    requests are not logged at all; the usage table is their record.
    """
    response.headers.update(NO_STORE)

    if url_carries_key(request):
        logger.info("[api] refused a request with a key in the URL")
        raise _refuse(400, URL_KEY_DETAIL)

    authorization = request.headers.get("authorization")
    if not authorization:
        if settings.PUBLIC_QUERY_API_ENABLED:
            return None
        raise _refuse(403, CLOSED_DETAIL)

    key = bearer_key(authorization)
    if key is None or not key.startswith(KEY_PREFIX):
        raise _refuse(401, INVALID_DETAIL, {"WWW-Authenticate": "Bearer"})

    from app.database import async_session

    async with async_session() as session:
        info = await lookup_key(session, key)
        if info is None:
            logger.info("[api] refused an unknown or revoked key")
            raise _refuse(401, INVALID_DETAIL, {"WWW-Authenticate": "Bearer"})

        allowed, retry_after = minute_limiter.allow(info.id, info.minute_limit)
        if not allowed:
            logger.info(f"[api] minute limit reached for {info.partner_name} ({info.prefix}…)")
            raise _refuse(
                429,
                f"Rate limit reached: {info.minute_limit} requests a minute.",
                {"Retry-After": str(retry_after)},
            )

        if not await record_request(session, info):
            logger.info(f"[api] daily limit reached for {info.partner_name} ({info.prefix}…)")
            raise _refuse(
                429,
                f"Daily limit reached: {info.daily_limit} requests per UTC day.",
                {"Retry-After": str(seconds_until_utc_midnight())},
            )

    request.state.api_key = info
    return info
