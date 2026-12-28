#!/usr/bin/env python3
"""
Removes the upcoming repeating bar nights stored for Slim's. Dry-run unless told otherwise.

Role: One-off cleanup utility, like remove_misdated_rhp_events.py. Not part of the runtime
scrape or serving path, and not something to schedule. Every run is meant to be read by a
person before anything is deleted.

Why this is needed. Slim's calendar lists its weekly and monthly bar nights (industry
night, the live jam, karaoke, card games, the first-Friday patio nights) for years ahead,
and the arkon_bar_manager scraper stored every one: on 2026-12-28, 836 of Slim's 880
upcoming rows, running to July 2034. The scraper now skips them (any listing whose link
carries an `occ` query parameter), but that does not remove the rows already stored, for
two reasons in app/scrapers/manager.py's reconcile:

  * it only considers rows between today and the last date the scrape returned. With the
    repeats filtered out that is the last one-off show (2027-05-23 on 2026-12-28), so the
    ~740 repeat rows after it are never looked at.
  * inside that window, refusing to delete when orphans exceed
    RECONCILE_MAX_ORPHAN_FRACTION (half the stored rows) is exactly what trips: 94 repeat
    rows against 44 one-offs. Reconcile leaves everything in place and logs a warning.

Neither protection should be loosened for this, so the rows are removed here instead.

Run order. Deploy the filtered scraper first, let one Slim's scrape succeed, then run this.
The old scraper re-creates every row this deletes on its next run. --apply refuses until
it can see that a successful scrape has run without touching any of the rows, which only
the filtered scraper does (see `scraper_has_run` for the signal and why it is reliable).

What is deleted. A row is deleted only when all of these hold:

  * it belongs to the venue `slims`, was written by the arkon_bar_manager scraper
    (source), and is dated today (US/Eastern) or later
  * its source_url has an `occ` query parameter, parsed, not substring-matched
  * nothing protects it: not added by hand (is_manually_created), not flagged as a
    duplicate (duplicate_of_id), not the survivor another row was folded into, not linked
    from a show submission, no admin live-music override (is_manual_override), and not
    approved in the admin review queue (approved_at)

Rows that match but are protected are listed as KEPT with the reason and never deleted; a
person decides about those in the admin. Past rows are left alone as history.

Other references to event ids. Favourites live only in each visitor's browser, keyed by
event id with a copy of the event, so a heart on a deleted night keeps its stored copy.
Series overrides are keyed by venue and name, not event id, so they are unaffected.
events.duplicate_of_id and show_submissions.event_id are ON DELETE SET NULL; rows either
points at are protected above, so neither ever changes.

    Usage:
        # look, change nothing
        python tools/remove_slims_repeating_events.py

        # also write every matching row (delete and kept) to a CSV
        python tools/remove_slims_repeating_events.py --csv /tmp/slims-repeats.csv

        # actually delete, after reading the dry-run output
        python tools/remove_slims_repeating_events.py --apply

    Requires DATABASE_URL in the environment, or --database-url. To point at production:

        export DATABASE_URL="$(gcloud secrets versions access latest \\
          --secret=triangle-shows-db-url --project=triangle-shows)"

    Makes no network requests other than to the database.

    Exits 0 when it completes (whether or not anything was found), 1 on a usage or
    connection error or when --apply refuses, 2 if --apply hit a database error or a count
    mismatch (rolled back).
"""

# --- Imports ---

import argparse
import csv
import os
import sys
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Optional
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo


# --- Scope ---

VENUE_SLUG = "slims"
SOURCE = "arkon_bar_manager"
# Arkon Bar Manager's marker on every occurrence of a repeating event. Must match
# app/scrapers/arkon_bar_manager.py; kept local so the tool runs without the app package.
REPEAT_QUERY_PARAM = "occ"
VENUE_TZ = ZoneInfo("America/New_York")


def is_repeat_url(url: Optional[str]) -> bool:
    """True when an event link carries the `occ` query parameter. Same rule as the scraper."""
    if not url:
        return False
    return REPEAT_QUERY_PARAM in parse_qs(urlsplit(url).query, keep_blank_values=True)


# --- Classification ---

@dataclass
class Verdict:
    row: dict
    action: str                      # "delete" or "keep"
    reasons: list[str] = field(default_factory=list)


def protections(row: dict, referenced_ids: set[int]) -> list[str]:
    """Reasons a person, not this tool, must decide about the row. Empty when none."""
    found = []
    if row.get("is_manually_created"):
        found.append("added by hand")
    if row.get("duplicate_of_id") is not None:
        found.append(f"flagged as duplicate of {row['duplicate_of_id']}")
    if row["id"] in referenced_ids:
        found.append("referenced by another event or a submission")
    if row.get("is_manual_override"):
        found.append("admin live-music override")
    if row.get("approved_at") is not None:
        found.append("approved in admin review")
    return found


