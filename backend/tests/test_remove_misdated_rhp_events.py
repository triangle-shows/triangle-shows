"""
Tests for tools/remove_misdated_rhp_events.py, the cleanup for the RHP year-rollover bug.

The tool deletes production rows, so the selection rule is pinned here: what counts as
proof that a row is a 2027 show stored in 2026, what makes a row uncertain, and what
protects a row outright. Fixtures are trimmed from the live Cat's Cradle listing and the
production feed as of 2026-12-27.

Only the pure functions are exercised. Nothing here touches the network or a database.
"""

import importlib.util
import pathlib
from datetime import date, datetime

import pytest


def _load_tool():
    path = pathlib.Path(__file__).resolve().parent.parent.parent / "tools" / "remove_misdated_rhp_events.py"
    spec = importlib.util.spec_from_file_location("remove_misdated_rhp_events", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


tool = _load_tool()

JUNIPER_URL = "https://catscradle.com/event/juniper/cats-cradle-back-room/carrboro-north-carolina/"
SNOCAPS_URL = "https://catscradle.com/event/snocaps/cats-cradle-presents-at-107-brewer-lane/carrboro-north-carolina/"


def card_html(url, title, date_text, label):
    return f"""
    <div class="col-12 eventWrapper rhpSingleEvent">
      <a class="url" href="{url}"><div class="singleEventDate">{date_text}</div></a>
      <a class="url" href="{url}"><h2 class="rhp-event__title--list">{title}</h2></a>
      <div class="eventVenue"><div class="rhpVenueContent"><a>{label}</a></div></div>
    </div>"""


LISTING = "<html><body>" + "".join([
    card_html(JUNIPER_URL, "Juniper", "Thu, Jan 07", "Cat\u2019s Cradle Back Room"),
    card_html(SNOCAPS_URL, "Snocaps", "Thu, Feb 04", "Cat\u2019s Cradle Presents at 107 Brewer Lane"),
    # A series card has no date and must be skipped, not crash the parse.
    '<div class="eventWrapper rhpEventSeries"><h2>Big Something Series</h2></div>',
]) + "</body></html>"

CARDS = tool.parse_listing(LISTING)
BY_URL = {tool.normalize_url(c.url): c for c in CARDS}


def row(id=1, name="Juniper", day="2026-01-07", slug="cats-cradle-back-room",
        url=JUNIPER_URL, created="2026-12-10 18:00:00", **kw):
    base = {
        "id": id, "venue_id": 9, "slug": slug, "name": name,
        "date": date.fromisoformat(day), "source": "rhp_events", "source_url": url,
        "created_at": datetime.fromisoformat(created) if created else None,
        "is_manually_created": False, "duplicate_of_id": None,
        "is_manual_override": False, "approved_at": None,
    }
    base.update(kw)
    return base


def classify(r, twins=frozenset(), referenced=frozenset()):
    return tool.classify(r, BY_URL, CARDS, set(twins), set(referenced))


class TestParsing:
    def test_reads_dated_cards_and_skips_series(self):
        assert [(c.title, c.month, c.day, c.weekday) for c in CARDS] == [
            ("Juniper", 1, 7, 3), ("Snocaps", 2, 4, 3)
        ]

    @pytest.mark.parametrize("text", ["", "Jan 07", "Thu, Jan 7, 2027", "TBA"])
    def test_only_the_yearless_weekday_form_is_a_card_date(self, text):
        assert tool.parse_card_date(text) is None

    def test_urls_compare_loosely(self):
        assert tool.normalize_url("HTTPS://www.Example.com/event/x/?a=1") == tool.normalize_url("http://example.com/event/x")


class TestDeletes:
    def test_listing_url_and_late_creation_prove_it(self):
        v = classify(row())
        assert v.action == "delete"
        assert v.corrected == date(2027, 1, 7)

    def test_a_stored_twin_a_year_later_is_enough_without_the_listing(self):
        """After the show drops off the listing, the fixed scraper's own row still proves it."""
        r = row(url="https://catscradle.com/event/gone/")
        v = classify(r, twins={(tool.normalize_url(r["source_url"]), date(2027, 1, 7))})
        assert v.action == "delete"

    def test_brewer_lane_show_under_the_main_room_is_deleted_and_says_so(self):
        v = classify(row(name="Snocaps", day="2026-02-04", slug="cats-cradle", url=SNOCAPS_URL))
        assert v.action == "delete"
        assert any("Brewer Lane" in r for r in v.reasons)


class TestNeverDeleted:
    def test_genuine_early_2026_show_is_left_alone(self):
        """Created before it happened, and its URL is not on the 2027 listing."""
        r = row(name="Turnabout", day="2026-01-30", url="https://catscradle.com/event/turnabout-2025/",
                created="2025-11-02 12:00:00")
        assert classify(r).action == "keep"

    def test_reused_url_on_a_real_2026_row_is_only_uncertain(self):
        """Same URL as a 2027 card, but the row was stored before its date: a venue could
        have recycled the slug, so a person decides."""
        v = classify(row(created="2025-12-01 12:00:00"))
        assert v.action == "uncertain"

    def test_creation_on_the_night_itself_is_not_proof(self):
        """created_at is UTC; a late-night first scrape can carry the next day's date."""
        assert classify(row(created="2026-01-08 03:00:00")).action == "uncertain"

    def test_weekday_must_match_the_corrected_year(self):
        """A card printed for 7 Jan on a Wednesday is the 2026 show, not 2027's."""
        cards = tool.parse_listing(card_html(JUNIPER_URL, "Juniper", "Wed, Jan 07", "x"))
        v = tool.classify(row(), {tool.normalize_url(JUNIPER_URL): cards[0]}, cards, set(), set())
        assert v.action != "delete"

    def test_title_match_without_url_match_is_uncertain(self):
        v = classify(row(url="https://catscradle.com/event/something-else/"))
        assert v.action == "uncertain"

    def test_brewer_url_in_main_room_without_evidence_is_uncertain(self):
        r = row(name="Other", day="2026-03-01", slug="cats-cradle",
                url="https://catscradle.com/event/other/cats-cradle-presents-at-107-brewer-lane/x/",
                created="2026-02-01 00:00:00")
        assert classify(r).action == "uncertain"

    def test_other_sources_are_ignored(self):
        assert classify(row(source="manual")).action == "keep"

    @pytest.mark.parametrize("override", [
        {"is_manually_created": True},
        {"duplicate_of_id": 42},
        {"is_manual_override": True},
        {"approved_at": datetime(2026, 12, 1)},
    ], ids=["manual-row", "flagged-duplicate", "live-music-override", "approved"])
    def test_protected_rows_are_only_uncertain(self, override):
        v = classify(row(**override))
        assert v.action == "uncertain"

    def test_a_row_others_point_at_is_protected(self):
        assert classify(row(id=7), referenced={7}).action == "uncertain"


def test_delete_statement_rechecks_every_protection():
    """A row an admin touches between the dry run and --apply must be skipped."""
    sql = " ".join(tool.DELETE_QUERY.split())
    for clause in ("is_manually_created", "duplicate_of_id IS NULL", "is_manual_override",
                   "approved_at IS NULL", "d.duplicate_of_id = e.id", "show_submissions"):
        assert clause in sql
