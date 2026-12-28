import asyncio
import logging
from datetime import date, time

import pytest
from bs4 import BeautifulSoup

import app.scrapers.arkon_bar_manager as arkon_module
from app.scrapers.arkon_bar_manager import ArkonBarManagerScraper, is_repeat_listing


HTML = """
<div class="abm-calendar">
  <article class="abm-event" data-date="2026-09-10">
    <a class="abm-event-flyer" href="/music-and-events/hopscotch/">
      <img src="/uploads/hopscotch.jpg" alt="Hopscotch">
    </a>
    <div class="abm-event-title">
      <a href="/music-and-events/hopscotch/">Bands &amp;amp; Friends</a>
    </div>
    <p class="abm-event-blurb">Doors at six. Free show.</p>
    <span class="abm-meta-row abm-meta-time"><svg></svg><span>6:30 PM - 11:00 PM</span></span>
  </article>
  <article class="abm-event" data-date="not-a-date">
    <div class="abm-event-title"><a href="/bad/">Bad date</a></div>
  </article>
</div>
"""


def test_parses_arkon_calendar_event_fields():
    scraper = ArkonBarManagerScraper("slims", {"url": "https://slims.example/events/"})

    events = scraper._parse_events(BeautifulSoup(HTML, "lxml"), "https://slims.example/events/")

    assert len(events) == 1
    event = events[0]
    assert event.name == "Bands & Friends"
    assert event.date == date(2026, 9, 10)
    assert event.show_time == time(18, 30)
    assert event.ticket_url == "https://slims.example/music-and-events/hopscotch/"
    assert event.image_url == "https://slims.example/uploads/hopscotch.jpg"
    assert event.description == "Doors at six. Free show."
    assert event.source == "arkon_bar_manager"


def test_requires_a_configured_url():
    scraper = ArkonBarManagerScraper("slims", {})

    with pytest.raises(ValueError, match="No URL configured"):
        asyncio.run(scraper.scrape())


class FakeResponse:
    def __init__(self, *, text="", payload=None, status_code=200, headers=None):
        self.text = text
        self._payload = payload
        self.status_code = status_code
        self.headers = headers or {}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self):
        return self._payload


class FakeAsyncClient:
    instance = None

    def __init__(self, **kwargs):
        self.post_calls = []
        FakeAsyncClient.instance = self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        pass

    async def get(self, url):
        return FakeResponse(
            text=HTML.replace(
                '<div class="abm-calendar">',
                '<div class="abm-calendar" data-ajax="/ajax" '
                'data-cursor="first-cursor" data-more="10" '
                'data-last-month="2026-09" data-category="music">',
            )
        )

    async def post(self, url, data):
        self.post_calls.append((url, data))
        return FakeResponse(
            payload={
                "success": True,
                "data": {
                    "html": HTML.replace("2026-09-10", "2026-09-11"),
                    "cursor": "second-cursor",
                    "last_month": "2026-09",
                    "has_more": False,
                },
            }
        )


def test_follows_arkon_cursor_pagination(monkeypatch):
    monkeypatch.setattr(arkon_module.httpx, "AsyncClient", FakeAsyncClient)
    scraper = ArkonBarManagerScraper("slims", {"url": "https://slims.example/events/"})

    events = asyncio.run(scraper.scrape())

    assert [event.date for event in events] == [date(2026, 9, 10), date(2026, 9, 11)]
    assert FakeAsyncClient.instance.post_calls == [
        (
            "https://slims.example/ajax",
            {
                "action": "abm_load_events",
                "cursor": "first-cursor",
                "count": "50",
                "last_month": "2026-09",
                "category": "music",
            },
        )
    ]


def test_missing_calendar_is_a_failed_scrape(monkeypatch):
    async def get_without_calendar(self, url):
        return FakeResponse(text="<html><body>No calendar</body></html>")

    monkeypatch.setattr(FakeAsyncClient, "get", get_without_calendar)
    monkeypatch.setattr(arkon_module.httpx, "AsyncClient", FakeAsyncClient)
    scraper = ArkonBarManagerScraper("slims", {"url": "https://slims.example/events/"})

    with pytest.raises(RuntimeError, match="ABM calendar not found"):
        asyncio.run(scraper.scrape())


