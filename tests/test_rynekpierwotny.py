import json
from pathlib import Path

from house_swipe.scrape import rynekpierwotny as rp

FIXTURES = Path(__file__).parent / "fixtures"


def fixture(name: str) -> str:
    return (FIXTURES / name).read_text()


def search_html() -> str:
    return (
        "<html><script>\n        window.__INITIAL_STATE__ = "
        f"{fixture('rp_search_state.json').strip()};\n"
        '    window.__INITIAL_ENV__ = {"a":1};\n</script></html>'
    )


def units_page2() -> str:
    return json.dumps(
        {
            "page": 2,
            "count": 3,
            "next": None,
            "results": [
                {
                    "id": 999,
                    "number": "9",
                    "area": 140.0,
                    "rooms": 5,
                    "price": 1150000,
                    "for_sale": True,
                    "is_reserved": True,
                },
            ],
        }
    )


def fake_fetch(calls: list[str]):
    def fetch(url: str) -> str:
        calls.append(url)
        if "/s/nowe-domy-szczecin/" in url:
            return search_html()
        if "/offers/offer/" in url:
            return fixture("rp_offer_17217.json")
        if "properties/property" in url:
            return fixture("rp_units_page1.json") if "page=1" in url else units_page2()
        raise AssertionError(url)

    return fetch


def test_initial_state_and_search():
    offers, pages = rp.parse_search(rp.initial_state(search_html()))
    assert pages == 1
    assert [offer["id"] for offer in offers] == [19073, 17217, 18629]


def test_initial_state_garbage():
    assert rp.initial_state("<html>nothing</html>") == {}


def test_scrape_builds_unit_listings(profile):
    calls: list[str] = []
    listings = rp.scrape("house", profile, fake_fetch(calls))
    assert not any("offer=18629" in call for call in calls)
    ids = {listing.id for listing in listings}
    assert "rynekpierwotny:19073-1254842" in ids
    assert not any(listing.id.endswith("-999") for listing in listings)
    unit = next(listing for listing in listings if listing.id == "rynekpierwotny:19073-1254831")
    assert unit.price_pln == 1340228
    assert unit.area_m2 == 135.15
    assert unit.rooms == 4
    assert unit.district == "Gumieńce"
    assert "Szczecin" in unit.location_text
    assert unit.year_built == 2025
    assert (round(unit.lat, 3), round(unit.lon, 3)) == (53.409, 14.485)
    assert unit.url.endswith(
        "/oferty/asset-home-przedstawiciel-dewelopera/koscieliska-szczecin-gumience-19073/"
    )
    assert unit.photo_urls[0].endswith("koscieliska_56f4da.jpg?format=auto&height=428&width=760")
    assert "miejsca parkingowe" in unit.description


def test_scrape_only_houses(profile):
    assert rp.scrape("apartment", profile, fake_fetch([])) == []


def test_infer_building_type():
    assert rp.infer_building_type("domy w zabudowie bliźniaczej") == "semi_detached"
    assert rp.infer_building_type("Dom wolnostojący") == "detached"
    assert rp.infer_building_type("segment szeregowy") == "ribbon"
    assert rp.infer_building_type("dom") is None


def test_search_url_radius(profile):
    assert "distance=10" in rp.search_url(profile.model_copy(update={"radius_km": 10}), 1)
    assert "page=2" in rp.search_url(profile, 2)
