import hashlib
import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from house_swipe.models import Listing, Verdict
from house_swipe.photos import large_url, thumbnail_url

SCHEMA = """
CREATE TABLE IF NOT EXISTS listings (
    id TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    source_id TEXT NOT NULL,
    url TEXT NOT NULL,
    property_type TEXT NOT NULL,
    title TEXT,
    description TEXT,
    price_pln REAL,
    area_m2 REAL,
    rooms INTEGER,
    plot_m2 REAL,
    year_built INTEGER,
    district TEXT,
    street TEXT,
    location_text TEXT,
    lat REAL,
    lon REAL,
    photo_urls TEXT NOT NULL DEFAULT '[]',
    local_photos TEXT NOT NULL DEFAULT '[]',
    content_hash TEXT NOT NULL,
    details_fetched INTEGER NOT NULL DEFAULT 0,
    first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL,
    removed_at TEXT
);
CREATE TABLE IF NOT EXISTS price_history (
    listing_id TEXT NOT NULL,
    price_pln REAL,
    seen_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS verdicts (
    listing_id TEXT NOT NULL,
    layer TEXT NOT NULL,
    verdict TEXT NOT NULL,
    score REAL,
    reason TEXT,
    content_hash TEXT NOT NULL,
    judged_at TEXT NOT NULL,
    PRIMARY KEY (listing_id, layer)
);
CREATE TABLE IF NOT EXISTS stage_state (
    listing_id TEXT PRIMARY KEY,
    stage TEXT NOT NULL,
    status TEXT NOT NULL,
    notes TEXT NOT NULL DEFAULT '',
    contact TEXT NOT NULL DEFAULT '',
    visit_date TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    listing_id TEXT NOT NULL,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT '{}',
    at TEXT NOT NULL
);
"""

SCRAPED_FIELDS = (
    "url",
    "property_type",
    "title",
    "price_pln",
    "area_m2",
    "rooms",
    "district",
    "street",
    "location_text",
)
KEPT_IF_MISSING = (
    "plot_m2",
    "lat",
    "lon",
    "year_built",
    "building_type",
    "has_garage",
    "construction_status",
    "bank",
    "town",
    "bedrooms",
    "condition",
)
STAGE_FIELDS = ("notes", "contact", "visit_date")


ADDED_COLUMNS = {
    "building_type": "TEXT",
    "has_garage": "INTEGER",
    "construction_status": "TEXT",
    "duplicate_of": "TEXT",
    "bank": "TEXT",
    "town": "TEXT",
    "bedrooms": "INTEGER",
    "condition": "TEXT",
    "extracted_hash": "TEXT",
}


def migrate(conn: sqlite3.Connection) -> None:
    existing = {row[1] for row in conn.execute("PRAGMA table_info(listings)")}
    for column, kind in ADDED_COLUMNS.items():
        if column not in existing:
            conn.execute(f"ALTER TABLE listings ADD COLUMN {column} {kind}")


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=TRUNCATE")
    conn.executescript(SCHEMA)
    migrate(conn)
    return conn


def content_hash(listing: Listing) -> str:
    key = [listing.price_pln, listing.title, listing.area_m2, listing.rooms, listing.plot_m2]
    return hashlib.sha1(json.dumps(key).encode()).hexdigest()[:16]


def add_event(conn: sqlite3.Connection, listing_id: str, actor: str, action: str, **detail) -> None:
    conn.execute(
        "INSERT INTO events (listing_id, actor, action, detail, at) VALUES (?, ?, ?, ?, ?)",
        (listing_id, actor, action, json.dumps(detail, ensure_ascii=False), now()),
    )


