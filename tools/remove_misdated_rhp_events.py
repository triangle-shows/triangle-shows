#!/usr/bin/env python3
"""
Removes RHP event rows stored a year early by the year-rollover bug. Dry-run unless told otherwise.

Role: One-off cleanup utility, like dedupe_past_events.py. Not part of the runtime scrape or
serving path, and not something to schedule. Every run is meant to be read by a person
before anything is deleted.

Why this is needed. RHP listing cards print "Thu, Jan 07" with no year, and until the fix
in #137 the scraper assumed the current year. So while the 2026 calendar was current,
every January to May 2027 show at Cat's Cradle, Cat's Cradle Back Room, Lincoln Theatre and
Local 506 was stored on the same month and day in 2026. Those rows sit in the past, where
reconcile deliberately never looks, so the fixed scraper inserts the correct 2027 rows
next to them and the wrong ones stay in the archive for good.

Run order. Deploy #137 first, let one scrape run, then run this. The old scraper re-creates
every row this deletes on its next run (its hash is built from the wrong date, so nothing
matches), and the scraped 2027 rows are one of the two kinds of evidence used below.
--apply refuses to run while no 2027 rows exist for these venues.

What counts as misdated. A row is deleted only when all of these hold:

  * it belongs to one of the four venues, falls in the window (default 2026-01-01 to
    2026-05-31), and was written by the rhp_events scraper
  * its source_url (the venue's own event page, which WordPress keeps unique per show) is
    shown to belong to the show one year later, by either
      - a card on the venue's live listing with that URL whose printed month, day and
        weekday match the stored date plus one year, or
      - a stored row with the same source_url dated exactly one year later
    The weekday matters: 7 Jan 2026 was a Wednesday, 7 Jan 2027 is a Thursday, and the
    card says "Thu", so the card describes the 2027 show.
  * it was first inserted at least two days after its own stored date. A genuine January 2026 show was
    scraped while it was still upcoming, so it was created before it happened. A
    misdated row was created months after "its" date. This guards against a venue
    reusing an old show's URL for a new booking.
  * nothing protects it: not added by hand (is_manually_created), not flagged as a
    duplicate (duplicate_of_id), not the survivor another row was folded into, not linked
    from a show submission, no admin live-music override (is_manual_override), and not
    approved in the admin review queue (approved_at).

Rows that meet some of this but not all are reported as UNCERTAIN and never deleted:
a URL match whose creation time does not prove it, a title match without a URL match, a
protected row, or a row at the main Cat's Cradle room whose URL is a 107 Brewer Lane page.
Everything else is a genuine early-2026 show and is not listed.

Other references to event ids. Favourites live only in each visitor's browser
(localStorage, keyed by event id, with a copy of the event). A deleted row's heart keeps
its stored copy, and the corrected 2027 row has a new id, so it is not hearted
automatically. Series overrides are keyed by venue and name, not event id, so they are
unaffected. events.duplicate_of_id and show_submissions.event_id are ON DELETE SET NULL;
rows either points at are protected above, so neither ever changes.

    Usage:
        # look, change nothing
        python tools/remove_misdated_rhp_events.py

        # also write what it found to a CSV
        python tools/remove_misdated_rhp_events.py --csv /tmp/misdated.csv

        # actually delete, after reading the dry-run output
        python tools/remove_misdated_rhp_events.py --apply

    Requires DATABASE_URL in the environment, or --database-url. To point at production:

        export DATABASE_URL="$(gcloud secrets versions access latest \
          --secret=triangle-shows-db-url --project=triangle-shows)"

    Fetches each venue's public listing page once (three requests, two seconds apart).

    Exits 0 when it completes (whether or not anything was found), 1 on a usage, fetch or
    connection error, 2 if --apply hit a database error or a count mismatch (rolled back).
"""

# --- Imports ---

import argparse
import csv
import os
import re
import sys
import time
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Optional

try:
    import httpx
    from bs4 import BeautifulSoup
except ImportError:  # pragma: no cover - dependencies are in backend/requirements.txt
    print("httpx and beautifulsoup4 are required: pip install -r backend/requirements.txt", file=sys.stderr)
    raise SystemExit(1)


# --- Scope ---

# Venue slug -> the listing page its rows come from. The two Cradle rooms share a page.
TARGET_LISTINGS = {
    "cats-cradle": "https://catscradle.com/events/",
    "cats-cradle-back-room": "https://catscradle.com/events/",
    "lincoln-theatre": "https://www.lincolntheatre.com/events/",
    "local-506": "https://local506.com/events/",
}

