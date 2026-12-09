from pathlib import Path

from house_swipe.scrape import SOURCES, gratka, jsonld, morizon, nieruchomosci_online

FIXTURES = Path(__file__).parent / "fixtures"


def wrap(name: str, pager: str = "") -> str:
    data = (FIXTURES / name).read_text()
    return f'<html><script type="application/ld+json">{data}</script>{pager}</html>'


def test_registry_has_all_sources():
    assert set(SOURCES) == {"otodom", "rynekpierwotny", "gratka", "morizon", "nieruchomosci-online"}


def test_jsonld_offers_and_pages():
    page = wrap("gratka_search_ld.json", '<a href="?page=2">2</a><a href="?page=7">7</a>')
    assert len(jsonld.offers(page)) == 2
    assert jsonld.page_count(page, "page") == 7
    assert jsonld.offers("<html>broken <script type='application/ld+json'>{oops</script>") == []


def test_gratka_parse():
    listings, pages = gratka.parse_search(wrap("gratka_search_ld.json"), "house")
    assert pages == 1
    kijewo, gumience = listings
    assert kijewo.id == "gratka:41791579"
    assert (kijewo.price_pln, kijewo.area_m2, kijewo.rooms) == (1130000, 120, 5)
    assert kijewo.district == "Kijewo"
    assert "szczecin" in kijewo.location_text
    assert kijewo.photo_urls[0].startswith("https://img1.staticmorizon.com.pl/")
    assert gumience.district == "Gumieńce"
    assert gumience.building_type == "detached"


def test_gratka_urls():
    assert gratka.search_url("house", 1) == "https://gratka.pl/nieruchomosci/domy/szczecin"
    assert gratka.search_url("house", 3).endswith("?page=3")


def test_nieruchomosci_online_parse():
    page = wrap("no_search_ld.json", '<a href="szukaj.html?3,dom,sprzedaz,,Szczecin&amp;p=5">5</a>')
    listings, pages = nieruchomosci_online.parse_search(page, "house")
    assert pages == 5
    first, second = listings
    assert first.id == "nieruchomosci-online:27137809"
    assert (first.price_pln, first.area_m2, first.rooms) == (1150000, 146, 6)
    assert first.building_type == "semi_detached"
    assert second.id == "nieruchomosci-online:26954704"
    assert second.district == "Warszewo"


def test_nieruchomosci_online_urls():
    assert nieruchomosci_online.search_url("house", 2).endswith("Szczecin&p=2")


def test_morizon_parse_assumed_format():
    page = (
        '<script type="application/ld+json">{"@type":"Offer","name":"Dom 130 m2","price":"1100000",'
        '"url":"https://www.morizon.pl/oferta/sprzedaz-dom-szczecin-pogodno-130m2-mzn2045123456",'
        '"itemOffered":{"@type":"House","floorSize":{"value":"130"},"numberOfRooms":5,'
        '"address":{"addressLocality":"Szczecin"}}}</script>'
    )
    listings, _ = morizon.parse_search(page, "house")
    assert listings[0].id == "morizon:2045123456"
    assert listings[0].district == "Pogodno"
