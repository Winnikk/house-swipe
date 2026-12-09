import sqlite3

from house_swipe import pipeline, store
from house_swipe.models import Listing, Profile

DEMO_ROWS = (
    ("1", "Dom wolnostojący z ogrodem", "Osów", 1_180_000, 142, 5, 720, 2008),
    ("2", "Nowoczesny dom, cicha okolica", "Warszewo", 1_390_000, 128, 4, 540, 2019),
    ("3", "Dom do remontu, duża działka", "Gumieńce", 890_000, 155, 6, 1100, 1978),
    ("4", "Bliźniak z garażem", "Bezrzecze", 1_050_000, 118, 4, 380, 2015),
    ("5", "Przedwojenna willa", "Pogodno", 1_620_000, 148, 6, 610, 1934),
    ("6", "Dom w zabudowie szeregowej", "Dąbie", 760_000, 112, 4, 210, 2010),
    ("7", "Dom parterowy z poddaszem", "Głębokie", 1_240_000, 136, 5, 900, 2012),
)


def demo_listing(row: tuple) -> Listing:
    source_id, title, district, price, area, rooms, plot, year = row
    return Listing(
        source="demo",
        source_id=source_id,
        url=f"https://example.invalid/demo/{source_id}",
        property_type="house",
        title=f"[DEMO] {title}",
        description=f"Fake listing for UI testing. {title}, {district}, Szczecin.",
        price_pln=price,
        area_m2=area,
        rooms=rooms,
        plot_m2=plot,
        year_built=year,
        district=district,
        location_text=f"{district}, Szczecin, zachodniopomorskie",
    )


def seed(conn: sqlite3.Connection, profile: Profile) -> int:
    listings = [demo_listing(row) for row in DEMO_ROWS]
    pipeline.ingest(conn, listings, profile, store.now())
    conn.execute("UPDATE listings SET details_fetched = 1 WHERE source = 'demo'")
    conn.commit()
    return len(listings)