# Rows the fixed scraper writes can land here too (#137 moved 107 Brewer Lane shows out of
# the main room), so it is searched for one-year-later twins, never deleted from.
TWIN_ONLY_SLUGS = ("cats-cradle-brewer-lane",)

CREATED_MARGIN = timedelta(days=2)

DEFAULT_START = date(2026, 1, 1)
DEFAULT_END = date(2026, 5, 31)

BREWER_LANE_PATH = "/cats-cradle-presents-at-107-brewer-lane/"

# Same shape as the scraper's BROWSER_HEADERS; kept local so the tool runs from the repo
# root without importing the app package.
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

_WEEKDAYS = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6}
_MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
_CARD_DATE = re.compile(r"^\s*(mon|tue|wed|thu|fri|sat|sun)\w*,?\s+([a-z]{3})\w*\.?\s+(\d{1,2})\s*$", re.I)
_NON_ALNUM = re.compile(r"[^a-z0-9]")


# --- Listing cards ---

@dataclass(frozen=True)
class Card:
    """One show on a live listing page, as printed: no year."""
    url: str
    title: str
    venue_label: str
    month: int
    day: int
    weekday: int

    def describes(self, d: date) -> bool:
        """True when this card's printed month, day and weekday are exactly `d`."""
        return (self.month, self.day, self.weekday) == (d.month, d.day, d.weekday())


def normalize_url(url: Optional[str]) -> str:
    """Compare event-page URLs without caring about scheme, case or a trailing slash."""
    if not url:
        return ""
    url = re.sub(r"^https?://(www\.)?", "", url.strip().lower())
    return url.split("?")[0].split("#")[0].rstrip("/")


def normalize_title(name: Optional[str]) -> str:
    return _NON_ALNUM.sub("", (name or "").lower())


def parse_card_date(text: str) -> Optional[tuple[int, int, int]]:
    """'Thu, Jan 07' -> (1, 7, 3). None for anything else, including a printed year."""
    m = _CARD_DATE.match(text or "")
    if not m:
        return None
    month = _MONTHS.get(m.group(2).lower())
    if not month:
        return None
    return month, int(m.group(3)), _WEEKDAYS[m.group(1).lower()]


def parse_listing(html: str) -> list[Card]:
    """Every dated card on an RHP listing page. Series cards carry no date and are skipped."""
    soup = BeautifulSoup(html, "lxml")
    cards = []
    for wrapper in soup.select(".eventWrapper"):
        link = wrapper.select_one("a.url[href]")
        date_el = wrapper.select_one(".singleEventDate")
        title_el = wrapper.select_one(".rhp-event__title--list, h2, h3")
        if not (link and date_el and title_el):
            continue
        parsed = parse_card_date(date_el.get_text(" ", strip=True))
        if not parsed:
            continue
        venue_el = wrapper.select_one(".rhpVenueContent")
        cards.append(Card(
            url=link["href"],
            title=title_el.get_text(strip=True),
            venue_label=venue_el.get_text(strip=True) if venue_el else "",
            month=parsed[0], day=parsed[1], weekday=parsed[2],
        ))
    return cards


# --- Classification ---

@dataclass
class Verdict:
    row: dict
    action: str            # "delete", "uncertain" or "keep"
    corrected: Optional[date]
    reasons: list[str] = field(default_factory=list)


def one_year_later(d: date) -> Optional[date]:
    try:
        return d.replace(year=d.year + 1)
    except ValueError:
        return None  # 29 February; cannot occur in the 2026 window, but stay total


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


