import json
import sqlite3
from collections import Counter
from collections.abc import Callable
from pathlib import Path

from house_swipe import extract, store
from house_swipe.models import LlmVerdict, Profile

CANDIDATES = """
SELECT l.*, v2.verdict AS l2_verdict, v3.verdict AS l3_verdict
FROM listings l
JOIN verdicts v1 ON v1.listing_id = l.id AND v1.layer = 'L1' AND v1.verdict != 'reject'
LEFT JOIN verdicts v2 ON v2.listing_id = l.id AND v2.layer = 'L2'
    AND v2.content_hash = l.content_hash
LEFT JOIN verdicts v3 ON v3.listing_id = l.id AND v3.layer = 'L3'
    AND v3.content_hash = l.content_hash
LEFT JOIN stage_state s ON s.listing_id = l.id
WHERE l.removed_at IS NULL
  AND l.duplicate_of IS NULL
  AND l.details_fetched = 1
  AND COALESCE(s.status, 'pending') NOT IN ('rejected', 'dropped')
  AND COALESCE(v2.verdict, '') != 'reject'
  AND COALESCE(v3.verdict, '') != 'reject'
  AND (v2.listing_id IS NULL OR v3.listing_id IS NULL
       OR l.extracted_hash IS NULL OR l.extracted_hash != l.content_hash || ':' || ?)
ORDER BY l.first_seen DESC
LIMIT ?
"""

FEEDBACK = """
SELECT e.listing_id, e.actor, e.action, json_extract(e.detail, '$.reason') AS reason,
       json_extract(e.detail, '$.comment') AS comment, l.title
FROM events e JOIN listings l ON l.id = e.listing_id
WHERE e.actor NOT IN ('system', 'llm')
  AND e.action IN ('s1_accept', 's1_reject', 's2_promote', 's2_drop')
  AND NOT EXISTS (SELECT 1 FROM events u WHERE u.listing_id = e.listing_id
                  AND u.action = 's1_undo' AND u.id > e.id)
ORDER BY e.id DESC
LIMIT ?
"""


def needs(row: sqlite3.Row) -> list[str]:
    extracted = row["extracted_hash"] == f"{row['content_hash']}:{extract.EXTRACTION_VERSION}"
    return [
        *([] if extracted else ["extract"]),
        *(["L2"] if row["l2_verdict"] is None else []),
        *(["L3"] if row["l3_verdict"] is None else []),
    ]


def candidate(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "content_hash": row["content_hash"],
        "needs": needs(row),
        "url": row["url"],
        "title": row["title"],
        "description": row["description"],
        "property_type": row["property_type"],
        "price_pln": row["price_pln"],
        "area_m2": row["area_m2"],
        "rooms": row["rooms"],
        "plot_m2": row["plot_m2"],
        "year_built": row["year_built"],
        "district": row["district"],
        "street": row["street"],
        "location_text": row["location_text"],
        "photos": json.loads(row["local_photos"]) or json.loads(row["photo_urls"])[:6],
    }


PhotoFetcher = Callable[[str, list[str]], list[str]]


def with_photos(row: sqlite3.Row, fetch_photos: PhotoFetcher | None) -> dict:
    item = candidate(row)
    if fetch_photos and "L3" in item["needs"] and not json.loads(row["local_photos"]):
        local = fetch_photos(row["id"], json.loads(row["photo_urls"]))
        item["photos"] = local or item["photos"]
    return item


def export_batch(
    conn: sqlite3.Connection,
    profile: Profile,
    out: Path,
    limit: int = 40,
    fetch_photos: PhotoFetcher | None = None,
) -> int:
    rows = conn.execute(CANDIDATES, (extract.EXTRACTION_VERSION, limit)).fetchall()
    feedback = [dict(row) for row in conn.execute(FEEDBACK, (50,)).fetchall()]
    batch = {
        "generated_at": store.now(),
        "instructions": "prompts/review.md",
        "profile": profile.model_dump(
            include={
                "property_types",
                "taste",
                "keywords",
                "examples",
                "districts",
                "city_only",
                "allowed_outside_city",
                "building_types",
                "require_garage",
                "blocked_advertisers",
            }
        ),
        "human_feedback": feedback,
        "listings": [with_photos(row, fetch_photos) for row in rows],
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(batch, ensure_ascii=False, indent=2))
    return len(rows)


def open_candidates(conn: sqlite3.Connection) -> dict[str, sqlite3.Row]:
    rows = conn.execute(CANDIDATES, (extract.EXTRACTION_VERSION, 100_000)).fetchall()
    return {row["id"]: row for row in rows}


def import_extractions(
    conn: sqlite3.Connection, profile: Profile, items: list[dict], rows: dict[str, sqlite3.Row]
) -> int:
    from house_swipe.pipeline import judge_l1

    found = [
        item
        for item in extract.parse_output(json.dumps(items))
        if item.id in rows and "extract" in needs(rows[item.id])
    ]
    for item in found:
        extract.apply(conn, item, rows[item.id]["content_hash"])
        refreshed = conn.execute("SELECT * FROM listings WHERE id = ?", (item.id,)).fetchone()
        judge_l1(conn, store.listing_from_row(refreshed), profile)
    return len(found)


def import_verdicts(conn: sqlite3.Connection, path: Path, profile: Profile) -> Counter:
    data = json.loads(path.read_text())
    items = data["verdicts"] if isinstance(data, dict) else data
    rows = open_candidates(conn)
    extracted = import_extractions(
        conn, profile, data.get("extractions", []) if isinstance(data, dict) else [], rows
    )
    verdicts = [LlmVerdict.model_validate(item) for item in items]
    known = {
        row["id"]
        for row in conn.execute(
            "SELECT id FROM listings WHERE id IN (SELECT value FROM json_each(?))",
            (json.dumps([verdict.id for verdict in verdicts]),),
        )
    }
    open_needs = {(listing_id, layer) for listing_id, row in rows.items() for layer in needs(row)}
    saved = [
        verdict
        for verdict in verdicts
        if verdict.id in known and (verdict.id, verdict.layer) in open_needs
    ]
    for verdict in saved:
        store.save_verdict(conn, verdict.id, verdict, verdict.content_hash, "llm")
    conn.commit()
    return Counter(extractions=extracted, verdicts=len(saved))
