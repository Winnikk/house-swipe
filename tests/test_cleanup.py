import json
from datetime import UTC, datetime

from house_swipe import cleanup, store
from house_swipe.models import Listing, Verdict


def add(conn, source_id, removed_at=None, verdict="accept", stage=None, photos=()):
    listing = Listing(
        source="t",
        source_id=source_id,
        url=f"https://t/{source_id}",
        property_type="house",
        description="long text",
        price_pln=1_000_000,
        area_m2=130,
    )
    store.upsert_listing(conn, listing, "2026-10-01T00:00:00+00:00")
    store.save_verdict(
        conn,
        listing.id,
        Verdict(layer="L1", verdict=verdict, reason="r"),
        store.content_hash(listing),
        "system",
    )
    conn.execute(
        "UPDATE listings SET removed_at = ?, local_photos = ?, details_fetched = 1 WHERE id = ?",
        (removed_at, json.dumps(list(photos)), listing.id),
    )
    if stage:
        store.ensure_stage(conn, listing.id)
        conn.execute("UPDATE stage_state SET stage = ? WHERE listing_id = ?", (stage, listing.id))
    return listing.id


def test_cleanup(conn, tmp_path):
    photos = tmp_path / "photos"
    (photos / "ab").mkdir(parents=True)
    needed = photos / "ab" / "needed.webp"
    stale = photos / "ab" / "stale.webp"
    needed.write_bytes(b"x")
    stale.write_bytes(b"x")
    (photos / "old_dir").mkdir()
    (photos / "old_dir" / "0.jpg").write_bytes(b"x")

    pending = add(conn, "pending", photos=[str(needed)])
    gone_old = add(conn, "gone", removed_at="2026-10-01T00:00:00+00:00")
    gone_review = add(conn, "kept", removed_at="2026-10-01T00:00:00+00:00", stage="S2")
    gone_recent = add(conn, "recent", removed_at="2026-11-29T00:00:00+00:00")
    rejected = add(conn, "rejected", verdict="reject", photos=[str(stale)])

    stats = cleanup.run(conn, photos, 30, now=datetime(2026, 11, 30, tzinfo=UTC))

    ids = {row[0] for row in conn.execute("SELECT id FROM listings")}
    assert gone_old not in ids
    assert {pending, gone_review, gone_recent, rejected} <= ids
    assert (
        conn.execute("SELECT count(*) FROM events WHERE listing_id = ?", (gone_old,)).fetchone()[0]
        == 0
    )
    assert needed.exists() and not stale.exists()
    assert not (photos / "old_dir").exists()
    description = conn.execute(
        "SELECT description FROM listings WHERE id = ?", (rejected,)
    ).fetchone()[0]
    assert description == ""
    local = conn.execute("SELECT local_photos FROM listings WHERE id = ?", (rejected,)).fetchone()[
        0
    ]
    assert local == "[]"
    assert stats["gone_listings_deleted"] == 1
    assert stats["photo_files_deleted"] == 2


def test_trim_log(tmp_path):
    log = tmp_path / "daily.log"
    log.write_bytes(b"x" * (cleanup.LOG_LIMIT_BYTES + 10))
    assert cleanup.trim_log(log)
    assert log.stat().st_size == cleanup.LOG_LIMIT_BYTES // 2


def test_rejected_by_human_slimmed(conn):
    listing_id = add(conn, "human", stage="S1")
    conn.execute("UPDATE stage_state SET status = 'rejected' WHERE listing_id = ?", (listing_id,))
    conn.execute("UPDATE listings SET photo_urls = '[\"https://x/1\"]' WHERE id = ?", (listing_id,))
    assert cleanup.slim_rejected(conn) == 1
    row = conn.execute(
        "SELECT description, photo_urls, price_pln FROM listings WHERE id = ?", (listing_id,)
    ).fetchone()
    assert (row[0], row[1], row[2]) == ("", "[]", 1_000_000)
