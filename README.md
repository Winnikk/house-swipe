# house-swipe

> Primary audience: LLM coding agents (Claude, Gemini, pi, Codex, ...). Dense by design.
> Entry protocol: read this file fully -> `TASKS.md` -> `DECISIONS.md` (both are private, kept out of git; ask the owner if missing). Then act.

## 1. Mission
Help people find a home to buy: the search area and criteria come from a private profile (`config/profile.local.yaml`). The reference setup searches Szczecin, Poland.
The system scans listing portals daily, filters offers in layers (cheap -> expensive), and presents surviving offers in a swipe UI ("house-swipe") where humans move offers through review stages.

## 1a. Setup (new user, macOS)
Requirements: macOS, [uv](https://docs.astral.sh/uv/), optional [Codex CLI](https://github.com/openai/codex) logged in with a ChatGPT subscription (fact extraction), optional Claude subscription (daily LLM review as a scheduled task).

1. Install and create local files:
   ```
   uv sync
   uv run house-swipe init        # creates config/profile.local.yaml, .env and the SQLite DB
   ```
2. Edit `config/profile.local.yaml` (section 5): property types, area, price, size, building types, garage, blocked advertisers, taste. This file is private and never committed.
3. First run, by hand (takes 5-15 minutes, polite delays between requests):
   ```
   uv run house-swipe daily       # scrape all portals -> filter -> listing pages -> Codex extraction -> LLM batch -> cleanup
   uv run house-swipe serve       # swipe app at http://127.0.0.1:8000
   ```
4. Run it every morning: `zsh scripts/install-daily.sh [hour]` installs a launchd job (default 7:17) that runs `daily` under `caffeinate` so the Mac does not sleep mid-run. Log: `data/private/logs/daily.log`. Remove with `zsh scripts/uninstall-daily.sh`.
5. LLM review (text + photos): a Claude scheduled task, linked to this Mac, runs ~30 minutes after the daily job and follows `prompts/review.md`, then `uv run house-swipe import-verdicts data/private/llm/verdicts.json`. Without it, run the same steps in any Claude session by hand. Listings appear in the swipe app only after this review.
6. After changing the profile: `uv run house-swipe rejudge` re-checks every stored listing instantly.

Everything private stays in gitignored places: `.env`, `config/profile.local.yaml`, `data/`, `TASKS.md`, `DECISIONS.md`.

## 2. Glossary (use these terms exactly)
| Term | Meaning |
|---|---|
| listing | one offer from one portal (one URL) |
| property | real-world home; may have several listings across portals (dedup target) |
| source | a portal / developer site / agency we scrape (`sources.yaml`) |
| search profile | user-configurable criteria: numeric ranges + plain-language taste (`config/profile.yaml`) |
| layer | automated filter step L1..L3, run before humans see anything |
| stage | human decision step S1..S3, run in the UI |
| verdict | result of a layer or stage: `accept` / `reject` / `unsure` + reason |
| event | append-only record of any verdict or state change (who, when, what, why) |
| run | one daily execution of scrape -> layers -> publish to S1 |

## 3. Pipeline
```
sources.yaml -> [scraper] -> raw listings -> [normalize + dedup] -> DB
DB -> L1 hard data (code) -> L2 text (LLM) -> L3 visuals (LLM) -> S1 swipe -> S2 review -> S3 final
                                ^                                     |        |        |
                                +---------- human reasons (feedback) -+--------+--------+
research (LLM, weekly) -> candidate sources -> owner approves -> sources.yaml
```

### Layers (automated, ordered by cost)
| Layer | Executor | Input | Rule |
|---|---|---|---|
| LX extraction | LLM CLI on the Mac (`codex exec` by default, configurable `extractor.command`; subscription, no API) | title, description, street, portal location | fills district, bank (left/right/outside), town, building type, garage, bedrooms, condition; then L1 re-runs (prompt: `prompts/extract.md`) |
| L1 hard data | Python | normalized fields | loose numeric ranges from profile, area rules (`city_only`, `allowed_outside_city`), building type, garage, deal-breaker words, blocked advertisers, dedup, skip unchanged since last run |
| L2 text | LLM session | title + description + fields | real location, condition, deal-breakers, blocked advertisers named in the text, missing data |
| L3 visuals | LLM session | 4-6 thumbnails per listing | judged against `taste` in profile |

- `unsure` never drops a listing; it passes to the next layer. Unknown data (e.g. only the commune is known) is `unsure`, never `reject`.

### When filtering runs
| Moment | Where | What is checked |
|---|---|---|
| Daily Mac job, right after a search page is scraped | L1 (`src/house_swipe/l1.py`) | everything in the profile, on search-page data |
| Same job, after the listing's own page is fetched (`enrich`) | L1 again | same rules, now with full description, photos, coordinates |
| Same job, after Codex extraction (`extract`) | L1 again | same rules, now with LLM-extracted district/town/type/garage |
| Daily Claude review (scheduled task) | L2 text, L3 photos | rules the code cannot read reliably: location stated only in the text, blocked advertisers named in the description, condition, taste |
| After any profile change | `house-swipe rejudge` | L1 over every stored listing, instantly, no refetch |
- Each listing is judged **once** per layer. Re-judge only if price, description or photos changed (content hash).
- Every verdict stores a one-line reason. Rejected listings stay in DB (auditable).

### Stages (human, in UI)
| Stage | Name | UI | Exit |
|---|---|---|---|
| S1 | initial validation | swipe cards: photo carousel, price, m2, price/m2, rooms, district/street, LLM score + reason, link to original | accept -> S2, reject (+ quick reason: location/looks/layout/price/condition/other) |
| S2 | review | sortable list of all S2 homes, notes per home | promote -> S3, drop (+ reason) |
| S3 | final validation | per home: contact, status (`to_call`,`called`,`visit_planned`,`visited`,`dropped`,`offer`), visit date, call/visit notes | terminal statuses |

- Human reject reasons feed back into L2/L3 prompts and `taste` suggestions (LLM proposes profile edits, owner approves).
- Several people may swipe the same search (e.g. a couple). Combination rule: see `DECISIONS.md` open items.

## 4. Hard constraints (non-negotiable)
1. **No per-token API usage.** All LLM work (L2, L3, research, feedback) runs inside subscription sessions (e.g. Claude scheduled tasks / interactive sessions), never via paid API keys in code.
2. **Scraping runs on the owner's own machine.** Cloud LLM sessions cannot reach the portals; the Mac scrapes and the LLM review reads its files.
3. **Minimize LLM usage.** Code does everything deterministic. LLM only judges. Photos are the most expensive input: thumbnails only, only after L2 passes.
4. **Polite scraping.** Personal use, once a day, delays between requests, no parallel hammering, cache aggressively.
5. **Public repo.** Never commit secrets, personal contact data, phone numbers from calls, or anything identifying the owners. Personal values go in gitignored `.env` / `config/profile.local.yaml`; CI reads them from GitHub repo secrets (A008).
6. Every search criterion is a **range** (`{min, max}`), never a single value.

## 5. Search profile schema (`config/profile.local.yaml`, gitignored; template `config/profile.example.yaml`)
```yaml
property_types: [house]       # house | apartment
market: all                   # primary | secondary | all (otodom URL param)
radius_km: 0                  # otodom distanceRadius around Szczecin
price_pln:      {min: null, max: null}
area_m2:        {min: 100,  max: 150}
rooms:          {min: 3,    max: 6}
plot_m2:        {min: null, max: null}
year_built:     {min: null, max: null}
price_per_m2:   {min: null, max: null}
districts:
  preferred: []               # soft signal for LLM scoring
  include: []                 # hard filter, lewobrzeże district names, Polish spelling
  exclude: []
keywords:
  must: []
  deal_breakers: []
city_only: false              # true: only Szczecin city + allowed_outside_city
allowed_outside_city: []      # village / town names, e.g. [Pilchowo, Dobra]
building_types: []            # detached | semi_detached | ribbon | apartment_in_house | apartment | other
require_garage: false
blocked_advertisers: []       # developer / agency / investment names; matched in title, description, link (also as URL slug), location, street; L1 rejects, L2 rejects when the name is in the text
taste: |
  plain-language description of visual/qualitative preferences
examples:
  liked: []                   # listing URLs
  disliked: []
l1_slack: 0.1                 # L1 widens price/area/plot/price-per-m2 ranges by this fraction
```
`null` = unbounded. Values above are placeholders, not decisions.

## 6. Data model (SQLite)
| Table | Key fields |
|---|---|
| `listings` | `id`, `source`, `source_id`, `url`, `property_id`, `title`, `description`, `price_pln`, `area_m2`, `rooms`, `plot_m2`, `year_built`, `district`, `street`, `lat`, `lon`, `photo_urls`, `content_hash`, `first_seen`, `last_seen`, `removed_at` |
| `price_history` | `listing_id`, `price_pln`, `seen_at` |
| `verdicts` | `listing_id`, `layer` (L1..L3), `verdict`, `score` (0-10, L2/L3), `reason`, `content_hash`, `judged_at` |
| `stage_state` | `listing_id` (MVP; `property_id` after dedup), `stage` (S1..S3), `status`, `notes`, `contact`, `visit_date`, `updated_at` |
| `events` | `id`, `listing_id`, `actor` (`system`/`llm`/human name), `action`, `from`, `to`, `reason`, `at` (append-only) |
| `sources` | mirrors `sources.yaml` + `last_run`, `last_error` |

Derived: `price_per_m2`, `status` badge (`new`, `price_drop`, `removed`).

## 7. Sources
| Source | Access method | Status |
|---|---|---|
| otodom.pl | search and listing pages embed JSON in `<script id="__NEXT_DATA__">` | done (search + listing page) |
| rynekpierwotny.pl | search page `window.__INITIAL_STATE__`; units via `/api/v2/properties/property/?offer=<id>&page=N`, offer text via `/api/v2/offers/offer/<id>/?s=offer-detail`; one listing per available unit | done |
| gratka.pl | search: schema.org JSON-LD `Offer` list (`scrape/jsonld.py`); listing page: Nuxt payload (`__NUXT_DATA__`, `propertyData`: photos, coordinates) | done (search + listing page) |
| morizon.pl | same JSON-LD as gratka on search; listing page via the generic parser `scrape/detail.py` | search done, listing page needs tuning (`house-swipe probe morizon`) |
| nieruchomosci-online.pl | JSON-LD on search (`&p=N`); `addressLocality` is often just "Szczecin", real place comes from the text / LLM; listing page via `scrape/detail.py` | search done, listing page needs tuning |
| olx.pl, domiporta.pl, adresowo.pl | not implemented | todo |

## 8. Tech stack (MVP)
- Python 3.12, managed with `uv`. Functional style: pure functions, plain data (pydantic models). Classes only where state clearly justifies it.
- **No code comments.** Names and small functions carry the meaning. Docs live in Markdown.
- HTTP: `curl_cffi` (impersonates Chrome TLS fingerprint). Validation: `pydantic`. Config: `PyYAML`. Storage: SQLite (`journal_mode=TRUNCATE`).
- Tests: `pytest` with small fixtures, no live network. Lint: `ruff`.
- Scheduling: macOS launchd job on the owner's Mac (scraping must come from a home connection) + Claude scheduled task for the LLM review.
- LLM: Codex CLI (`codex exec`) for extraction, Claude for review; subscriptions only, never API keys.
- UI: FastAPI + uvicorn serving an installable PWA (plain ES modules + CSS, no build step).
- Planned rewrite in Go: see R5 (private task list).

## 9. Repository layout
```
README.md               this spec (source of truth)
AGENTS.md               agent entry point -> README; CLAUDE.md, GEMINI.md are symlinks to it
TASKS.md, DECISIONS.md  private (gitignored) task tracker and decision log
config/                 profile.example.yaml (public template), profile.local.yaml (private)
prompts/                extract.md (Codex extraction), review.md (Claude L2/L3 review)
scripts/                install-daily.sh / uninstall-daily.sh (launchd job)
src/house_swipe/
  cli.py                all commands
  models.py, config.py  pydantic models, profile loader, paths from .env
  scrape/               one module per portal + jsonld.py (search pages) + detail.py (generic listing-page parser)
  http.py               polite Chrome-impersonating fetchers
  pipeline.py           scrape -> store -> L1 -> listing pages -> L1, with retries
  l1.py, districts.py   rule filter, left/right bank and allowed places
  extract.py            Codex extraction
  llm_io.py             batch export / verdict import for the Claude review
  dedup.py              cross-portal and same-development duplicates
  store.py              SQLite, all SQL
  cleanup.py, photos.py retention and photo cache
  web/                  FastAPI app + static PWA (index.html, app.js, app.css, sw.js, manifest)
tests/
```

## 9a. Commands
```
uv run house-swipe init                        # local config, .env, DB
uv run house-swipe daily                       # scrape + extract + export + cleanup (what launchd runs)
uv run house-swipe scrape [--max-pages N]      # only scrape -> L1 -> listing pages
uv run house-swipe extract [--limit N]         # Codex extraction of listings missing facts
uv run house-swipe export [--limit N]          # data/private/llm/batch.json for the review
uv run house-swipe import-verdicts <file>      # load review verdicts and extractions
uv run house-swipe rejudge                     # re-run L1 on all stored listings after a profile change
uv run house-swipe probe <portal> [--n 3]      # fetch a few listing pages, show what the parser got (debugging)
uv run house-swipe refetch [--source X]        # fetch listing pages again after a parser fix
uv run house-swipe cleanup                     # retention: photos, gone listings, slim rejected
uv run house-swipe serve [--host 0.0.0.0]      # swipe app; 0.0.0.0 = reachable from a phone on the same network
uv run house-swipe demo                        # fake listings to try the UI
uv run pytest && uv run ruff check .
```
The swipe app has no login: keep it on your own network.

## 10. Agent working protocol
1. Read `README.md`, `TASKS.md`, `DECISIONS.md`.
2. Pick the first `todo` task in `TASKS.md` whose dependencies are `done` (or the task the owner names). Set it to `doing`.
3. Implement. Keep diffs small. Add/adjust tests.
4. Set task `done` with a one-line result, or `blocked` with the reason. Add new tasks you discovered.
5. Any architectural choice -> append to `DECISIONS.md`. If it contradicts this README, update the README in the same change.
6. Append one line to the session log in `TASKS.md`: date, agent, what changed.
7. Never resolve an `OPEN` decision yourself; ask the owner.
8. R3 tasks in `TASKS.md` (cloud deployment) are plan only: never implement them unless the owner is present in the session and asks. The same applies to R5 (full rewrite).

## 11. Owner preferences (for agents talking to the owner)
- English, casual, short. No emoji. No overly formal tone.
- Explain plainly, no metaphors. Define any new term you introduce.
- Do not touch the owner's private data (email, calendar, notes) unless explicitly needed.

## 12. Adding a source (recipe)
1. Open the site in the owner's built-in browser (Claude) and find structured data: `__NEXT_DATA__`, `window.__INITIAL_STATE__`, JSON-LD, or a JSON API in network requests. Never guess field names.
2. Save a small, made-up fixture with the same structure as the real response in `tests/fixtures/<source>_*.json` (never commit real listing content: photos, descriptions, agent data).
3. Write `scrape/<source>.py`: pure parse functions + `scrape(property_type, profile, fetch)`; add `fetch_detail` only if listings need a detail page.
4. Register in `scrape/__init__.py`, add to `sources` in the profile example, add tests, add a row to section 7.