def upsert_listing(conn: sqlite3.Connection, listing: Listing, seen_at: str) -> str:
    digest = content_hash(listing)
    existing = conn.execute(
        "SELECT content_hash, price_pln FROM listings WHERE id = ?", (listing.id,)
    ).fetchone()
    fields = SCRAPED_FIELDS + KEPT_IF_MISSING
    values = [getattr(listing, field) for field in fields]
    if existing is None:
        conn.execute(
            f"INSERT INTO listings (id, source, source_id, description, photo_urls, content_hash,"
            f" first_seen, last_seen, {', '.join(fields)})"
            f" VALUES (?, ?, ?, ?, ?, ?, ?, ?, {', '.join('?' * len(fields))})",
            (
                listing.id,
                listing.source,
                listing.source_id,
                listing.description,
                json.dumps(listing.photo_urls),
                digest,
                seen_at,
                seen_at,
                *values,
            ),
        )
        conn.execute(
            "INSERT INTO price_history VALUES (?, ?, ?)", (listing.id, listing.price_pln, seen_at)
        )
        add_event(conn, listing.id, "system", "seen_new")
        return "new"
    assignments = ", ".join(
        [f"{field} = ?" for field in SCRAPED_FIELDS]
        + [f"{field} = COALESCE(?, {field})" for field in KEPT_IF_MISSING]
    )
    conn.execute(
        f"UPDATE listings SET {assignments}, content_hash = ?, last_seen = ?, removed_at = NULL,"
        " description = CASE WHEN details_fetched = 1 THEN description ELSE ? END,"
        " photo_urls = CASE WHEN details_fetched = 1 THEN photo_urls ELSE ? END"
        " WHERE id = ?",
        (*values, digest, seen_at, listing.description, json.dumps(listing.photo_urls), listing.id),
    )
    if existing["price_pln"] != listing.price_pln:
        conn.execute(
            "INSERT INTO price_history VALUES (?, ?, ?)", (listing.id, listing.price_pln, seen_at)
        )
        add_event(
            conn,
            listing.id,
            "system",
            "price_change",
            old=existing["price_pln"],
            new=listing.price_pln,
        )
    return "same" if existing["content_hash"] == digest else "changed"


def mark_removed(
    conn: sqlite3.Connection, source: str, property_type: str, seen_ids: list[str], at: str
) -> int:
    cursor = conn.execute(
        "UPDATE listings SET removed_at = ? WHERE source = ? AND property_type = ?"
        " AND removed_at IS NULL AND id NOT IN (SELECT value FROM json_each(?))",
        (at, source, property_type, json.dumps(seen_ids)),
    )
    return cursor.rowcount


def update_details(
    conn: sqlite3.Connection, listing_id: str, detail: dict, local_photos: list[str]
) -> None:
    conn.execute(
        "UPDATE listings SET description = ?, photo_urls = ?,"
        " year_built = COALESCE(?, year_built), plot_m2 = COALESCE(?, plot_m2),"
        " lat = COALESCE(?, lat), lon = COALESCE(?, lon), building_type = ?, has_garage = ?,"
        " construction_status = ?, local_photos = ?, details_fetched = 1 WHERE id = ?",
        (
            detail["description"],
            json.dumps(detail["photo_urls"]),
            detail["year_built"],
            detail["plot_m2"],
            detail["lat"],
            detail["lon"],
            detail["building_type"],
            None if detail["has_garage"] is None else int(detail["has_garage"]),
            detail["construction_status"],
            json.dumps(local_photos),
            listing_id,
        ),
    )


def save_verdict(
    conn: sqlite3.Connection, listing_id: str, verdict: Verdict, digest: str, actor: str
) -> None:
    conn.execute(
        "INSERT OR REPLACE INTO verdicts VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            listing_id,
            verdict.layer,
            verdict.verdict,
            verdict.score,
            verdict.reason,
            digest,
            now(),
        ),
    )
    add_event(
        conn,
        listing_id,
        actor,
        f"{verdict.layer.lower()}_{verdict.verdict}",
        reason=verdict.reason,
        score=verdict.score,
    )


