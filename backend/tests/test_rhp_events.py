"""
Unit tests for app.scrapers.rhp_events — reading support acts from a listing card.

Cat's Cradle's listing page (https://catscradle.com/events/) puts the support line in
`h4.eventSubHeader`, not in any of the `.eventSupport`-style elements the scraper
looked for, so every Cat's Cradle and Cat's Cradle Back Room show was stored with no
support acts. The subheader is read only as a fallback: a card that does carry one
of the dedicated support elements keeps using it.

The card markup below is trimmed from the live listing page, keeping the elements
and classes the parser reads. `_parse_event` is called directly, so no network is
involved.

Run from the backend/ directory:  pytest tests/test_rhp_events.py
"""

from datetime import date

import pytest
from bs4 import BeautifulSoup

from app.scrapers import rhp_events
from app.scrapers.rhp_events import RHPEventsScraper


def _card(title: str, sub_header: str = "", extra: str = "", date_text: str = "Thu, Dec 03") -> str:
    """One `.eventWrapper` listing card, shaped like Cat's Cradle's live markup."""
    return f"""
    <div class="col-12 eventWrapper rhpSingleEvent py-4 px-0 rhp-event__single-event--list">
      <div class="rhp-event-thumb">
        <a class="url" href="https://catscradle.com/event/example/" title="{title}" rel="bookmark">
          <div id="eventDate" class="mb-0 eventMonth singleEventDate text-uppercase">{date_text}</div>
        </a>
      </div>
      <div class="col-12 px-0 eventTitleDiv">
        <h2 class="rhp-event__title--list">{title}</h2>
      </div>
      <div class="col-12 px-0">
        <h4 id="evSubHead" class="eventSubHeader rhp-event__subheader--list">
          {sub_header}
        </h4>
      </div>
      {extra}
      <div class="d-flex align-items-center eventVenue">
        <div class="rhpVenueContent rhp-event__venue-text--list">
          <a class="venueLink" href="https://catscradle.com/venue/cats-cradle/">Cat&#8217;s Cradle</a>
        </div>
      </div>
    </div>
    """


# Harvey Street, Dec 3 2026: the support line lives only in the subheader.
HARVEY_STREET = _card("Harvey Street", "Tobacco Road, Wim Tapley and The Cannons  ")

# Holler Choir, Dec 4 2026: a headline-only show, so the subheader is present but empty.
HOLLER_CHOIR = _card("Holler Choir")

# Hand-made: a card carrying both a dedicated support element and a subheader. The
# dedicated element sits later in the document than the subheader, which is why the
# subheader cannot simply join the same select_one() selector list.
BOTH = _card(
    "Example Headliner",
    "A tagline, not the support acts",
    extra='<div class="eventSupport">Real Support Act</div>',
)


def _scraper() -> RHPEventsScraper:
    return RHPEventsScraper("cats-cradle", {"url": "https://catscradle.com/events/"})


def _parse(html: str):
    wrapper = BeautifulSoup(html, "lxml").select_one(".eventWrapper")
    return _scraper()._parse_event(wrapper, venue_filter=None)


@pytest.mark.parametrize(
    "html, expected",
    [
        (HARVEY_STREET, "Tobacco Road, Wim Tapley and The Cannons"),
        (HOLLER_CHOIR, None),
        (BOTH, "Real Support Act"),
    ],
    ids=["subheader-only", "empty-subheader", "dedicated-element-wins"],
)
def test_support_artists(html, expected):
    event = _parse(html)
    assert event is not None
    assert event.support_artists == expected


def test_subheader_does_not_change_the_headliner():
    event = _parse(HARVEY_STREET)
    assert event.name == "Harvey Street"
    assert event.artist == "Harvey Street"


# --- Year inference ---
#
# The listing cards carry no year: "Thu, Jan 07" is all there is. The parser used to
# assume the current year, so on 27 Dec 2026 every January-May 2027 show on Cat's
# Cradle, Lincoln Theatre and Local 506 was stored in January-May 2026, in the past,
# and the site showed nothing for those venues after New Year's Eve.

DEC_27_2026 = date(2026, 12, 27)


@pytest.mark.parametrize(
    "text, today, expected",
    [
        # Live Cat's Cradle cards seen on 27 Dec 2026.
        ("Wed, Dec 30", DEC_27_2026, date(2026, 12, 30)),
        ("Thu, Jan 07", DEC_27_2026, date(2027, 1, 7)),
        ("Sat, Mar 27", DEC_27_2026, date(2027, 3, 27)),
        ("Sat, May 29", DEC_27_2026, date(2027, 5, 29)),
        # A late-December show still listed in the first days of January is last year's.
        ("Thu, Dec 31", date(2027, 1, 2), date(2026, 12, 31)),
        # No weekday: fall back to "no more than a week past".
        ("Jan 07", DEC_27_2026, date(2027, 1, 7)),
        ("Dec 22", DEC_27_2026, date(2026, 12, 22)),
        # A weekday matching no candidate year degrades to the date-only rule.
        ("Mon, Jan 07", DEC_27_2026, date(2027, 1, 7)),
        # 29 February, which strptime rejects without a leap year to parse against.
        ("Tue, Feb 29", date(2027, 12, 27), date(2028, 2, 29)),
        # Full dates are taken as given.
        ("Thu, Jan 7, 2027", DEC_27_2026, date(2027, 1, 7)),
        ("January 15, 2025", DEC_27_2026, date(2025, 1, 15)),
    ],
)
def test_parse_date_text_infers_year(text, today, expected):
    assert RHPEventsScraper._parse_date_text(text, today=today) == expected


