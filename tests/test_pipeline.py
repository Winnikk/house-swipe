import json

from conftest import SEARCH_ITEMS, otodom_item

from house_swipe import llm_io, pipeline, store


def test_run_filters_and_queues(conn, profile, fake_fetchers, tmp_path):
    profile = profile.model_copy(update={"download_photos": True})
    stats = pipeline.run(conn, profile, fake_fetchers(), tmp_path / "photos", log=lambda _: None)
    assert stats["new"] == 3
    queue_ids = {item["id"] for item in store.s1_queue(conn, llm_gate=False)}
    assert queue_ids == {"otodom:1", "otodom:3"}
    pogodno = conn.execute("SELECT * FROM listings WHERE id = 'otodom:1'").fetchone()
    assert pogodno["details_fetched"] == 1
    assert pogodno["year_built"] == 2010
    assert pogodno["has_garage"] == 1
    assert pogodno["building_type"] == "semi_detached"
    assert pogodno["lat"] == 53.45
    assert len(json.loads(pogodno["local_photos"])) == 2


def test_listings_without_photos_get_refetched(conn, profile, fake_fetchers, tmp_path):
    photos = tmp_path / "photos"
    pipeline.run(conn, profile, fake_fetchers(), photos, log=lambda _: None)
    conn.execute("UPDATE listings SET photo_urls = '[]' WHERE id = 'otodom:1'")
    stats = pipeline.enrich(conn, profile, fake_fetchers(), photos, log=lambda _: None)
    assert sum(v for k, v in stats.items() if k.startswith("detail_l1_")) == 1


def test_second_run_detects_price_drop_and_removal(conn, profile, fake_fetchers, tmp_path):
    photos = tmp_path / "photos"
    pipeline.run(conn, profile, fake_fetchers(), photos, log=lambda _: None)
    cheaper = [otodom_item(1, "pogodno-dom-ID1", ["Pogodno, Zachód, Szczecin"], price=1_100_000)]
    stats = pipeline.run(conn, profile, fake_fetchers(items=cheaper), photos, log=lambda _: None)
    assert stats["changed"] == 1
    assert stats["removed"] == 2
    item = next(i for i in store.s1_queue(conn, False) if i["id"] == "otodom:1")
    assert item["price_drop"] is True


def test_empty_scrape_does_not_mark_everything_removed(conn, profile, fake_fetchers, tmp_path):
    pipeline.run(conn, profile, fake_fetchers(), tmp_path, log=lambda _: None)
    stats = pipeline.run(conn, profile, fake_fetchers(items=[]), tmp_path, log=lambda _: None)
    assert stats["removed"] == 0


def test_export_import_roundtrip(conn, profile, fake_fetchers, tmp_path):
    pipeline.run(conn, profile, fake_fetchers(), tmp_path / "photos", log=lambda _: None)
    batch_path = tmp_path / "batch.json"
    assert llm_io.export_batch(conn, profile, batch_path) == 2
    batch = json.loads(batch_path.read_text())
    target = next(item for item in batch["listings"] if item["id"] == "otodom:1")
    assert target["needs"] == ["extract", "L2", "L3"]
    verdicts = tmp_path / "verdicts.json"
    verdicts.write_text(
        json.dumps(
            {
                "verdicts": [
                    {
                        "id": "otodom:1",
                        "content_hash": target["content_hash"],
                        "layer": "L2",
                        "verdict": "reject",
                        "score": 2,
                        "reason": "next to railway",
                    },
                    {
                        "id": "otodom:999",
                        "content_hash": "x",
                        "layer": "L2",
                        "verdict": "accept",
                        "reason": "unknown id is ignored",
                    },
                ],
                "extractions": [{"id": "otodom:3", "town": "Szczecin", "bank": "left"}],
            }
        )
    )
    assert llm_io.import_verdicts(conn, verdicts, profile) == {"extractions": 1, "verdicts": 1}
    assert {item["id"] for item in store.s1_queue(conn, False)} == {"otodom:3"}
    assert llm_io.export_batch(conn, profile, batch_path) == 1
    assert llm_io.import_verdicts(conn, verdicts, profile) == {"extractions": 0, "verdicts": 0}


