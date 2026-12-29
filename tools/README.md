# Tools

Dev and ops scripts for triangle-shows, plus the design mockups. Scripts are run from the repo root.

## Local preview

### `preview_server.py`
Serves `frontend/` on localhost and passes API reads through to production, so frontend changes can be tried against real events without Docker or a local database. The page only talks to localhost, so production's CORS allowlist (which excludes localhost) never applies. Forwards GET/HEAD only, so it can't write to production. Admin pages don't work through it.

```
python tools/preview_server.py                              # http://localhost:8090
python tools/preview_server.py --port 8091
python tools/preview_server.py --upstream http://localhost:8000
```

The Durham variant is at http://durm-shows.localhost:8090.

## Deployment

### `wait_for_deploy.py`
Polls `/api/health` until the deployed git SHA matches your local HEAD. Run this after a `git push` to know when the deploy is live.

```
python tools/wait_for_deploy.py
python tools/wait_for_deploy.py --interval 10   # poll every 10s
python tools/wait_for_deploy.py --url http://localhost:8000
```

## Scraping

### `run_scrape.py`
Triggers the `/api/scrape` endpoint and prints a structured summary table (found / created / updated per venue). Appends results to `tools/scrape_results.log`.

```
python tools/run_scrape.py                          # scrape all venues
python tools/run_scrape.py --type rhp_events        # one scraper type
python tools/run_scrape.py --url http://localhost:8000
```

### `import_submissions.py`
Imports approved event submissions from a Google Sheet into the database. Requires a GCP service account key at `tools/service_account.json` (gitignored) and env vars for the sheet ID and DB URL. See the file header for full setup instructions.

```
python tools/import_submissions.py
python tools/import_submissions.py --dry-run
```

## Data cleanup

One-off scripts that delete rows from whichever database `DATABASE_URL` points at. All are dry runs by default and only change anything with `--apply`; read the dry-run output first. To point one at production, see the header of each script.

### `dedupe_past_events.py`
Merges duplicate rows left in past dates by title edits before #51. Same venue, same date, one normalized title containing the other.

```
python tools/dedupe_past_events.py                                   # dry run, 2026-07-01 .. yesterday
python tools/dedupe_past_events.py --start 2026-06-01 --end 2026-06-30
python tools/dedupe_past_events.py --apply
```

### `remove_misdated_rhp_events.py`
Removes the rows the RHP year-rollover bug stored a year early: January–May 2027 shows at Cat's Cradle, Cat's Cradle Back Room, Lincoln Theatre and Local 506, saved with 2026 dates. A row is deleted only when its event-page URL ties it to the show a year later (on the live listing, with the printed weekday matching, or as a stored 2027 row), it was first stored at least two days after its own date, and no admin flag or reference protects it. Anything short of that is listed as UNCERTAIN and never deleted.

**Run it only after #137 is deployed and has scraped once.** The old scraper re-creates every deleted row on its next run, and `--apply` refuses while no 2027 rows exist for these venues.

```
python tools/remove_misdated_rhp_events.py                           # dry run
python tools/remove_misdated_rhp_events.py --csv /tmp/misdated.csv   # also write the list
python tools/remove_misdated_rhp_events.py --apply
```

### `remove_slims_repeating_events.py`
Removes the upcoming repeating bar nights (industry night, the live jam, karaoke and so on) stored for Slim's before the scraper started skipping them. Reconcile cannot do it: it only looks as far ahead as the last one-off show, and inside that window the repeats are more than half the rows, which trips its safety valve. Selects `slims` rows from the `arkon_bar_manager` scraper, dated today or later, whose `source_url` has an `occ` query parameter. Rows an admin added, flagged, approved, overrode or linked are listed as KEPT and never deleted.

**Run it only after the filtered scraper is deployed and one Slim's scrape has succeeded.** The old scraper re-creates every deleted row; `--apply` refuses while the last successful Slim's scrape still rewrote the repeat rows (their `updated_at` is after that scrape started).

```
python tools/remove_slims_repeating_events.py                                # dry run
python tools/remove_slims_repeating_events.py --csv /tmp/slims-repeats.csv   # also write the list
python tools/remove_slims_repeating_events.py --apply
```

## Scraper Debugging

These were written to diagnose scraper issues for specific venues. They're one-off scripts rather than maintained tools, but useful as references when building a new scraper.

### `diagnose_scrapers.py`
Fetches event pages for a hardcoded list of venues and checks whether expected HTML patterns (JSON-LD, tribe CSS selectors, JSON endpoints) are present. Originally used to debug venues returning 0 events.

### `check_venue_urls.py`
Makes HTTP requests to a hardcoded list of venue event URLs and reports status codes and redirect chains. Used to verify which URLs are reachable.

### `check_roots.py`
Fetches root domains for a list of venues and sniffs for event-related links (looks for `/events`, `/shows`, etc.). Used when a venue's event URL was unknown.

### `inspect_html.py`
Fetches raw HTML from a URL and prints excerpts around a search pattern. Used to inspect the DOM structure of a venue's event page to figure out what selectors to use.

### `inspect_js_venues.py`
Similar to `inspect_html.py` but also extracts inline `<script>` blocks and looks for embedded JSON. Originally used for Motorco, Kings, and Carolina Theatre.

## Mockups

`mockups/` holds static HTML design explorations from before the frontend was built. Each file is self-contained — open it directly in a browser, no server or build step needed.

Files are named `mockup-<number><letter>-<name>.html`, where the number is a design direction and the letter is a refinement of it:

| Direction | Variants |
|-----------|----------|
| `1` Broadsheet | dark, editorial, stark |
| `3` Terminal | warm, cyan, parchment, ASCII, plus two light treatments (parchment, waveform) |
| `5` Modern | dark, coral |

`palette-a-phosphor.html`, `palette-b-midnight.html`, and `palette-c-wisteria.html` are color studies rather than full layouts.

### `mockups/archive/`
Directions that were explored and dropped — Newsprint (2), Velvet (4), and Poster (6). Kept for reference; not maintained.
