from conftest import SEARCH_ITEMS, detail_page, search_page

from house_swipe.scrape import otodom


def test_parse_search_maps_fields():
    listings, pages = otodom.parse_search(otodom.next_data(search_page(SEARCH_ITEMS, 4)), "house")
    assert pages == 4
    assert len(listings) == 3
    first = listings[0]
    assert first.id == "otodom:1"
    assert first.url == "https://www.otodom.pl/pl/oferta/pogodno-dom-ID1"
    assert (first.price_pln, first.area_m2, first.rooms, first.plot_m2) == (1_200_000, 130, 5, 600)
    assert first.district == "Pogodno"
    assert first.street == "ul. Testowa 5"
    assert first.photo_urls == ["https://img.test/1/l.jpg"]


def test_parse_search_tolerates_missing_data():
    assert otodom.parse_search({}, "house") == ([], 1)
    listings, _ = otodom.parse_search(otodom.next_data(search_page([{"id": 9}])), "house")
    assert listings == []


def test_search_url_uses_widened_ranges(profile):
    url = otodom.search_url("house", profile, 2)
    assert url.startswith("https://www.otodom.pl/pl/wyniki/sprzedaz/dom/")
    assert "priceMax=1650000" in url
    assert "areaMin=90" in url
    assert "page=2" in url


def test_parse_detail():
    detail = otodom.parse_detail(otodom.next_data(detail_page()))
    assert detail["description"] == "Piękny dom, cicha okolica"
    assert detail["year_built"] == 2010
    assert detail["photo_urls"] == ["https://img.test/d/1/image", "https://img.test/d/2/image"]
    assert detail["plot_m2"] == 650
    assert (detail["lat"], detail["lon"]) == (53.45, 14.49)
    assert detail["building_type"] == "semi_detached"
    assert detail["has_garage"] is True
    assert detail["construction_status"] == "unfinished_open"


def test_parse_detail_without_extras():
    detail = otodom.parse_detail({"props": {"pageProps": {"ad": {"target": {}}}}})
    assert detail["has_garage"] is None
    assert detail["building_type"] is None


def test_thumbnail_url():
    from house_swipe.photos import thumbnail_url

    base = "https://ireland.apollo.olxcdn.com/v1/files/abc/image"
    assert thumbnail_url(base) == base + ";s=640x480"
    assert thumbnail_url(base + ";s=1280x1024;q=80") == base + ";s=640x480;q=80"


def test_scrape_follows_pages(profile):
    calls = []

    def fetch(url):
        calls.append(url)
        return search_page(SEARCH_ITEMS, total_pages=10)

    listings = otodom.scrape("house", profile, fetch)
    assert len(calls) == profile.max_pages
    assert len(listings) == 3


def test_search_url_market_and_radius(profile):
    url = otodom.search_url(
        "house", profile.model_copy(update={"market": "primary", "radius_km": 10}), 1
    )
    assert "market=PRIMARY" in url
    assert "distanceRadius=10" in url
    assert "market=" not in otodom.search_url("house", profile, 1)


def test_parse_detail_real_fixture():
    import json
    from pathlib import Path

    data = json.loads((Path(__file__).parent / "fixtures/otodom_detail_real.json").read_text())
    detail = otodom.parse_detail(data)
    assert detail["description"].startswith("Nowoczesny dom jednorodzinny")
    assert len(detail["photo_urls"]) == 2
    assert detail["photo_urls"][0].endswith("/image")
    assert detail["plot_m2"] == 1053
    assert detail["building_type"] == "detached"
    assert detail["has_garage"] is True
    assert detail["lat"] == 53.48229