def classify(
    row: dict,
    cards_by_url: dict[str, Card],
    cards: list[Card],
    twin_keys: set[tuple[str, date]],
    referenced_ids: set[int],
) -> Verdict:
    """Decide one row. Pure: everything it needs is passed in, so it is testable offline.

    `twin_keys` holds (normalized source_url, date) for stored rows dated 2027 at the
    target venues and at 107 Brewer Lane.
    """
    stored = row["date"]
    corrected = one_year_later(stored)
    v = Verdict(row=row, action="keep", corrected=corrected)
    if corrected is None or row.get("source") != "rhp_events":
        return v

    url = normalize_url(row.get("source_url"))
    card = cards_by_url.get(url) if url else None
    listing_match = card is not None and card.describes(corrected)
    twin_match = bool(url) and (url, corrected) in twin_keys

    evidence = []
    if listing_match:
        evidence.append(f"live listing has this URL on {card.title!r}, printed for {corrected:%a %d %b %Y}")
    if twin_match:
        evidence.append(f"a stored row has this URL on {corrected}")

    created = row.get("created_at")
    # Two days, not one: created_at is UTC, so a genuine show first scraped late on its
    # own night in Carrboro can carry the next day's date.
    created_after = created is not None and created.date() >= stored + CREATED_MARGIN
    brewer_in_main = row.get("slug") == "cats-cradle" and BREWER_LANE_PATH in url

    if evidence:
        v.reasons.extend(evidence)
        blockers = protections(row, referenced_ids)
        if not created_after:
            when = created.date() if created else "unknown"
            blockers.append(f"created {when}, not clearly after its stored date, so it may be a real 2026 show")
        if blockers:
            v.action = "uncertain"
            v.reasons.extend(blockers)
        else:
            v.action = "delete"
            v.reasons.append(f"first stored {created.date()}, after its stored date")
        if brewer_in_main:
            v.reasons.append("107 Brewer Lane show filed under the main room")
        return v

    # No URL evidence. Look for weaker signs worth a person's eyes, but never delete on them.
    title = normalize_title(row.get("name"))
    title_hits = [c for c in cards if normalize_title(c.title) == title and c.describes(corrected)]
    if title_hits:
        v.action = "uncertain"
        v.reasons.append("title and corrected date match the live listing, but the URL does not")
    if brewer_in_main:
        v.action = "uncertain"
        v.reasons.append("107 Brewer Lane URL under the main room, with no evidence it is misdated")
    if created_after and v.action == "keep":
        v.action = "uncertain"
        v.reasons.append("first stored after its own date, but nothing ties it to a 2027 show")
    if v.action == "uncertain":
        v.reasons.extend(protections(row, referenced_ids))
    return v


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
    SELECT e.id, e.venue_id, v.slug, e.name, e.date, e.source, e.source_url,
           e.created_at, e.is_manually_created, e.duplicate_of_id,
           e.is_manual_override, e.approved_at
    FROM events e JOIN venues v ON v.id = e.venue_id
    WHERE v.slug = ANY(%s) AND e.date >= %s AND e.date <= %s
    ORDER BY v.slug, e.date, e.id
"""

TWIN_QUERY = """
    SELECT e.source_url, e.date
    FROM events e JOIN venues v ON v.id = e.venue_id
    WHERE v.slug = ANY(%s) AND e.date >= %s AND e.date <= %s AND e.source_url IS NOT NULL
"""

REFERENCED_QUERY = """
    SELECT duplicate_of_id AS id FROM events WHERE duplicate_of_id IS NOT NULL
    UNION
    SELECT event_id AS id FROM show_submissions WHERE event_id IS NOT NULL
"""

# Re-checks every protection in the statement itself, so a row an admin touched between
# the dry run and --apply is skipped rather than deleted. The caller compares rowcount.
DELETE_QUERY = """
    DELETE FROM events e
    WHERE e.id = ANY(%s)
      AND e.source = 'rhp_events'
      AND NOT e.is_manually_created
      AND e.duplicate_of_id IS NULL
      AND NOT COALESCE(e.is_manual_override, false)
      AND e.approved_at IS NULL
      AND NOT EXISTS (SELECT 1 FROM events d WHERE d.duplicate_of_id = e.id)
      AND NOT EXISTS (SELECT 1 FROM show_submissions s WHERE s.event_id = e.id)
