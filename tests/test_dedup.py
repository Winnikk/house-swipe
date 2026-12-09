from house_swipe import dedup, store
from house_swipe.models import Listing


def listing(source, source_id, lat=53.41, lon=14.485, area=135.0, price=1_300_000) -> Listing:
    return Listing(
        source=source,
        source_id=source_id,
        url=f"https://{source}/{source_id}",
        property_type="house",
        price_pln=price,
        area_m2=area,
        lat=lat,
        lon=lon,
        district="Gumieńce",
        location_text="Gumieńce, Zachód, Szczecin",
    )


def test_distance():
    assert dedup.distance_km(53.41, 14.485, 53.41, 14.485) == 0
    assert 0.9 < dedup.distance_km(53.41, 14.485, 53.419, 14.485) < 1.1


def test_assign_duplicates(conn):
    for item in [
        listing("otodom", "1"),
        listing("rynekpierwotny", "a", lat=53.4105, area=135.15, price=1_340_228),
        listing("rynekpierwotny", "b", area=124.5),
        listing("otodom", "2", lat=53.43),
        listing("otodom", "3", area=135.5),
    ]:
        store.upsert_listing(conn, item, "2026-11-28T00:00:00")
    assert dedup.assign_duplicates(conn) == 2
    links = dict(conn.execute("SELECT id, duplicate_of FROM listings").fetchall())
    assert links["rynekpierwotny:a"] == "otodom:1"
    assert links["otodom:3"] == "otodom:1"
    assert links["rynekpierwotny:b"] is None


def test_duplicates_hidden_from_queue_and_shown_as_copies(conn):
    for item in [listing("otodom", "1"), listing("rynekpierwotny", "a")]:
        store.upsert_listing(conn, item, "2026-11-28T00:00:00")
        store.ensure_stage(conn, item.id)
    dedup.assign_duplicates(conn)
    queue = store.s1_queue(conn, llm_gate=False)
    assert [item["id"] for item in queue] == ["otodom:1"]
    assert queue[0]["also_on"][0]["source"] == "rynekpierwotny"


def unit(source_id, area=135.0, rooms=5, price=1_300_000, lat=53.41):
    item = listing("otodom", source_id, lat=lat, area=area, price=price)
    return item.model_copy(update={"rooms": rooms})


def test_siblings_in_one_investment_grouped(conn):
    for item in [
        unit("a1"),
        unit("a2", area=135.5, price=1_350_000),
        unit("a3", price=1_420_000),
        unit("b1", area=150.0),
        unit("c1", rooms=4),
        unit("far", lat=53.43),
    ]:
        store.upsert_listing(conn, item, "2026-11-28T00:00:00")
    dedup.assign_duplicates(conn)
    links = dict(conn.execute("SELECT id, duplicate_of FROM listings").fetchall())
    assert links["otodom:a2"] == "otodom:a1"
    assert links["otodom:a3"] == "otodom:a1"
    assert links["otodom:b1"] is None
    assert links["otodom:c1"] is None
    assert links["otodom:far"] is None


def test_card_shows_similar_units_and_decision_applies_to_all(conn):
    items = [unit("a1"), unit("a2", price=1_350_000), listing("gratka", "x")]
    for day, item in enumerate(items, start=1):
        store.upsert_listing(conn, item, f"2026-11-0{day}T00:00:00")
        store.ensure_stage(conn, item.id)
    dedup.assign_duplicates(conn)
    card = store.s1_queue(conn, llm_gate=False)[0]
    assert card["similar_units"] == 1
    assert card["similar_price_range"] == [1_300_000, 1_350_000]
    assert [c["source"] for c in card["also_on"]] == ["gratka"]
    store.transition_with_copies(
        conn, "otodom:a1", ("S1", ("pending",)), ("S1", "rejected"), "me", "s1_reject"
    )
    statuses = dict(conn.execute("SELECT listing_id, status FROM stage_state").fetchall())
    assert set(statuses.values()) == {"rejected"}