class EndlessPaginationClient(FakeAsyncClient):
    async def post(self, url, data):
        self.post_calls.append((url, data))
        page_number = len(self.post_calls)
        return FakeResponse(
            payload={
                "success": True,
                "data": {
                    "html": "",
                    "cursor": f"cursor-{page_number}",
                    "last_month": "2026-09",
                    "has_more": True,
                },
            }
        )


def test_page_limit_is_a_failed_scrape(monkeypatch):
    monkeypatch.setattr(arkon_module.httpx, "AsyncClient", EndlessPaginationClient)
    scraper = ArkonBarManagerScraper("slims", {"url": "https://slims.example/events/"})
    scraper.MAX_PAGES = 2
    scraper.PAGE_DELAY_SECONDS = 0

    with pytest.raises(RuntimeError, match="exceeded the 2-page safety limit"):
        asyncio.run(scraper.scrape())

    assert len(EndlessPaginationClient.instance.post_calls) == 2


class RateLimitedClient(FakeAsyncClient):
    async def post(self, url, data):
        self.post_calls.append((url, data))
        if len(self.post_calls) == 1:
            return FakeResponse(status_code=429, headers={"Retry-After": "0"})
        return FakeResponse(
            payload={
                "success": True,
                "data": {"html": "", "has_more": False},
            }
        )


def test_retries_rate_limited_page(monkeypatch):
    async def no_sleep(delay):
        pass

    monkeypatch.setattr(arkon_module.asyncio, "sleep", no_sleep)
    monkeypatch.setattr(arkon_module.httpx, "AsyncClient", RateLimitedClient)
    scraper = ArkonBarManagerScraper("slims", {"url": "https://slims.example/events/"})

    events = asyncio.run(scraper.scrape())

    assert len(events) == 1
    assert len(RateLimitedClient.instance.post_calls) == 2


# --- Repeating listings ---
#
# Links as Slim's printed them on 2026-12-28. Repeating nights carry ?occ=<date>; one-off
# shows do not.

INDUSTRY = "https://slimsdivebar.com/music-and-events/industry-night/?occ=2026-12-28"
JAM = "https://slimsdivebar.com/music-and-events/open-mic-with-a-live-band/?occ=2026-12-29"
BOLD_CAB = "https://slimsdivebar.com/music-and-events/bold-cab/"


@pytest.mark.parametrize("url, expected", [
    (INDUSTRY, True),
    (JAM, True),
    (BOLD_CAB, False),
    # Another parameter alongside occ, in either order.
    ("https://slimsdivebar.com/music-and-events/industry-night/?utm_source=x&occ=2027-01-04", True),
    ("https://slimsdivebar.com/music-and-events/industry-night/?occ=2027-01-04&ref=cal", True),
    # The parameter's presence is the marker, even with no value.
    ("https://slimsdivebar.com/music-and-events/industry-night/?occ=", True),
    # Other parameters alone are a one-off with tracking on it.
    ("https://slimsdivebar.com/music-and-events/bold-cab/?utm_source=newsletter", False),
    # "occ" in the path, a fragment, or inside another parameter's name or value is not it.
    ("https://slimsdivebar.com/music-and-events/soccer-watch-party/", False),
    ("https://slimsdivebar.com/music-and-events/occult-night/", False),
    ("https://slimsdivebar.com/music-and-events/bold-cab/#occ=2027-01-04", False),
    ("https://slimsdivebar.com/music-and-events/bold-cab/?location=occ", False),
    ("https://slimsdivebar.com/music-and-events/bold-cab/?occasion=birthday", False),
    ("", False),
    (None, False),
])
def test_repeat_marker_is_the_occ_query_parameter(url, expected):
    assert is_repeat_listing(url) is expected


def article(day, name, href):
    return (
        f'<article class="abm-event" data-date="{day}">'
        f'<div class="abm-event-title"><a href="{href}">{name}</a></div></article>'
    )


