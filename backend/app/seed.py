"""
Idempotently inserts or updates all 21 Triangle-area venues into the database.

Role: Called once at application startup (from main.py) before the scheduler
begins. Runs after init_db() so the schema is guaranteed to exist. Also
removable discontinued venues so stale data doesn't accumulate.
Requires: DATABASE_URL env var (via config.py), app.database, app.models.
"""

# --- Imports ---
import asyncio
import logging
from sqlalchemy import select
from app.database import async_session, init_db
from app.models import Venue

logger = logging.getLogger(__name__)

# --- Venue Definitions ---
# Each dict maps directly to Venue model columns.
# scraper_type determines which scraper class handles the venue.
# scraper_config passes venue-specific options (URL, filters, account IDs) to that scraper.
# color is the hex used by the FullCalendar frontend to distinguish venues by city.
#
# Scraper → venue mapping (as of 2026-12-27 — update when venues are added/changed):
#   ticketmaster      Koka Booth Amphitheatre, Red Hat Amphitheater, DPAC, The Ritz
#   rhp_events        Lincoln Theatre, Cat's Cradle, Cat's Cradle Back Room,
#                     Cat's Cradle – 107 Brewer Lane, Local 506
#   motorco           Motorco Music Hall
#   eventprime        Kings
#   tribe_events      The Cave
#   venuepilot        Haw River Ballroom, Rubies on Five Points, Stanczyks, The Pinhook
#   squarespace       Neptune's Parlour, Boom Club
#   mec               Shadowbox Studio
#   arkon_bar_manager Slim's
#   eventon           Bowstring Brewyard Raleigh
#   tickpick_organizer Chapel of Bones
#   webflow_cms       Pour House
#   instantseats      Sharp 9 Gallery
#   duke_bedework     Duke Arts
VENUES = [
    # Phase 1: Ticketmaster venues
    {
        "name": "Koka Booth Amphitheatre",
        "slug": "koka-booth",
        "city": "Raleigh",
        "capacity": 7000,
        "size_category": "large",
        "website": "https://www.boothamphitheatre.com/",
        "ticketmaster_venue_id": "KovZpZAIAnkA",
        "scraper_type": "ticketmaster",
        "color": "#5a2892",  # amethyst
    },
    {
        "name": "Red Hat Amphitheater",
        "slug": "red-hat",
        "city": "Raleigh",
        "capacity": 6000,
        "size_category": "large",
        "website": "https://redhatamphitheater.com/",
        "ticketmaster_venue_id": "KovZpZAdEEvA",
        "scraper_type": "ticketmaster",
        "color": "#8b2d3c",  # ruby (Raleigh)
    },
    {
        "name": "DPAC",
        "slug": "dpac",
        "city": "Durham",
        "capacity": 2700,
        "size_category": "large",
        "website": "https://www.dpacnc.com/",
        "ticketmaster_venue_id": "KovZpa2X8e",
        "scraper_type": "ticketmaster",
        "color": "#1e428a",  # sapphire (Durham)
    },
    {
        "name": "The Ritz",
        "slug": "the-ritz",
        "city": "Raleigh",
        "capacity": 1150,
        "size_category": "medium",
        "website": "https://www.rfraleigh.com/the-ritz/",
        "ticketmaster_venue_id": "KovZpZAJIedA",
        "scraper_type": "ticketmaster",
        "color": "#8c3820",  # garnet (Raleigh)
    },
    # Phase 2: Indie venues
    {
        "name": "Lincoln Theatre",
        "slug": "lincoln-theatre",
        "city": "Raleigh",
        "capacity": 750,
        "size_category": "medium",
        "website": "https://www.lincolntheatre.com/",
        "scraper_type": "rhp_events",
        "scraper_config": {"url": "https://www.lincolntheatre.com/events/"},
        "color": "#7a2040",  # deep crimson (Raleigh)
    },
    {
        "name": "Cat's Cradle",
        "slug": "cats-cradle",
        "city": "Chapel Hill-Carrboro",
        "capacity": 750,
        "size_category": "medium",
        "website": "https://catscradle.com/",
        "scraper_type": "rhp_events",
        # venue_filter/venue_filter_not split the shared events page into main room vs. back room
        # Every Cradle room's label contains "Cat's Cradle", so the main room excludes its
        # two siblings by name. A new Cradle room on the listing lands here until it is
        # added to this list and given a row of its own.
        "scraper_config": {
            "url": "https://catscradle.com/events/",
            "venue_filter": "Cat's Cradle",
            "venue_filter_not": ["Back Room", "Brewer Lane"],
        },
        "color": "#1e5c3c",  # emerald (Carrboro)
    },
    {
        "name": "Motorco Music Hall",
        "slug": "motorco",
        "city": "Durham",
        "capacity": 450,
        "size_category": "medium",
        "website": "https://www.motorcomusic.com/",
        "scraper_type": "motorco",
        "scraper_config": {"url": "https://motorcomusic.com/calendar/"},
        "color": "#1a5e76",  # peacock teal (Durham)
    },
    {
        "name": "Local 506",
        "slug": "local-506",
        "city": "Chapel Hill-Carrboro",
        "capacity": 250,
        "size_category": "small",
        "website": "https://local506.com/",
        "scraper_type": "rhp_events",
        "scraper_config": {"url": "https://local506.com/events/"},
        "color": "#1a5e50",  # jade (Chapel Hill)
    },
    {
        "name": "The Pinhook",
        "slug": "the-pinhook",
        "city": "Durham",
        "capacity": 250,
        "size_category": "small",
        "website": "https://www.thepinhook.com/",
        "scraper_type": "venuepilot",
        "scraper_config": {"account_id": 2820},
        "color": "#2a5494",  # cornflower sapphire (Durham)
    },
    {
        "name": "Kings",
        "slug": "kings",
        "city": "Raleigh",
        "capacity": 250,
        "size_category": "small",
        "website": "https://www.kingsraleigh.com/",
        "scraper_type": "eventprime",
        "scraper_config": {"url": "https://www.kingsraleigh.com/"},
        "color": "#7a4230",  # warm garnet (Raleigh)
    },
    {
        "name": "Cat's Cradle Back Room",
        "slug": "cats-cradle-back-room",
        "city": "Chapel Hill-Carrboro",
        "capacity": None,
        "size_category": "small",
        "website": "https://catscradle.com/",
        "scraper_type": "rhp_events",
        # Shares a page with the main Cat's Cradle; venue_filter isolates back-room shows
        "scraper_config": {"url": "https://catscradle.com/events/", "venue_filter": "Back Room"},
        "color": "#1f6b47",  # lighter emerald (Carrboro)
    },
    {
        # The Cradle's second building, a separate address from the 300 E Main St club.
        # The listing labels its shows "Cat's Cradle Presents at 107 Brewer Lane"; the
        # first are in February 2027.
        "name": "Cat's Cradle – 107 Brewer Lane",
        "slug": "cats-cradle-brewer-lane",
        "city": "Chapel Hill-Carrboro",
        # No official capacity yet. 1,100 appears only on JamBase, so it is left empty,
        # and size_category matches the main room until a real figure is published.
        "capacity": None,
        "size_category": "medium",
        "website": "https://catscradle.com/venue/cats-cradle-presents-at-107-brewer-lane/",
        "scraper_type": "rhp_events",
        # Shares the main Cradle's listing page; the card's venue label picks these out.
        "scraper_config": {"url": "https://catscradle.com/events/", "venue_filter": "Brewer Lane"},
        # Same emerald hue as the other two Cradle rooms (152 degrees), darker, so the
        # three read as one family the way the city colouring intends. Staying on an
        # existing hue leaves the palette's free gaps for future venues (see
        # test_venue_colors). 9.8:1 against white.
        "color": "#154d33",  # deep emerald (Carrboro)
    },
    {
        "name": "The Cave",
        "slug": "the-cave",
        "city": "Chapel Hill-Carrboro",
        "capacity": 100,
        "size_category": "small",
        "website": "https://www.caverntavern.com/",
        "scraper_type": "tribe_events",
        "scraper_config": {"url": "https://caverntavern.com/"},
        "color": "#1e4c38",  # forest jade (Chapel Hill)
    },
    {
        "name": "Haw River Ballroom",
        "slug": "haw-river-ballroom",
        "city": "Saxapahaw",
        "capacity": 600,
        "size_category": "medium",
        "website": "https://www.hawriverballroom.com/",
        "scraper_type": "venuepilot",
        "scraper_config": {"account_id": 477},
        "color": "#72268c",  # deep orchid (Saxapahaw)
    },
    {
        "name": "Neptune's Parlour",
        "slug": "neptunes-parlour",
        "city": "Raleigh",
        "capacity": None,
        "size_category": "small",
        "website": "https://neptunesraleigh.com/",
        "scraper_type": "squarespace",
        "scraper_config": {"url": "https://neptunesraleigh.com/events?format=json"},
        "color": "#6e2040",  # deep rose (Raleigh)
    },
    {
        "name": "Shadowbox Studio",
        "slug": "shadowbox-studio",
        "city": "Durham",
        "capacity": None,
        "size_category": "small",
        "website": "https://shadowboxstudio.org/",
        "scraper_type": "mec",
        "scraper_config": {"url": "https://shadowboxstudio.org/events/"},
        "color": "#2a4e88",  # denim sapphire (Durham)
    },
    {
        "name": "Rubies on Five Points",
        "slug": "rubies",
        "city": "Durham",
        "capacity": 150,
        "size_category": "small",
        "website": "https://rubiesnc.com/",
        "scraper_type": "venuepilot",
        "scraper_config": {"account_id": 3095},
        "color": "#7a1e3c",  # deep ruby (Durham)
    },
    {
        "name": "Stanczyks",
        "slug": "stancyks",
        "city": "Durham",
        "capacity": 100,
        "size_category": "small",
        "website": "https://www.stanczyksdurham.com/",
        "scraper_type": "venuepilot",
        "scraper_config": {"account_id": 3433},
        "color": "#5a3a20",  # warm espresso (Durham)
    },
    {
        "name": "Boom Club",
        "slug": "boom-club",
        "city": "Durham",
        "capacity": None,
        "size_category": "small",
        "website": "https://www.boom-club.org/",
        "scraper_type": "squarespace",
        "scraper_config": {
            "url": "https://www.boom-club.org/events?format=json",
            # Exclude recurring non-concert events that would clutter the calendar
            "exclude_titles": ["Synth Library open", "Synth Library closed"],
        },
        "color": "#3a1e6e",  # deep violet (Durham)
    },
    {
        "name": "Chapel of Bones",
        "slug": "chapel-of-bones",
        "city": "Raleigh",
        "capacity": None,
        "size_category": "small",
        "website": "https://chapelofbones.com/",
        "scraper_type": "tickpick_organizer",
        "scraper_config": {"organizer_id": "chapel-of-bones"},
        "color": "#2a2840",  # dark ash (Raleigh)
    },
    {
        "name": "Pour House",
        "slug": "pour-house",
        "city": "Raleigh",
        "capacity": None,
        "size_category": "small",
        "website": "https://www.pourhouseraleigh.com/",
        "scraper_type": "webflow_cms",
        "scraper_config": {
            "url": "https://www.pourhouseraleigh.com/calendar",
            "base_url": "https://www.pourhouseraleigh.com",
        },
        "color": "#6a3828",  # warm brick (Raleigh)
    },
    {
        "name": "Bowstring Brewyard Raleigh",
        "slug": "bowstring-brewyard-raleigh",
        "city": "Raleigh",
        "capacity": None,
        "size_category": "small",
        "website": "https://raleigh.bowstringbrewyard.com/",
        "scraper_type": "eventon",
        "scraper_config": {
            "url": "https://raleigh.bowstringbrewyard.com/live-music-and-events/"
        },
        "color": "#80552f",
    },
    {
        "name": "Slim's",
        "slug": "slims",
        "city": "Raleigh",
        "capacity": 200,
        "size_category": "small",
        "website": "https://slimsdivebar.com/",
        "scraper_type": "arkon_bar_manager",
        "scraper_config": {"url": "https://slimsdivebar.com/music-and-events/"},
        "color": "#4a3a6a",  # deep plum (Raleigh)
    },
    {
        "name": "The Carolina Theatre",
        "slug": "carolina-theatre",
        "city": "Durham",
        "capacity": 800,
        "size_category": "large",
        "website": "https://carolinatheatre.org/",
        "scraper_type": "carolina_theatre",
        "scraper_config": {"url": "https://carolinatheatre.org/events/"},
        # Was #F5D765, a bright yellow that sat outside the jewel-tone family every other
        # venue uses and failed contrast in both modes (1.42:1 white-on-tile in dark,
        # ~1.2:1 as tile text in light). Citrine keeps the warm identity, joins the
        # palette, and measures 7.11:1 against white -- clearing the normalizer in
        # frontend/js/design.js on its own rather than being clamped by it.
        # Hue is 56 deg rather than a browner gold: that puts ~30 deg between it and
        # Stanczyks' espresso (#5a3a20), the nearest warm tone and also a Durham venue,
        # so the two do not read alike when they land in the same week.
        "color": "#5f5a0b",  # citrine (Durham)
    },
    {
        "name": "Sharp 9 Gallery",
        "slug": "sharp-nine",
        "city": "Durham",
        # The venue publishes no capacity; 45 is the seated figure third-party
        # directories carry. Nothing renders it today -- size_category is what the
        # app uses, and "small" is not in doubt either way.
        "capacity": 45,
        "size_category": "small",
        "website": "https://www.durhamjazzworkshop.org/",
        "scraper_type": "instantseats",
        # The venue page at /concerts.html is a full-page iframe of this widget and holds
        # no event markup of its own, so the widget is the listing.
        "scraper_config": {"url": "https://clickgobuynow.com/durham/"},
        # Hue 119, in the wide yellow-to-green hole between Carolina Theatre's citrine
        # (56) and Cat's Cradle's emerald (149) -- 63 degrees from the nearest Durham
        # venue, so the two never read alike inside the city's sidebar group. 8.31:1
        # against white, clearing frontend/js/design.js's lightness cap unclamped.
        #
        # Deliberately not at the midpoint of that hole. pick_venue_color drops a venue
        # an admin creates at runtime into whatever gap is then widest, and
        # test_venue_colors asserts it lands more than 30 degrees from everything
        # seeded -- so a seeded colour taking the centre of the only big gap leaves the
        # next promoter nowhere to go. Sitting off to one side keeps a 63-degree gap
        # open above this venue. Check that test before moving this hue.
        "color": "#115b10",  # deep green (Durham)
    },
    {
        "name": "Duke Arts",
        "slug": "duke-arts",
        "city": "Durham",
        "capacity": None,
        "size_category": "medium",
        "website": "https://arts.duke.edu/events/",
        "scraper_type": "duke_bedework",
        # One row for all of Duke Arts, deliberately. The feed spreads over eighteen
        # rooms -- Duke Chapel, six spaces inside the Rubenstein Arts Center, Page
        # Auditorium, the lawn at American Tobacco -- and each could have a row of its
        # own, which is what the scraper's `location_uids` is for. What stops it today
        # is the palette: 23 seeded venues leave one usable gap on the hue wheel, so
        # every extra Duke row would either collide with an existing colour or consume
        # the gap a future venue needs.
        #
        # `catch_all` with nothing excluded therefore takes the lot. Nothing is dropped,
        # and the scraper logs the rooms it swept up with counts on every cycle, which is
        # what will say when one has earned a row and a colour of its own.
        "scraper_config": {"catch_all": True},
        # Hue 309, in the 51-degree gap between Boom Club's violet (285) and Kings'
        # magenta (335) -- 25 degrees from either, which is wider than much of the
        # palette is from itself. Deliberately not the 63-degree yellow-green gap at
        # hue 88: that is the only opening left that clears test_venue_colors' 30-degree
        # rule for the *next* venue anyone adds, and spending it here would break that
        # test for a colour this venue does not need. 8.80:1 against white, in line with
        # the rest of the seeded palette.
        "color": "#7e2570",  # plum (Durham)
    },
]


# --- Seed Function ---

async def seed_venues():
    """Insert or update all venues."""
    await init_db()
    async with async_session() as session:
        # Remove discontinued venues (cascade deletes their events)
        REMOVED_SLUGS = [""]
        for slug in REMOVED_SLUGS:
            result = await session.execute(select(Venue).where(Venue.slug == slug))
            venue = result.scalar_one_or_none()
            if venue:
                await session.delete(venue)
                logger.info(f"Deleted discontinued venue: {slug}")
        await session.commit()

        count_new = 0
        count_updated = 0
        for venue_data in VENUES:
            result = await session.execute(
                select(Venue).where(Venue.slug == venue_data["slug"])
            )
            existing = result.scalar_one_or_none()
            if existing:
                # Overwrite all fields so changes to VENUES propagate on next startup
                for key, value in venue_data.items():
                    setattr(existing, key, value)
                count_updated += 1
            else:
                session.add(Venue(**venue_data))
                count_new += 1
        await session.commit()
        logger.info(f"Seed complete: {count_new} new, {count_updated} updated venues")
        print(f"Seed complete: {count_new} new, {count_updated} updated venues")


# --- CLI Entry Point ---
# Allows running `python -m app.seed` directly for manual re-seeding during development
if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(seed_venues())