def select(rows: list[dict], referenced_ids: set[int], today: date) -> list[Verdict]:
    """Every row in scope, each marked delete or keep. Rows out of scope are not returned.

    Pure: everything it needs is passed in, so it is testable offline. The query already
    narrows to the venue, source and date; they are checked again here so the rule lives
    in one readable place and a looser query cannot widen it.
    """
    verdicts = []
    for row in rows:
        if row.get("slug") != VENUE_SLUG or row.get("source") != SOURCE:
            continue
        if row["date"] < today or not is_repeat_url(row.get("source_url")):
            continue
        blockers = protections(row, referenced_ids)
        verdicts.append(Verdict(row=row, action="keep" if blockers else "delete", reasons=blockers))
    return verdicts


def scraper_has_run(last_success: Optional[dict], to_delete: list[dict]) -> tuple[bool, str]:
    """Has the filtered scraper run since its release? Returns (yes, explanation).

    The signal: the most recent successful Slim's scrape found events and did not touch any
    row about to be deleted.

    Why it is reliable. On every successful run the old scraper matches each repeat row it
    lists and rewrites it (ScrapeManager._apply_scraped sets updated_at to now
    unconditionally), so after an old-scraper run every listed repeat row has updated_at
    at or after that run's started_at. Both timestamps come from the app's own
    datetime.utcnow(), so they share a clock. The filtered scraper never returns those
    rows, so it never writes them, and their updated_at stays behind its started_at.

    It fails safe. A repeat row an admin or the reclassifier happened to change after the
    last scrape started also counts as touched and blocks --apply; wait for the next
    scrape and run again. A successful run that found nothing (an empty calendar, which the
    old scraper reports as success) touches nothing, so it is not accepted as evidence.
    Asking for a scrape log after a given date instead would need the deploy time, which
    the database does not record.
    """
    if last_success is None:
        return False, "no successful Slim's scrape is recorded"
    started = last_success["started_at"]
    if not last_success.get("events_found"):
        return False, f"the last successful Slim's scrape ({started}) found no events, which proves nothing"
    touched = [r for r in to_delete if r.get("updated_at") is not None and r["updated_at"] >= started]
    if touched:
        return False, (
            f"the last successful Slim's scrape (started {started}) wrote {len(touched)} of the "
            f"repeat rows, so it was the old scraper (or something else changed them since)"
        )
    return True, f"the last successful Slim's scrape (started {started}) left every repeat row untouched"


# --- Database ---

