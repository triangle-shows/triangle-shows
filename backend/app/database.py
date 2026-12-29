"""
SQLAlchemy async engine and session factory for the Triangle Shows database.

Role: Initialized at startup by main.py (init_db()), then provides get_session() as a
FastAPI dependency for all route handlers that need database access.
Requires: DATABASE_URL env var (async PostgreSQL URL, e.g. postgresql+asyncpg://...) via app.config.
"""

# --- Imports ---
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine, async_sessionmaker
from sqlalchemy.orm import DeclarativeBase

from app.config import settings

# --- Engine and Session Factory ---

# echo=False keeps SQL statements out of production logs; flip to True for debugging queries.
#
# pool_pre_ping=True tests each pooled connection with a round trip when it is checked out,
# and reconnects if the server has closed it (issue #78). The pool is not empty on a live
# instance: startup's seed_venues() and every request leave connections in it. While the
# instance sits idle, Neon can close them: its compute suspends when idle, and a restart or
# its pooler can drop them too. Without the ping, the next request is handed a dead
# connection and fails within milliseconds with asyncpg's "connection is closed", and a
# scheduled POST /api/scrape is lost the same way. tests/test_stale_pool_connections.py
# reproduces this by terminating the app's server connections between requests.
#
# The ping is safe behind a PgBouncer-style pooler in transaction mode, such as Neon's
# pooled endpoint: SQLAlchemy's asyncpg dialect wraps it in its own transaction for that
# reason. Chosen over the alternatives:
# - pool_recycle retires connections by age, not by whether they still work, so it misses a
#   drop sooner than the chosen age and churns connections that are fine.
# - NullPool connects afresh (TCP, TLS, auth) for every session: that cost on every request,
#   rather than one round trip, and nothing gained here over the ping.
engine = create_async_engine(settings.DATABASE_URL, echo=False, pool_pre_ping=True)

# expire_on_commit=False prevents lazy-load errors after commit in async context
async_session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


# --- ORM Base ---

class Base(DeclarativeBase):
    """Shared declarative base for all ORM models (Venue, Event, ScrapeLog)."""
    pass


# --- FastAPI Dependency ---

async def get_session() -> AsyncSession:
    """Yield an async database session; used as a FastAPI dependency via Depends(get_session)."""
    async with async_session() as session:
        yield session


# --- Database Initialization ---

async def init_db():
    """Create all tables defined on Base.metadata if they don't already exist.

    Called once at application startup in main.py. Alembic handles schema migrations
    for production; this is a fallback for fresh environments and local dev.
    """
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