def calendar_client(first_page, second_page):
    """A client whose landing page and one AJAX page hold the given articles."""

    class Client(FakeAsyncClient):
        async def get(self, url):
            return FakeResponse(text=(
                '<div class="abm-calendar" data-ajax="/ajax" data-cursor="c1" '
                'data-more="10" data-last-month="2026-12" data-category="">'
                + "".join(first_page) + "</div>"
            ))

        async def post(self, url, data):
            self.post_calls.append((url, data))
            return FakeResponse(payload={"success": True, "data": {
                "html": "".join(second_page), "cursor": "c2",
                "last_month": "2027-01", "has_more": False,
            }})

    return Client


def scrape_with(monkeypatch, first_page, second_page):
    async def no_sleep(delay):
        pass

    monkeypatch.setattr(arkon_module.asyncio, "sleep", no_sleep)
    monkeypatch.setattr(arkon_module.httpx, "AsyncClient", calendar_client(first_page, second_page))
    scraper = ArkonBarManagerScraper("slims", {"url": "https://slimsdivebar.com/music-and-events/"})
    return asyncio.run(scraper.scrape())


MIXED_FIRST = [
    article("2026-12-28", "Industry Night", INDUSTRY),
    article("2026-12-29", "Music Bonanza Live Jam", JAM),
    article("2027-01-02", "Bold Cab", BOLD_CAB),
]
MIXED_SECOND = [
    article("2027-01-04", "Industry Night",
            "https://slimsdivebar.com/music-and-events/industry-night/?occ=2027-01-04"),
    article("2027-01-03", "Inky Jepson", "https://slimsdivebar.com/music-and-events/inky-jepson/"),
    article("2027-01-11", "Industry Night",
            "https://slimsdivebar.com/music-and-events/industry-night/?occ=2027-01-11&utm_source=x"),
]


def test_repeating_listings_are_left_out(monkeypatch):
    events = scrape_with(monkeypatch, MIXED_FIRST, MIXED_SECOND)

    assert sorted(e.name for e in events) == ["Bold Cab", "Inky Jepson"]


def test_skipped_names_are_logged_once_with_counts(monkeypatch, caplog):
    caplog.set_level(logging.INFO, logger=arkon_module.__name__)

    scrape_with(monkeypatch, MIXED_FIRST, MIXED_SECOND)

    skipped = [r for r in caplog.records if "repeating listings" in r.getMessage()]
    assert len(skipped) == 1
    assert skipped[0].levelno == logging.INFO
    assert skipped[0].getMessage() == (
        "[ABM] Skipped 4 repeating listings for slims: "
        "Industry Night x3; Music Bonanza Live Jam x1"
    )


def test_nothing_is_logged_as_skipped_when_nothing_repeats(monkeypatch, caplog):
    caplog.set_level(logging.INFO, logger=arkon_module.__name__)

    scrape_with(monkeypatch, [MIXED_FIRST[2]], [MIXED_SECOND[1]])

    assert not [r for r in caplog.records if "repeating listings" in r.getMessage()]


def test_a_one_off_sharing_a_repeats_name_and_date_survives(monkeypatch):
    """Both hash alike; the repeat must not be able to displace the one-off."""
    events = scrape_with(monkeypatch, [
        article("2027-01-04", "Industry Night", BOLD_CAB.replace("bold-cab", "industry-night-special")),
    ], [
        article("2027-01-04", "Industry Night",
                "https://slimsdivebar.com/music-and-events/industry-night/?occ=2027-01-04"),
    ])

    assert [e.source_url for e in events] == [
        "https://slimsdivebar.com/music-and-events/industry-night-special/"
    ]


def test_a_calendar_of_only_repeats_is_a_failed_scrape(monkeypatch):
    """Zero events after filtering most likely means every link gained the marker, so
    fail loudly rather than report Slim's as empty."""
    with pytest.raises(RuntimeError, match="every one was a repeating listing"):
        scrape_with(monkeypatch, MIXED_FIRST[:2], [MIXED_SECOND[0]])


def test_an_empty_calendar_is_still_an_empty_result(monkeypatch):
    """Unchanged behaviour: no listings at all is not the repeat case."""
    assert scrape_with(monkeypatch, [], []) == []
