"""
Tests for tools/remove_slims_repeating_events.py, the cleanup for Slim's repeating bar nights.

The tool deletes production rows, so the selection rule, every protection, the
"has the filtered scraper run" signal, the dry run and the rollback are pinned here.
Links are as Slim's printed them on 2026-12-28.

The pure functions run anywhere. The database tests create and drop a scratch database
and skip cleanly when no Postgres is reachable, like test_migrations.py; CI provides one.
"""

import importlib.util
import io
import os
import pathlib
from datetime import date, datetime, timedelta
from urllib.parse import urlsplit, urlunsplit

import pytest


def _load_tool():
    path = pathlib.Path(__file__).resolve().parent.parent.parent / "tools" / "remove_slims_repeating_events.py"
    spec = importlib.util.spec_from_file_location("remove_slims_repeating_events", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


tool = _load_tool()

TODAY = date(2026, 12, 28)
INDUSTRY = "https://slimsdivebar.com/music-and-events/industry-night/?occ=2026-12-28"
BOLD_CAB = "https://slimsdivebar.com/music-and-events/bold-cab/"
LAST_SCRAPE = datetime(2026, 12, 28, 12, 0)


def row(id=1, name="Industry Night", day="2026-12-28", url=INDUSTRY, slug="slims",
        source="arkon_bar_manager", updated="2026-12-20 12:00:00", **kw):
    base = {
        "id": id, "slug": slug, "name": name, "date": date.fromisoformat(day),
        "source": source, "source_url": url,
        "created_at": datetime(2026, 9, 1), "updated_at": datetime.fromisoformat(updated),
        "is_manually_created": False, "duplicate_of_id": None,
        "is_manual_override": False, "approved_at": None,
    }
    base.update(kw)
    return base


def actions(rows, referenced=frozenset()):
    return {v.row["id"]: v.action for v in tool.select(rows, set(referenced), TODAY)}


# --- Selection ---

class TestSelection:
    def test_a_repeat_link_is_selected_and_a_one_off_is_not(self):
        assert actions([row(id=1), row(id=2, name="Bold Cab", url=BOLD_CAB)]) == {1: "delete"}

    def test_a_repeat_link_with_other_parameters_is_selected(self):
        r = row(url="https://slimsdivebar.com/music-and-events/industry-night/?utm_source=x&occ=2027-01-04")
        assert actions([r]) == {1: "delete"}

    def test_a_one_off_with_other_parameters_is_not(self):
        assert actions([row(url=BOLD_CAB + "?utm_source=newsletter")]) == {}

    @pytest.mark.parametrize("url", [
        "https://slimsdivebar.com/music-and-events/soccer-watch-party/",
        "https://slimsdivebar.com/music-and-events/bold-cab/?occasion=birthday",
        "https://slimsdivebar.com/music-and-events/bold-cab/#occ=2027-01-04",
        None,
    ])
    def test_occ_outside_the_query_string_is_not_a_repeat(self, url):
        assert actions([row(url=url)]) == {}

    def test_today_is_in_and_yesterday_is_out(self):
        rows = [row(id=1, day="2026-12-28"), row(id=2, day="2026-12-27"), row(id=3, day="2034-07-17")]
        assert actions(rows) == {1: "delete", 3: "delete"}

    def test_other_venues_are_never_selected(self):
        assert actions([row(slug="kings")]) == {}

    def test_rows_from_another_source_are_never_selected(self):
        assert actions([row(source="manual")]) == {}


# --- Protections ---

class TestProtections:
    @pytest.mark.parametrize("override, reason", [
        ({"is_manually_created": True}, "added by hand"),
        ({"is_manual_override": True}, "admin live-music override"),
        ({"approved_at": datetime(2026, 12, 1)}, "approved in admin review"),
        ({"duplicate_of_id": 42}, "flagged as duplicate of 42"),
    ], ids=["manual-row", "live-music-override", "approved", "flagged-duplicate"])
    def test_protected_rows_are_kept_with_the_reason(self, override, reason):
        [v] = tool.select([row(**override)], set(), TODAY)
        assert v.action == "keep"
        assert v.reasons == [reason]

    def test_a_row_another_row_or_submission_points_at_is_kept(self):
        """Covers both a duplicate folded into this row and a linked submission: the
        loader puts both kinds of reference in one set."""
        [v] = tool.select([row(id=7)], {7}, TODAY)
        assert v.action == "keep"
        assert v.reasons == ["referenced by another event or a submission"]

    def test_referenced_query_covers_duplicates_and_submissions(self):
        sql = " ".join(tool.REFERENCED_QUERY.split())
        assert "duplicate_of_id" in sql and "show_submissions" in sql

    def test_delete_statement_rechecks_scope_and_every_protection(self):
        """A row an admin touches between the read and --apply must be skipped."""
        sql = " ".join(tool.DELETE_QUERY.split())
        for clause in ("v.slug = %s", "e.source = %s", "e.date >= %s",
                       "is_manually_created", "e.duplicate_of_id IS NULL", "is_manual_override",
                       "approved_at IS NULL", "d.duplicate_of_id = e.id", "show_submissions"):
            assert clause in sql


# --- Has the filtered scraper run? ---

class TestScraperHasRun:
    def last(self, events_found=44, started=LAST_SCRAPE):
        return {"started_at": started, "finished_at": started + timedelta(seconds=20),
                "events_found": events_found}

    def test_no_successful_scrape_is_a_no(self):
        assert tool.scraper_has_run(None, [row()])[0] is False

    def test_old_scraper_rewrote_the_rows_is_a_no(self):
        rows = [row(updated="2026-12-20 00:00:00"), row(id=2, updated="2026-12-28 12:00:05")]
        ok, why = tool.scraper_has_run(self.last(), rows)
        assert ok is False
        assert "wrote 1 of the repeat rows" in why

    def test_a_scrape_that_left_every_row_alone_is_a_yes(self):
        assert tool.scraper_has_run(self.last(), [row(updated="2026-12-28 11:59:59")])[0] is True

    def test_a_scrape_that_found_nothing_proves_nothing(self):
        """The old scraper reports an empty calendar as success and touches no rows."""
        assert tool.scraper_has_run(self.last(events_found=0), [row()])[0] is False


# --- Against a database ---

SCRATCH_DB = "slims_repeats_tool_test"


def _sync_url(url):
    return url.replace("postgresql+asyncpg://", "postgresql://").replace("ssl=require", "sslmode=require")


def _with_database(url, dbname):
    return urlunsplit(urlsplit(url)._replace(path=f"/{dbname}"))


@pytest.fixture
def db():
    """A psycopg2 connection to a throwaway database with the app's schema, dropped afterwards."""
    url = os.getenv("DATABASE_URL")
    if not url:
        pytest.skip("DATABASE_URL is not set")
    try:
        import psycopg2
        from sqlalchemy import create_engine
    except ImportError:
        pytest.skip("psycopg2 or sqlalchemy is not installed")

    admin_url = _with_database(_sync_url(url), "postgres")
    try:
        admin = psycopg2.connect(admin_url, connect_timeout=5)
    except Exception as exc:
        pytest.skip(f"no reachable database: {exc}")
    admin.autocommit = True
    with admin.cursor() as cur:
        cur.execute(f"DROP DATABASE IF EXISTS {SCRATCH_DB} WITH (FORCE)")
        cur.execute(f"CREATE DATABASE {SCRATCH_DB}")

    scratch = _with_database(_sync_url(url), SCRATCH_DB)
    from app.models import Base  # noqa: F401  (registers every table on Base.metadata)
    engine = create_engine(scratch.replace("postgresql://", "postgresql+psycopg2://"))
    Base.metadata.create_all(engine)
    engine.dispose()

    conn = psycopg2.connect(scratch)
    try:
        yield conn
    finally:
        conn.close()
        with admin.cursor() as cur:
            cur.execute(f"DROP DATABASE IF EXISTS {SCRATCH_DB} WITH (FORCE)")
        admin.close()


def seed(conn, scraped_at=LAST_SCRAPE, rows_touched_at=datetime(2026, 12, 20)):
    """Slim's with two deletable repeats, one protected repeat, a one-off and a past repeat,
    plus another venue whose repeat-looking row must survive. Returns {label: id}."""
    with conn.cursor() as cur:
        ids = {}
        for slug in ("slims", "kings"):
            cur.execute(
                "INSERT INTO venues (name, slug, city, size_category, scraper_type, color, created_at, updated_at) "
                "VALUES (%s, %s, 'Raleigh', 'small', 'arkon_bar_manager', '#000000', now(), now()) RETURNING id",
                (slug, slug),
            )
            ids[slug] = cur.fetchone()[0]

        def event(label, venue, day, url, **flags):
            cols = {
                "venue_id": ids[venue], "name": label, "date": day, "source": "arkon_bar_manager",
                "source_url": url, "hash": f"hash-{label}", "status": "on_sale",
                "is_live_music": True, "is_manual_override": False, "is_manually_created": False,
                "created_at": datetime(2026, 9, 1), "updated_at": rows_touched_at,
            }
            cols.update(flags)
            cur.execute(
                f"INSERT INTO events ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))}) RETURNING id",
                list(cols.values()),
            )
            ids[label] = cur.fetchone()[0]

        event("repeat-a", "slims", date(2026, 12, 28), INDUSTRY)
        event("repeat-b", "slims", date(2034, 7, 17),
              "https://slimsdivebar.com/music-and-events/open-mic-with-a-live-band/?occ=2034-07-17")
        event("repeat-approved", "slims", date(2027, 1, 4), INDUSTRY.replace("2026-12-28", "2027-01-04"),
              approved_at=datetime(2026, 12, 1))
        event("one-off", "slims", date(2027, 1, 2), BOLD_CAB)
        event("past-repeat", "slims", date(2026, 12, 21), INDUSTRY.replace("2026-12-28", "2026-12-21"))
        event("other-venue", "kings", date(2027, 1, 4), "https://example.com/x/?occ=2027-01-04")

        if scraped_at is not None:
            cur.execute(
                "INSERT INTO scrape_logs (venue_id, scraper_type, started_at, finished_at, status, "
                "events_found, events_created, events_updated) "
                "VALUES (%s, 'arkon_bar_manager', %s, %s, 'success', 44, 0, 44)",
                (ids["slims"], scraped_at, scraped_at + timedelta(seconds=20)),
            )
    conn.commit()
    return ids


def event_ids(conn):
    with conn.cursor() as cur:
        cur.execute("SELECT id FROM events ORDER BY id")
        ids = {r[0] for r in cur.fetchall()}
    conn.rollback()
    return ids


def run(conn, apply, csv_path=None):
    out, err = io.StringIO(), io.StringIO()
    code = tool.run(conn, apply=apply, today=TODAY, csv_path=csv_path, out=out, err=err)
    return code, out.getvalue(), err.getvalue()


def test_dry_run_changes_nothing_and_lists_both_groups(db, tmp_path):
    ids = seed(db)
    before = event_ids(db)

    code, out, _ = run(db, apply=False, csv_path=str(tmp_path / "rows.csv"))

    assert code == 0
    assert event_ids(db) == before
    assert "--- DELETE: 2 ---" in out
    assert "--- KEPT (matched, but protected; never deleted): 1 ---" in out
    assert f"id={ids['repeat-approved']}" in out and "approved in admin review" in out
    assert "Nothing was changed" in out
    csv_text = (tmp_path / "rows.csv").read_text()
    assert csv_text.count("\nremove,") == 2 and csv_text.count("\nkeep,") == 1


def test_apply_deletes_only_the_unprotected_upcoming_repeats(db):
    ids = seed(db)

    code, out, err = run(db, apply=True)

    assert code == 0, err
    assert "Deleted 2 rows." in out
    remaining = event_ids(db)
    assert ids["repeat-a"] not in remaining and ids["repeat-b"] not in remaining
    for label in ("repeat-approved", "one-off", "past-repeat", "other-venue"):
        assert ids[label] in remaining


@pytest.mark.parametrize("protect", ["duplicate_in", "duplicate_out", "submission", "manual", "override"])
def test_each_protection_holds_against_a_real_database(db, protect):
    ids = seed(db)
    target = ids["repeat-a"]
    with db.cursor() as cur:
        if protect == "duplicate_in":      # another row was folded into this one
            cur.execute("UPDATE events SET duplicate_of_id = %s WHERE id = %s", (target, ids["one-off"]))
        elif protect == "duplicate_out":   # this row was folded into another
            cur.execute("UPDATE events SET duplicate_of_id = %s WHERE id = %s", (ids["one-off"], target))
        elif protect == "submission":
            cur.execute(
                "INSERT INTO show_submissions (status, submitted_by, submitted_at, name, date, "
                "is_live_music, event_id) VALUES ('approved', 'someone', now(), 'x', %s, true, %s)",
                (TODAY, target),
            )
        elif protect == "manual":
            cur.execute("UPDATE events SET is_manually_created = true WHERE id = %s", (target,))
        else:
            cur.execute("UPDATE events SET is_manual_override = true WHERE id = %s", (target,))
    db.commit()

    code, out, err = run(db, apply=True)

    assert code == 0, err
    assert "Deleted 1 rows." in out
    assert target in event_ids(db)


def test_apply_refuses_before_the_filtered_scraper_has_run(db):
    """The last successful scrape rewrote the repeat rows, so it was the old scraper."""
    ids = seed(db, rows_touched_at=LAST_SCRAPE + timedelta(seconds=5))
    before = event_ids(db)

    code, _, err = run(db, apply=True)

    assert code == 1
    assert "Refusing to apply" in err
    assert event_ids(db) == before
    assert ids["repeat-a"] in before


def test_apply_refuses_with_no_successful_scrape(db):
    seed(db, scraped_at=None)
    before = event_ids(db)

    code, _, err = run(db, apply=True)

    assert code == 1 and "no successful Slim's scrape" in err
    assert event_ids(db) == before


def test_count_mismatch_rolls_back_everything(db):
    """A row approved between the read and the delete: the statement skips it, the count
    no longer matches, and the other deletions are rolled back with it."""
    ids = seed(db)
    with db.cursor() as cur:
        cur.execute("UPDATE events SET approved_at = now() WHERE id = %s", (ids["repeat-b"],))
    db.commit()
    before = event_ids(db)

    ok, message = tool.delete_rows(db, [ids["repeat-a"], ids["repeat-b"]], TODAY)

    assert ok is False
    assert "Expected to delete 2 rows but the protections matched 1" in message
    assert event_ids(db) == before
