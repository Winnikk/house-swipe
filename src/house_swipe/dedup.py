import math
import sqlite3

MAX_DISTANCE_KM = 0.25
MAX_AREA_DIFF_M2 = 2.0
MAX_PRICE_DIFF = 0.05


def distance_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    dlat, dlon = math.radians(lat2 - lat1), math.radians(lon2 - lon1)
    a = (
        math.sin(dlat / 2) ** 2
        + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlon / 2) ** 2
    )
    return 6371 * 2 * math.asin(math.sqrt(a))


MAX_SIBLING_PRICE_DIFF = 0.15


def close_prices(a: float | None, b: float | None, tolerance: float = MAX_PRICE_DIFF) -> bool:
    if not a or not b:
        return True
    return abs(a - b) / max(a, b) <= tolerance


def same_rooms(a: int | None, b: int | None) -> bool:
    return a is None or b is None or a == b


def near(a: sqlite3.Row, b: sqlite3.Row) -> bool:
    return (
        distance_km(a["lat"], a["lon"], b["lat"], b["lon"]) <= MAX_DISTANCE_KM
        and abs(a["area_m2"] - b["area_m2"]) <= MAX_AREA_DIFF_M2
    )


def same_property(a: sqlite3.Row, b: sqlite3.Row) -> bool:
    if not near(a, b):
        return False
    if a["source"] != b["source"]:
        return close_prices(a["price_pln"], b["price_pln"])
    return same_rooms(a["rooms"], b["rooms"]) and close_prices(
        a["price_pln"], b["price_pln"], MAX_SIBLING_PRICE_DIFF
    )


def assign_duplicates(conn: sqlite3.Connection) -> int:
    rows = conn.execute(
        "SELECT l.id, l.source, l.lat, l.lon, l.area_m2, l.rooms, l.price_pln FROM listings l"
        " LEFT JOIN stage_state s ON s.listing_id = l.id"
        " WHERE l.removed_at IS NULL AND l.lat IS NOT NULL AND l.lon IS NOT NULL"
        " AND l.area_m2 IS NOT NULL"
        " ORDER BY CASE WHEN s.stage IN ('S2', 'S3') THEN 0 ELSE 1 END, l.first_seen, l.id"
    ).fetchall()
    canonical: list[sqlite3.Row] = []
    links: dict[str, str | None] = {}
    for row in rows:
        match = next((kept for kept in canonical if same_property(kept, row)), None)
        links[row["id"]] = match["id"] if match else None
        if match is None:
            canonical.append(row)
    conn.executemany(
        "UPDATE listings SET duplicate_of = ? WHERE id = ?",
        [(target, listing_id) for listing_id, target in links.items()],
    )
    return sum(1 for target in links.values() if target)