def test_parse_event_dates_january_show_next_year(monkeypatch):
    """End to end through _parse_event, with the clock pinned to 27 Dec 2026."""

    class FrozenDate(date):
        @classmethod
        def today(cls):
            return DEC_27_2026

    monkeypatch.setattr(rhp_events, "date", FrozenDate)
    # Juniper, Cat's Cradle Back Room, Thu 7 Jan 2027, as listed on 27 Dec 2026.
    event = _parse(_card("Juniper", "Redkanoo, The Best of Friends", date_text="Thu, Jan 07"))
    assert event is not None
    assert event.date == date(2027, 1, 7)


# --- Room routing ---
#
# Cat's Cradle's one listing page carries all three of its rooms plus other promoters'
# shows, and the seeded rows split it by the card's venue label. Every Cradle label
# contains "Cat's Cradle", so a room missing from the main room's exclusions is filed
# under the main room: that is what happened to 107 Brewer Lane until it had a row.
#
# The configs come from app.seed.VENUES, not copies, so a seed change that breaks the
# split fails here. Labels are as printed on the live listing on 27 Dec 2026, with the
# site's curly apostrophe.

CRADLE_SLUGS = ("cats-cradle", "cats-cradle-back-room", "cats-cradle-brewer-lane")


def _venue_card(title: str, label: str) -> str:
    return _card(title).replace("Cat&#8217;s Cradle</a>", f"{label}</a>")


def _seeded(slug: str) -> dict:
    from app.seed import VENUES

    return next(v for v in VENUES if v["slug"] == slug)


def _rooms_taking(html: str) -> list[str]:
    """Slugs of the seeded Cradle rows whose scraper would keep this card."""
    wrapper = BeautifulSoup(html, "lxml").select_one(".eventWrapper")
    taken = []
    for slug in CRADLE_SLUGS:
        config = _seeded(slug)["scraper_config"]
        scraper = RHPEventsScraper(slug, config)
        if scraper._parse_event(wrapper, config.get("venue_filter")) is not None:
            taken.append(slug)
    return taken


@pytest.mark.parametrize(
    "label, expected",
    [
        ("Cat\u2019s Cradle", ["cats-cradle"]),
        ("Cat\u2019s Cradle Back Room", ["cats-cradle-back-room"]),
        ("Cat\u2019s Cradle Presents at 107 Brewer Lane", ["cats-cradle-brewer-lane"]),
        # Straight apostrophe, in case the site's typography changes.
        ("Cat's Cradle Presents at 107 Brewer Lane", ["cats-cradle-brewer-lane"]),
        # Other promoters' shows on the same page belong to no Cradle room.
        ("Motorco Music Hall", []),
        ("Haw River Ballroom", []),
    ],
    ids=["main-room", "back-room", "brewer-lane", "brewer-lane-straight-quote", "motorco", "haw-river"],
)
def test_each_card_lands_in_exactly_the_right_room(label, expected):
    assert _rooms_taking(_venue_card("Example Show", label)) == expected


def test_brewer_lane_row_is_seeded_with_carrboro_grouping():
    brewer = _seeded("cats-cradle-brewer-lane")
    main = _seeded("cats-cradle")
    assert brewer["city"] == main["city"] == _seeded("cats-cradle-back-room")["city"]
    assert brewer["capacity"] is None, "no official capacity has been published"
    assert brewer["scraper_type"] == "rhp_events"
    assert brewer["scraper_config"]["url"] == main["scraper_config"]["url"]


def test_venue_filter_not_still_accepts_a_single_string():
    """Older configs, and any admin-created venue, may carry the string form."""
    config = {"url": "x", "venue_filter": "Cat's Cradle", "venue_filter_not": "Back Room"}
    scraper = RHPEventsScraper("cats-cradle", config)
    back_room = BeautifulSoup(
        _venue_card("Example Show", "Cat\u2019s Cradle Back Room"), "lxml"
    ).select_one(".eventWrapper")
    main = BeautifulSoup(_venue_card("Example Show", "Cat\u2019s Cradle"), "lxml").select_one(".eventWrapper")
    assert scraper._parse_event(back_room, "Cat's Cradle") is None
    assert scraper._parse_event(main, "Cat's Cradle") is not None