"""


def load(conn, start, end):
    import psycopg2.extras
    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(ROW_QUERY, (list(TARGET_LISTINGS), start, end))
        rows = cur.fetchall()
        cur.execute(TWIN_QUERY, (
            list(TARGET_LISTINGS) + list(TWIN_ONLY_SLUGS),
            one_year_later(start), one_year_later(end),
        ))
        twins = {(normalize_url(r["source_url"]), r["date"]) for r in cur.fetchall()}
        cur.execute(REFERENCED_QUERY)
        referenced = {r["id"] for r in cur.fetchall()}
    return rows, twins, referenced


# --- Fetching ---

def fetch_cards(urls, pause=2.0):
    cards = []
    with httpx.Client(timeout=30, follow_redirects=True, headers=HEADERS) as client:
        for i, url in enumerate(sorted(set(urls))):
            if i:
                time.sleep(pause)
            resp = client.get(url)
            resp.raise_for_status()
            found = parse_listing(resp.text)
            if not found:
                raise RuntimeError(f"{url} returned no dated cards; the page has changed shape")
            print(f"Listing {url}: {len(found)} dated cards")
            cards.extend(found)
    return cards


# --- Reporting ---

CSV_FIELDS = ["action", "venue", "event_id", "stored_date", "corrected_date", "title", "reason"]


def csv_row(v: Verdict) -> dict:
    return {
        "action": "remove" if v.action == "delete" else v.action,
        "venue": v.row.get("slug"),
        "event_id": v.row.get("id"),
        "stored_date": v.row["date"].isoformat(),
        "corrected_date": v.corrected.isoformat() if v.corrected else "",
        "title": v.row.get("name"),
        "reason": "; ".join(v.reasons),
    }


def write_csv(path, verdicts):
    with open(path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=CSV_FIELDS)
        writer.writeheader()
        for v in verdicts:
            writer.writerow(csv_row(v))


def main():
    parser = argparse.ArgumentParser(
        description="Remove RHP rows stored a year early by the year-rollover bug. Dry-run by default."
    )
    parser.add_argument("--start", default=DEFAULT_START.isoformat(), help="inclusive start (default %(default)s)")
    parser.add_argument("--end", default=DEFAULT_END.isoformat(), help="inclusive end (default %(default)s)")
    parser.add_argument("--apply", action="store_true", help="actually delete the rows marked DELETE")
    parser.add_argument("--csv", help="also write every DELETE and UNCERTAIN row to this CSV file")
    parser.add_argument("--database-url", default=os.environ.get("DATABASE_URL"))
    args = parser.parse_args()

    if not args.database_url:
        print("No database URL. Set DATABASE_URL or pass --database-url.", file=sys.stderr)
        return 1
    try:
        start, end = date.fromisoformat(args.start), date.fromisoformat(args.end)
    except ValueError as exc:
        print(f"Bad date: {exc}", file=sys.stderr)
        return 1
    if start > end or end >= date.today() - timedelta(days=1):
        print("The window must be in the past and start before it ends.", file=sys.stderr)
        return 1

    print(f"Window : {start} .. {end}")
    print(f"Venues : {', '.join(TARGET_LISTINGS)}")
    print(f"Mode   : {'APPLY (rows will be deleted)' if args.apply else 'DRY RUN (nothing will change)'}")
    print()

    try:
        cards = fetch_cards(TARGET_LISTINGS.values())
    except Exception as exc:
        print(f"Could not read a listing: {exc}", file=sys.stderr)
        return 1
    cards_by_url = {normalize_url(c.url): c for c in cards}

    import psycopg2
    try:
        conn = psycopg2.connect(to_psycopg_url(args.database_url))
    except Exception as exc:
        print(f"Could not connect: {exc}", file=sys.stderr)
        return 1

    try:
        rows, twins, referenced = load(conn, start, end)
        print(f"Loaded {len(rows)} rows in the window, {len(twins)} one-year-later rows with a URL.")
        print()

        verdicts = [classify(r, cards_by_url, cards, twins, referenced) for r in rows]
        to_delete = [v for v in verdicts if v.action == "delete"]
        uncertain = [v for v in verdicts if v.action == "uncertain"]

        for title, group in (("DELETE", to_delete), ("UNCERTAIN (never deleted)", uncertain)):
            print(f"--- {title}: {len(group)} ---")
            for v in group:
                print(f"  {v.row['slug']:<22} id={v.row['id']:<6} {v.row['date']} -> {v.corrected}  {(v.row['name'] or '')[:50]}")
                for reason in v.reasons:
                    print(f"      - {reason}")
            print()

        print("--- per venue (delete / uncertain) ---")
        for slug in TARGET_LISTINGS:
            d = sum(1 for v in to_delete if v.row["slug"] == slug)
            u = sum(1 for v in uncertain if v.row["slug"] == slug)
            print(f"  {slug:<22} {d:>4} / {u}")
        print()

        if args.csv:
            write_csv(args.csv, to_delete + uncertain)
            print(f"Wrote {len(to_delete) + len(uncertain)} rows to {args.csv}")

        if not args.apply:
            print("Nothing was changed. Re-run with --apply once the list above looks right.")
            return 0

        if not twins:
            print(
                "Refusing to apply: no 2027 rows exist for these venues, so the fixed scraper "
                "(#137) has not run yet. The old one would re-create every deleted row.",
                file=sys.stderr,
            )
            return 1
        if not to_delete:
            print("Nothing to delete.")
            return 0

        try:
            with conn.cursor() as cur:
                cur.execute(DELETE_QUERY, ([v.row["id"] for v in to_delete],))
                deleted = cur.rowcount
            if deleted != len(to_delete):
                conn.rollback()
                print(
                    f"Expected to delete {len(to_delete)} rows but the protections matched "
                    f"{deleted}; something changed since the rows were read. Rolled back.",
                    file=sys.stderr,
                )
                return 2
            conn.commit()
        except Exception as exc:
            conn.rollback()
            print(f"Database error, rolled back: {exc}", file=sys.stderr)
            return 2
        print(f"Deleted {deleted} rows.")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
