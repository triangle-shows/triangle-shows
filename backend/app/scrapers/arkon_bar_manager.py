"""Scraper for the Arkon Bar Manager WordPress calendar used by Slim's.

Repeating nights are left out. The calendar lists every weekly and monthly bar night
(industry night, the live jam, karaoke, card games) for years ahead, which on 2026-12-28
was 836 of Slim's 880 upcoming listings, running to July 2034. The venue's software marks
each of those with an `occ` query parameter naming the occurrence date
(`/music-and-events/industry-night/?occ=2026-12-28`), and leaves it off one-off shows
(`/music-and-events/bold-cab/`). That marker, not a list of names, is what decides: a new
repeating night drops out without a code change, and a one-off that happens to share a
name with a bar night stays in.

What gets skipped is logged once per scrape, by name and count, so a real run of shows
that the venue happened to set up as a repeating event can still be spotted.
"""

import asyncio
import logging
from collections import Counter
from datetime import date
from urllib.parse import parse_qs, urljoin, urlsplit

import httpx
from bs4 import BeautifulSoup

from app.scrapers.base import BaseScraper, BROWSER_HEADERS, ScrapedEvent
from app.scrapers.html_text import clean_html_text


logger = logging.getLogger(__name__)

# The query parameter Arkon Bar Manager puts on every occurrence of a repeating event.
REPEAT_QUERY_PARAM = "occ"


def is_repeat_listing(url: str | None) -> bool:
    """True when an event link carries the `occ` parameter of a repeating event.

    Parsed rather than substring-matched, so a path or another parameter that merely
    contains the letters "occ" (`/soccer-watch-party/`, `?location=...`) is not caught.
    A blank value still counts: the parameter's presence is the marker.
    """
    if not url:
        return False
    return REPEAT_QUERY_PARAM in parse_qs(urlsplit(url).query, keep_blank_values=True)