def test_llm_gate_requires_extraction(conn, profile, fake_fetchers, tmp_path):
    pipeline.run(conn, profile, fake_fetchers(), tmp_path, log=lambda _: None)
    digest = conn.execute("SELECT content_hash FROM listings WHERE id = 'otodom:3'").fetchone()[0]
    reviewed = [
        {
            "id": "otodom:3",
            "content_hash": digest,
            "layer": layer,
            "verdict": "accept",
            "score": 7,
            "reason": "ok",
        }
        for layer in ("L2", "L3")
    ]
    verdicts = tmp_path / "verdicts.json"
    verdicts.write_text(json.dumps({"verdicts": reviewed}))
    llm_io.import_verdicts(conn, verdicts, profile)
    assert store.s1_queue(conn, llm_gate=True) == []
    found = {"id": "otodom:3", "town": "Szczecin", "district": "Pogodno", "bank": "left"}
    verdicts.write_text(json.dumps({"verdicts": [], "extractions": [found]}))
    assert llm_io.import_verdicts(conn, verdicts, profile)["extractions"] == 1
    assert [item["id"] for item in store.s1_queue(conn, llm_gate=True)] == ["otodom:3"]


def test_llm_gate_requires_l3(conn, profile, fake_fetchers, tmp_path):
    pipeline.run(conn, profile, fake_fetchers(), tmp_path, log=lambda _: None)
    assert store.s1_queue(conn, llm_gate=True) == []


def test_unchanged_listing_not_rejudged(conn, profile, fake_fetchers, tmp_path):
    pipeline.run(conn, profile, fake_fetchers(), tmp_path, log=lambda _: None)
    stats = pipeline.run(
        conn, profile, fake_fetchers(items=SEARCH_ITEMS), tmp_path, log=lambda _: None
    )
    assert stats["same"] == 3
    assert not any(key.startswith("l1_") for key in stats)


def test_rejudge_applies_new_profile(conn, profile, fake_fetchers, tmp_path):
    from house_swipe.models import Range

    pipeline.run(conn, profile, fake_fetchers(), tmp_path, log=lambda _: None)
    stricter = profile.model_copy(update={"price_pln": Range(max=500_000)})
    stats = pipeline.rejudge_all(conn, stricter)
    assert stats["l1_reject"] == 3
    assert store.s1_queue(conn, False) == []


def test_migrate_adds_columns_to_old_db(tmp_path):
    import sqlite3

    path = tmp_path / "old.db"
    old = sqlite3.connect(path)
    old.execute("CREATE TABLE listings (id TEXT PRIMARY KEY)")
    old.commit()
    old.close()
    columns = {row[1] for row in store.connect(path).execute("PRAGMA table_info(listings)")}
    assert {"building_type", "has_garage", "construction_status"} <= columns


def test_photos_not_stored_by_default(conn, profile, fake_fetchers, tmp_path):
    photos = tmp_path / "photos"
    pipeline.run(conn, profile, fake_fetchers(), photos, log=lambda _: None)
    assert not photos.exists() or not any(photos.rglob("*.*"))
    row = conn.execute("SELECT photo_urls FROM listings WHERE id = 'otodom:1'").fetchone()
    assert json.loads(row["photo_urls"])


def test_export_downloads_photos_for_l3_only(conn, profile, fake_fetchers, tmp_path):
    pipeline.run(conn, profile, fake_fetchers(), tmp_path / "photos", log=lambda _: None)
    fetched = []

    def fetch_photos(listing_id, urls):
        fetched.append(listing_id)
        return [f"/tmp/{listing_id}.webp"]

    llm_io.export_batch(conn, profile, tmp_path / "batch.json", fetch_photos=fetch_photos)
    batch = json.loads((tmp_path / "batch.json").read_text())
    assert sorted(fetched) == ["otodom:1", "otodom:3"]
    assert batch["listings"][0]["photos"][0].endswith(".webp")


def test_scrape_retries_then_gives_up():
    from types import SimpleNamespace

    calls = []

    def flaky(property_type, profile, fetch):
        calls.append(1)
        if len(calls) < 2:
            raise TimeoutError("asleep")
        return ["ok"]

    module = SimpleNamespace(scrape=flaky)
    fetchers = SimpleNamespace(html=None)
    logged = []
    assert pipeline.scrape_with_retry(
        module, "x", "house", None, fetchers, logged.append, (0, 0)
    ) == ["ok"]
    calls.clear()
    broken = SimpleNamespace(scrape=lambda *_: (_ for _ in ()).throw(TimeoutError("down")))
    assert (
        pipeline.scrape_with_retry(broken, "x", "house", None, fetchers, logged.append, (0, 0))
        is None
    )
    assert len(logged) == 3