def to_psycopg_url(url):
    """Translate the app's asyncpg URL into one psycopg2 accepts (see dedupe_past_events.py)."""
    import importlib.util
    import pathlib
    path = pathlib.Path(__file__).resolve().parent / "dedupe_past_events.py"
    spec = importlib.util.spec_from_file_location("dedupe_past_events", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.to_psycopg_url(url)


ROW_QUERY = """
    SELECT e.id, v.slug, e.name, e.date, e.source, e.source_url,
           e.created_at, e.updated_at, e.is_manually_created, e.duplicate_of_id,
           e.is_manual_override, e.approved_at
    FROM events e JOIN venues v ON v.id = e.venue_id
    WHERE v.slug = %s AND e.source = %s AND e.date >= %s
    ORDER BY e.date, e.id
"""

REFERENCED_QUERY = """
    SELECT duplicate_of_id AS id FROM events WHERE duplicate_of_id IS NOT NULL
    UNION
    SELECT event_id AS id FROM show_submissions WHERE event_id IS NOT NULL
"""

LAST_SUCCESS_QUERY = """
    SELECT l.started_at, l.finished_at, l.events_found
    FROM scrape_logs l JOIN venues v ON v.id = l.venue_id
    WHERE v.slug = %s AND l.scraper_type = %s AND l.status = 'success'
    ORDER BY l.started_at DESC
    LIMIT 1
"""

# Re-checks scope and every protection in the statement itself, so a row an admin touched
# between the read and the delete is skipped rather than deleted. The caller compares
# rowcount and rolls back on any difference.
DELETE_QUERY = """
    DELETE FROM events e
    USING venues v
    WHERE e.id = ANY(%s)
      AND v.id = e.venue_id
      AND v.slug = %s
      AND e.source = %s
      AND e.date >= %s
      AND NOT COALESCE(e.is_manually_created, false)
      AND e.duplicate_of_id IS NULL
      AND NOT COALESCE(e.is_manual_override, false)
      AND e.approved_at IS NULL
      AND NOT EXISTS (SELECT 1 FROM events d WHERE d.duplicate_of_id = e.id)
      AND NOT EXISTS (SELECT 1 FROM show_submissions s WHERE s.event_id = e.id)
"""


def load(conn, today):
    import psycopg2.extras
    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(ROW_QUERY, (VENUE_SLUG, SOURCE, today))
        rows = [dict(r) for r in cur.fetchall()]
        cur.execute(REFERENCED_QUERY)
        referenced = {r["id"] for r in cur.fetchall()}
        cur.execute(LAST_SUCCESS_QUERY, (VENUE_SLUG, SOURCE))
        last = cur.fetchone()
    # Reading is done; end the transaction so --apply starts a fresh one.
    conn.rollback()
    return rows, referenced, dict(last) if last else None


def delete_rows(conn, ids: list[int], today: date) -> tuple[bool, str]:
    """Delete exactly `ids`, or nothing. Returns (committed, message)."""
    try:
        with conn.cursor() as cur:
            cur.execute(DELETE_QUERY, (ids, VENUE_SLUG, SOURCE, today))
            deleted = cur.rowcount
        if deleted != len(ids):
            conn.rollback()
            return False, (
                f"Expected to delete {len(ids)} rows but the protections matched {deleted}; "
                f"something changed since the rows were read. Rolled back, nothing deleted."
            )
        conn.commit()
    except Exception as exc:
        conn.rollback()
        return False, f"Database error, rolled back: {exc}"
    return True, f"Deleted {deleted} rows."


# --- Reporting ---

CSV_FIELDS = ["action", "event_id", "date", "title", "source_url", "reason"]


def write_csv(path, verdicts):
    with open(path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=CSV_FIELDS)
        writer.writeheader()
        for v in verdicts:
            writer.writerow({
                "action": "remove" if v.action == "delete" else "keep",
                "event_id": v.row["id"],
                "date": v.row["date"].isoformat(),
                "title": v.row.get("name"),
                "source_url": v.row.get("source_url"),
                "reason": "; ".join(v.reasons),
            })


def report(verdicts, out=sys.stdout):
    to_delete = [v for v in verdicts if v.action == "delete"]
    kept = [v for v in verdicts if v.action == "keep"]

    print(f"--- DELETE: {len(to_delete)} ---", file=out)
    by_name: dict[str, list[date]] = {}
    for v in to_delete:
        by_name.setdefault(v.row.get("name") or "", []).append(v.row["date"])
    for name, dates in sorted(by_name.items(), key=lambda item: (-len(item[1]), item[0])):
        print(f"  {len(dates):>5}  {min(dates)} .. {max(dates)}  {name}", file=out)
    print(file=out)

    print(f"--- KEPT (matched, but protected; never deleted): {len(kept)} ---", file=out)
    for v in kept:
        print(f"  id={v.row['id']:<7} {v.row['date']}  {(v.row.get('name') or '')[:60]}", file=out)
        for reason in v.reasons:
            print(f"      - {reason}", file=out)
    print(file=out)


def run(conn, *, apply: bool, today: date, csv_path: Optional[str] = None, out=sys.stdout, err=sys.stderr) -> int:
    """Everything after connecting. Separate from main() so tests can hand it a database."""
    rows, referenced, last_success = load(conn, today)
    print(f"Loaded {len(rows)} upcoming {VENUE_SLUG} rows from the {SOURCE} scraper.", file=out)
    print(file=out)

    verdicts = select(rows, referenced, today)
    report(verdicts, out)
    to_delete = [v.row for v in verdicts if v.action == "delete"]

    if csv_path:
        write_csv(csv_path, verdicts)
        print(f"Wrote {len(verdicts)} rows to {csv_path}", file=out)

    ran, why = scraper_has_run(last_success, to_delete)
    print(f"Filtered scraper has run: {'yes' if ran else 'no'} ({why})", file=out)

    if not apply:
        print("Nothing was changed. Re-run with --apply once the list above looks right.", file=out)
        return 0
    if not to_delete:
        print("Nothing to delete.", file=out)
        return 0
    if not ran:
        print(
            f"Refusing to apply: {why}. Deploy the scraper that skips repeating listings, "
            f"let one Slim's scrape succeed, then run this again. The old scraper would "
            f"re-create every deleted row.",
            file=err,
        )
        return 1

    ok, message = delete_rows(conn, [r["id"] for r in to_delete], today)
    print(message, file=out if ok else err)
    return 0 if ok else 2


def main():
    parser = argparse.ArgumentParser(
        description="Remove Slim's upcoming repeating bar nights. Dry-run by default."
    )
    parser.add_argument("--apply", action="store_true", help="actually delete the rows marked DELETE")
    parser.add_argument("--csv", help="also write every matching row (delete and kept) to this CSV file")
    parser.add_argument("--database-url", default=os.environ.get("DATABASE_URL"))
    args = parser.parse_args()

    if not args.database_url:
        print("No database URL. Set DATABASE_URL or pass --database-url.", file=sys.stderr)
        return 1

    today = datetime.now(VENUE_TZ).date()
    print(f"Venue  : {VENUE_SLUG} (rows from the {SOURCE} scraper dated {today} or later)")
    print(f"Mode   : {'APPLY (rows will be deleted)' if args.apply else 'DRY RUN (nothing will change)'}")
    print()

    import psycopg2
    try:
        conn = psycopg2.connect(to_psycopg_url(args.database_url))
    except Exception as exc:
        print(f"Could not connect: {exc}", file=sys.stderr)
        return 1
    try:
        return run(conn, apply=args.apply, today=today, csv_path=args.csv)
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
