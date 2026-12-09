import json
import sqlite3
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path

from house_swipe.extract import EXTRACTION_VERSION
from house_swipe.llm_io import CANDIDATES

KEPT_STAGES = ("S2", "S3")
LOG_LIMIT_BYTES = 1_000_000
RELATED_TABLES = ("verdicts", "price_history", "stage_state", "events")


def photos_still_needed(conn: sqlite3.Connection) -> set[Path]:
    rows = conn.execute(CANDIDATES, (EXTRACTION_VERSION, 10_000)).fetchall()
    return {
        Path(path).resolve()
        for row in rows
        if row["l2_verdict"] != "reject"
        for path in json.loads(row["local_photos"])
    }


def prune_photos(conn: sqlite3.Connection, base: Path) -> int:
    if not base.exists():
        return 0
    keep = photos_still_needed(conn)
    files = [path for path in base.rglob("*") if path.is_file() and path.resolve() not in keep]
    for path in files:
        path.unlink()
    for folder in sorted((p for p in base.rglob("*") if p.is_dir()), reverse=True):
        if not any(folder.iterdir()):
            folder.rmdir()
    rows = conn.execute("SELECT id, local_photos FROM listings WHERE local_photos != '[]'")
    conn.executemany(
        "UPDATE listings SET local_photos = ? WHERE id = ?",
        [
            (
                json.dumps(
                    [path for path in json.loads(row["local_photos"]) if Path(path).exists()]
                ),
                row["id"],
            )
            for row in rows.fetchall()
        ],
    )
    return len(files)


def prune_gone_listings(conn: sqlite3.Connection, days: int, now: datetime) -> int:
    cutoff = (now - timedelta(days=days)).isoformat(timespec="seconds")
    ids = [
        row["id"]
        for row in conn.execute(
            "SELECT id FROM listings WHERE removed_at IS NOT NULL AND removed_at < ?"
            " AND id NOT IN (SELECT listing_id FROM stage_state WHERE stage IN"
            f" ({', '.join('?' * len(KEPT_STAGES))}))",
            (cutoff, *KEPT_STAGES),
        )
    ]
    batch = json.dumps(ids)
    for table in RELATED_TABLES:
        conn.execute(
            f"DELETE FROM {table} WHERE listing_id IN (SELECT value FROM json_each(?))", (batch,)
        )
    conn.execute("DELETE FROM listings WHERE id IN (SELECT value FROM json_each(?))", (batch,))
    return len(ids)


REJECTED = (
    "SELECT listing_id FROM verdicts WHERE verdict = 'reject'"
    " UNION SELECT listing_id FROM stage_state WHERE status IN ('rejected', 'dropped')"
)


def slim_rejected(conn: sqlite3.Connection) -> int:
    cursor = conn.execute(
        "UPDATE listings SET description = '', photo_urls = '[]', local_photos = '[]',"
        " street = NULL"
        f" WHERE id IN ({REJECTED})"
        " AND id NOT IN (SELECT listing_id FROM stage_state WHERE stage IN ('S2', 'S3')"
        " AND status NOT IN ('dropped'))"
        " AND (description != '' OR photo_urls != '[]' OR local_photos != '[]')"
    )
    return cursor.rowcount


def trim_log(path: Path) -> bool:
    if path.exists() and path.stat().st_size > LOG_LIMIT_BYTES:
        path.write_bytes(path.read_bytes()[-LOG_LIMIT_BYTES // 2 :])
        return True
    return False


def run(
    conn: sqlite3.Connection,
    photos: Path,
    keep_removed_days: int,
    log_file: Path | None = None,
    now: datetime | None = None,
) -> Counter:
    stats = Counter(
        {
            "gone_listings_deleted": prune_gone_listings(
                conn, keep_removed_days, now or datetime.now(UTC)
            ),
            "rejected_descriptions_cleared": slim_rejected(conn),
            "photo_files_deleted": prune_photos(conn, photos),
        }
    )
    conn.commit()
    conn.execute("VACUUM")
    if log_file and trim_log(log_file):
        stats["log_trimmed"] = 1
    return stats
