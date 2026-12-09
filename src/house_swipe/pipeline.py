import json
import sqlite3
import time
from collections import Counter
from collections.abc import Callable
from pathlib import Path

from house_swipe import dedup, l1, store
from house_swipe.http import Fetchers
from house_swipe.models import Listing, Profile
from house_swipe.photos import download_photos
from house_swipe.scrape import SOURCES

Log = Callable[[str], None]


def judge_l1(conn: sqlite3.Connection, listing: Listing, profile: Profile) -> str:
    verdict = l1.evaluate(listing, profile)
    store.save_verdict(conn, listing.id, verdict, store.content_hash(listing), "system")
    if verdict.verdict != "reject":
        store.ensure_stage(conn, listing.id)
    return verdict.verdict


def ingest(
    conn: sqlite3.Connection, listings: list[Listing], profile: Profile, seen_at: str
) -> Counter:
    stats: Counter = Counter()
    for listing in listings:
        status = store.upsert_listing(conn, listing, seen_at)
        stats[status] += 1
        if status != "same":
            stats[f"l1_{judge_l1(conn, listing, profile)}"] += 1
    return stats


def rejudge_all(conn: sqlite3.Connection, profile: Profile) -> Counter:
    rows = conn.execute("SELECT * FROM listings WHERE removed_at IS NULL").fetchall()
    stats = Counter(f"l1_{judge_l1(conn, store.listing_from_row(row), profile)}" for row in rows)
    conn.commit()
    return stats


def pending_details(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT l.* FROM listings l JOIN verdicts v ON v.listing_id = l.id AND v.layer = 'L1'"
        " LEFT JOIN stage_state s ON s.listing_id = l.id"
        " WHERE v.verdict != 'reject' AND l.removed_at IS NULL"
        " AND COALESCE(s.status, 'pending') NOT IN ('rejected', 'dropped')"
        " AND NOT EXISTS (SELECT 1 FROM verdicts r WHERE r.listing_id = l.id"
        " AND r.layer IN ('L2', 'L3') AND r.verdict = 'reject')"
        " AND (l.details_fetched = 0 OR l.photo_urls = '[]')"
    ).fetchall()


REFETCH_TARGETS = """
SELECT id FROM listings WHERE removed_at IS NULL AND duplicate_of IS NULL
  AND source IN (SELECT value FROM json_each(?))
  AND id IN (SELECT listing_id FROM verdicts WHERE layer = 'L1' AND verdict != 'reject')
  AND id NOT IN (SELECT listing_id FROM verdicts WHERE layer IN ('L2', 'L3') AND verdict = 'reject')
  AND id NOT IN (SELECT listing_id FROM stage_state WHERE status IN ('rejected', 'dropped'))
"""


def mark_for_refetch(conn: sqlite3.Connection, sources: list[str]) -> int:
    capable = [name for name in sources if hasattr(SOURCES.get(name), "fetch_detail")]
    ids = json.dumps([row[0] for row in conn.execute(REFETCH_TARGETS, (json.dumps(capable),))])
    targets = "(SELECT value FROM json_each(?))"
    conn.execute(
        f"UPDATE listings SET details_fetched = 0, extracted_hash = NULL WHERE id IN {targets}",
        (ids,),
    )
    conn.execute(
        f"DELETE FROM verdicts WHERE layer IN ('L2', 'L3') AND listing_id IN {targets}"
        " AND listing_id IN (SELECT listing_id FROM stage_state WHERE stage = 'S1')",
        (ids,),
    )
    conn.commit()
    return len(json.loads(ids))


DETAIL_FIELDS = (
    "description",
    "photo_urls",
    "year_built",
    "plot_m2",
    "lat",
    "lon",
    "building_type",
    "has_garage",
    "construction_status",
)


def fetch_detail(row: sqlite3.Row, fetchers: Fetchers) -> dict:
    fetcher = getattr(SOURCES.get(row["source"]), "fetch_detail", None)
    return fetcher(row["url"], fetchers.html) if fetcher else {}


def merge_detail(listing: Listing, detail: dict) -> dict:
    def pick(field: str):
        value = detail.get(field)
        return getattr(listing, field) if value in (None, "", []) else value

    return {field: pick(field) for field in DETAIL_FIELDS}


def enrich(
    conn: sqlite3.Connection, profile: Profile, fetchers: Fetchers, photos: Path, log: Log
) -> Counter:
    stats: Counter = Counter()
    for row in pending_details(conn):
        try:
            raw = fetch_detail(row, fetchers)
        except Exception as error:
            log(f"detail failed {row['id']}: {error}")
            stats["detail_failed"] += 1
            continue
        listing = store.listing_from_row(row)
        detail = merge_detail(listing, raw)
        local = (
            download_photos(
                listing.id,
                detail["photo_urls"],
                fetchers.binary,
                photos,
                profile.photos_per_listing,
            )
            if profile.download_photos
            else []
        )
        store.update_details(conn, listing.id, detail, local)
        refreshed = store.listing_from_row(
            conn.execute("SELECT * FROM listings WHERE id = ?", (listing.id,)).fetchone()
        )
        stats[f"detail_l1_{judge_l1(conn, refreshed, profile)}"] += 1
        conn.commit()
    return stats


RETRY_WAITS_S = (0, 60, 300)


def scrape_with_retry(
    module,
    name: str,
    property_type: str,
    profile: Profile,
    fetchers: Fetchers,
    log: Log,
    waits: tuple[int, ...] = RETRY_WAITS_S,
) -> list[Listing] | None:
    for attempt, wait in enumerate(waits, 1):
        time.sleep(wait)
        try:
            return module.scrape(property_type, profile, fetchers.html)
        except Exception as error:
            log(f"{name} {property_type} attempt {attempt}/{len(waits)} failed: {error}")
    return None


def scrape_source(
    conn: sqlite3.Connection, name: str, profile: Profile, fetchers: Fetchers, log: Log
) -> Counter:
    module = SOURCES[name]
    stats: Counter = Counter()
    for property_type in profile.property_types:
        seen_at = store.now()
        listings = scrape_with_retry(module, name, property_type, profile, fetchers, log)
        if listings is None:
            stats[f"{name}_failed"] += 1
            continue
        log(f"{name} {property_type}: {len(listings)} listings")
        stats[f"{name}_listings"] += len(listings)
        stats += ingest(conn, listings, profile, seen_at)
        if listings:
            stats["removed"] += store.mark_removed(
                conn, name, property_type, [listing.id for listing in listings], seen_at
            )
        conn.commit()
    return stats


def run(
    conn: sqlite3.Connection, profile: Profile, fetchers: Fetchers, photos: Path, log: Log = print
) -> Counter:
    stats: Counter = Counter()
    for name in profile.sources:
        if name not in SOURCES:
            log(f"unknown source {name}, skipped")
            continue
        stats += scrape_source(conn, name, profile, fetchers, log)
    stats += enrich(conn, profile, fetchers, photos, log)
    stats["duplicates"] = dedup.assign_duplicates(conn)
    conn.commit()
    return stats