def ensure_stage(conn: sqlite3.Connection, listing_id: str) -> None:
    conn.execute(
        "INSERT OR IGNORE INTO stage_state (listing_id, stage, status, updated_at)"
        " VALUES (?, 'S1', 'pending', ?)",
        (listing_id, now()),
    )


def transition(
    conn: sqlite3.Connection,
    listing_id: str,
    source: tuple[str, tuple[str, ...]],
    target: tuple[str, str],
    actor: str,
    action: str,
    reason: str = "",
    comment: str = "",
) -> bool:
    stage, statuses = source
    cursor = conn.execute(
        f"UPDATE stage_state SET stage = ?, status = ?, updated_at = ?"
        f" WHERE listing_id = ? AND stage = ? AND status IN ({', '.join('?' * len(statuses))})",
        (*target, now(), listing_id, stage, *statuses),
    )
    if cursor.rowcount:
        extra = {"comment": comment} if comment else {}
        add_event(conn, listing_id, actor, action, reason=reason, to=list(target), **extra)
    return bool(cursor.rowcount)


def transition_with_copies(
    conn: sqlite3.Connection,
    listing_id: str,
    source: tuple[str, tuple[str, ...]],
    target: tuple[str, str],
    actor: str,
    action: str,
    reason: str = "",
    comment: str = "",
) -> bool:
    if not transition(conn, listing_id, source, target, actor, action, reason, comment):
        return False
    copies = [
        row["id"]
        for row in conn.execute("SELECT id FROM listings WHERE duplicate_of = ?", (listing_id,))
    ]
    for copy_id in copies:
        ensure_stage(conn, copy_id)
        transition(conn, copy_id, source, target, actor, f"{action}_via_copy", reason)
    return True


UNDO_SOURCES = (("S2", ("active",)), ("S1", ("rejected",)))


def undo_s1(conn: sqlite3.Connection, listing_id: str, actor: str) -> bool:
    return any(
        transition_with_copies(conn, listing_id, source, ("S1", "pending"), actor, "s1_undo")
        for source in UNDO_SOURCES
    )


def update_stage_fields(
    conn: sqlite3.Connection, listing_id: str, actor: str, fields: dict[str, str]
) -> bool:
    allowed = {key: value for key, value in fields.items() if key in STAGE_FIELDS}
    if not allowed:
        return False
    assignments = ", ".join(f"{key} = ?" for key in allowed)
    cursor = conn.execute(
        f"UPDATE stage_state SET {assignments}, updated_at = ? WHERE listing_id = ?",
        (*allowed.values(), now(), listing_id),
    )
    if cursor.rowcount:
        add_event(conn, listing_id, actor, "edit", **allowed)
    return bool(cursor.rowcount)


def listing_from_row(row: sqlite3.Row) -> Listing:
    data = dict(row)
    data["photo_urls"] = json.loads(data["photo_urls"])
    return Listing.model_validate(data)


def verdicts_by_listing(conn: sqlite3.Connection, ids: list[str]) -> dict[str, dict]:
    rows = conn.execute(
        "SELECT * FROM verdicts WHERE listing_id IN (SELECT value FROM json_each(?))",
        (json.dumps(ids),),
    ).fetchall()
    grouped: dict[str, dict] = {}
    for row in rows:
        grouped.setdefault(row["listing_id"], {})[row["layer"]] = {
            "verdict": row["verdict"],
            "score": row["score"],
            "reason": row["reason"],
        }
    return grouped


def price_histories(conn: sqlite3.Connection, ids: list[str]) -> dict[str, list]:
    rows = conn.execute(
        "SELECT listing_id, price_pln, seen_at FROM price_history"
        " WHERE listing_id IN (SELECT value FROM json_each(?)) ORDER BY seen_at",
        (json.dumps(ids),),
    ).fetchall()
    grouped: dict[str, list] = {}
    for row in rows:
        grouped.setdefault(row["listing_id"], []).append([row["seen_at"], row["price_pln"]])
    return grouped