class ArkonBarManagerScraper(BaseScraper):
    """Parse the initial ABM calendar and follow its cursor-based pagination."""

    # Events asked for per AJAX request. The calendar's own button asks for 10
    # (data-more); the endpoint answered a request for 100 with 50 on 2026-12-28, so 50 is
    # its cap. Asking for more cuts Slim's ~880 listings from ~88 paced requests to ~18
    # without changing what is fetched: pagination still runs until the endpoint says
    # has_more is false. If the venue lowers the cap, the scrape just takes more pages.
    PAGE_SIZE = 50

    # A generous guard against a broken endpoint (5,000 listings at PAGE_SIZE, 1,000 even
    # if the cap falls back to 10). Hitting it is a failed scrape, never a silently
    # incomplete one.
    MAX_PAGES = 100
    MAX_RATE_LIMIT_RETRIES = 3
    PAGE_DELAY_SECONDS = 0.5

    async def scrape(self) -> list[ScrapedEvent]:
        url = self.config.get("url", "")
        if not url:
            raise ValueError(f"No URL configured for {self.venue_slug}")

        async with httpx.AsyncClient(
            timeout=30, follow_redirects=True, headers=BROWSER_HEADERS
        ) as client:
            response = await client.get(url)
            response.raise_for_status()
            soup = BeautifulSoup(response.text, "lxml")
            calendar = soup.select_one(".abm-calendar")
            if calendar is None:
                raise RuntimeError(f"ABM calendar not found for {self.venue_slug}")

            events = self._parse_events(calendar, url)
            ajax_url = calendar.get("data-ajax", "")
            cursor = calendar.get("data-cursor", "")
            last_month = calendar.get("data-last-month", "")
            category = calendar.get("data-category", "")

            for _ in range(self.MAX_PAGES):
                if not ajax_url or not cursor:
                    break
                page = await self._fetch_page(
                    client,
                    urljoin(url, ajax_url),
                    {
                        "action": "abm_load_events",
                        "cursor": cursor,
                        "count": str(self.PAGE_SIZE),
                        "last_month": last_month,
                        "category": category,
                    },
                )
                payload = page.json()
                data = payload.get("data", {}) if payload.get("success") else {}
                if not data:
                    break

                events.extend(
                    self._parse_events(BeautifulSoup(data.get("html", ""), "lxml"), url)
                )
                if not data.get("has_more"):
                    break

                next_cursor = data.get("cursor", "")
                if not next_cursor or next_cursor == cursor:
                    logger.warning("[ABM] Pagination cursor did not advance for %s", self.venue_slug)
                    break
                cursor = next_cursor
                last_month = data.get("last_month", last_month)
            else:
                raise RuntimeError(
                    f"ABM pagination for {self.venue_slug} exceeded the "
                    f"{self.MAX_PAGES}-page safety limit"
                )

        # Split before deduplicating. The dedup key is venue, date and title, so a
        # one-off that shares a bar night's name and date would otherwise be at the mercy
        # of whichever of the two was parsed last.
        repeats = {e.hash: e for e in events if is_repeat_listing(e.source_url)}
        kept = list({e.hash: e for e in events if not is_repeat_listing(e.source_url)}.values())
        skipped = Counter(event.name for event in repeats.values())
        if skipped:
            logger.info(
                "[ABM] Skipped %s repeating listings for %s: %s",
                sum(skipped.values()),
                self.venue_slug,
                "; ".join(f"{name} x{count}" for name, count in sorted(
                    skipped.items(), key=lambda item: (-item[1], item[0])
                )),
            )
        if repeats and not kept:
            # Every listing on the calendar carried the repeat marker. Slim's books
            # one-off shows most weeks, so that is far likelier to mean the venue's
            # software started marking every link than that the calendar holds only bar
            # nights. Failing keeps the stored calendar as it is and puts the run in
            # scrape_logs as failed, where someone will look, instead of a quiet
            # "0 found" success.
            raise RuntimeError(
                f"ABM calendar for {self.venue_slug} listed {len(repeats)} events and every "
                f"one was a repeating listing ({REPEAT_QUERY_PARAM}=); refusing to report "
                f"an empty calendar"
            )
        logger.info("[ABM] Found %s events for %s", len(kept), self.venue_slug)
        return kept

    async def _fetch_page(self, client: httpx.AsyncClient, url: str, data: dict):
        """Pace pagination and retry a bounded number of rate-limited requests."""
        for attempt in range(self.MAX_RATE_LIMIT_RETRIES + 1):
            await asyncio.sleep(self.PAGE_DELAY_SECONDS)
            response = await client.post(url, data=data)
            if response.status_code != 429:
                response.raise_for_status()
                return response
            if attempt == self.MAX_RATE_LIMIT_RETRIES:
                response.raise_for_status()

            retry_after = response.headers.get("Retry-After", "")
            try:
                delay = float(retry_after)
            except ValueError:
                delay = 2**attempt
            await asyncio.sleep(max(delay, 1))

        raise RuntimeError("ABM pagination retry loop exited unexpectedly")

    def _parse_events(self, soup: BeautifulSoup, base_url: str) -> list[ScrapedEvent]:
        events = []
        for article in soup.select("article.abm-event[data-date]"):
            title = article.select_one(".abm-event-title a")
            if title is None:
                continue
            try:
                event_date = date.fromisoformat(article.get("data-date", ""))
            except ValueError:
                continue

            name = title.get_text(" ", strip=True)
            if not name:
                continue
            event_url = urljoin(base_url, title.get("href", ""))
            time_element = article.select_one(".abm-meta-time > span")
            time_text = time_element.get_text(" ", strip=True) if time_element else ""
            blurb = article.select_one(".abm-event-blurb")
            image = article.select_one(".abm-event-flyer img")

            events.append(
                ScrapedEvent(
                    name=name,
                    date=event_date,
                    venue_slug=self.venue_slug,
                    source="arkon_bar_manager",
                    artist=name,
                    show_time=self.parse_time(time_text),
                    ticket_url=event_url,
                    image_url=urljoin(base_url, image.get("src", "")) if image else None,
                    description=clean_html_text(blurb.get_text(" ", strip=True)) if blurb else None,
                    source_url=event_url,
                    status="on_sale",
                )
            )
        return events