def copies_by_listing(conn: sqlite3.Connection, ids: list[str]) -> dict[str, list]:
    rows = conn.execute(
        "SELECT duplicate_of, source, url, price_pln FROM listings"
        " WHERE duplicate_of IN (SELECT value FROM json_each(?)) AND removed_at IS NULL",
        (json.dumps(ids),),
    ).fetchall()
    grouped: dict[str, list] = {}
    for row in rows:
        grouped.setdefault(row["duplicate_of"], []).append(
            {"source": row["source"], "url": row["url"], "price_pln": row["price_pln"]}
        )
    return grouped


def present(conn: sqlite3.Connection, rows: list[sqlite3.Row]) -> list[dict]:
    ids = [row["id"] for row in rows]
    verdicts = verdicts_by_listing(conn, ids)
    copies = copies_by_listing(conn, ids)
    prices = price_histories(conn, ids)
    items = []
    for row in rows:
        item = dict(row)
        original = json.loads(item["photo_urls"])
        item["photo_urls"] = [thumbnail_url(url) for url in original]
        item["photos_large"] = [large_url(url) for url in original]
        item["local_photos"] = json.loads(item["local_photos"])
        item["price_per_m2"] = (
            round(item["price_pln"] / item["area_m2"])
            if item["price_pln"] and item["area_m2"]
            else None
        )
        item["verdicts"] = verdicts.get(row["id"], {})
        copies_here = copies.get(row["id"], [])
        other_sources = {c["source"]: c for c in copies_here if c["source"] != item["source"]}
        item["also_on"] = list(other_sources.values())
        item["similar_units"] = len(copies_here) - len(other_sources)
        unit_prices = [p for p in [item["price_pln"], *(c["price_pln"] for c in copies_here)] if p]
        item["similar_price_range"] = (
            [min(unit_prices), max(unit_prices)] if item["similar_units"] and unit_prices else None
        )
        history = prices.get(row["id"], [])
        item["price_history"] = history
        item["price_drop"] = len(history) > 1 and (history[-1][1] or 0) < (history[0][1] or 0)
        items.append(item)
    return items


SCORE_ORDER = (
    "COALESCE((SELECT score FROM verdicts WHERE listing_id = l.id AND layer = 'L3'),"
    " (SELECT score FROM verdicts WHERE listing_id = l.id AND layer = 'L2'), 5) DESC"
)


def s1_queue(conn: sqlite3.Connection, llm_gate: bool, limit: int = 30) -> list[dict]:
    gate = (
        " AND EXISTS (SELECT 1 FROM verdicts WHERE listing_id = l.id AND layer = 'L3')"
        " AND l.extracted_hash IS NOT NULL"
        if llm_gate
        else ""
    )
    rows = conn.execute(
        "SELECT l.*, s.stage, s.status, s.notes, s.contact, s.visit_date FROM listings l"
        " JOIN stage_state s ON s.listing_id = l.id"
        " WHERE s.stage = 'S1' AND s.status = 'pending' AND l.removed_at IS NULL"
        " AND l.duplicate_of IS NULL"
        " AND NOT EXISTS (SELECT 1 FROM verdicts v WHERE v.listing_id = l.id"
        f" AND v.verdict = 'reject'){gate}"
        f" ORDER BY {SCORE_ORDER}, l.first_seen DESC LIMIT ?",
        (limit,),
    ).fetchall()
    return present(conn, rows)


def stage_items(conn: sqlite3.Connection, stage: str, statuses: tuple[str, ...]) -> list[dict]:
    rows = conn.execute(
        "SELECT l.*, s.stage, s.status, s.notes, s.contact, s.visit_date, s.updated_at"
        " FROM listings l JOIN stage_state s ON s.listing_id = l.id"
        f" WHERE s.stage = ? AND s.status IN ({', '.join('?' * len(statuses))})"
        " ORDER BY s.updated_at DESC",
        (stage, *statuses),
    ).fetchall()
    return present(conn, rows)
