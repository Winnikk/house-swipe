import re
from collections.abc import Callable

from house_swipe.districts import resolve
from house_swipe.models import Listing, Profile, PropertyType
from house_swipe.scrape import detail, jsonld

SOURCE = "nieruchomosci-online"
BASE = "https://www.nieruchomosci-online.pl"
KINDS = {"house": "dom", "apartment": "mieszkanie"}
ID_PATTERN = re.compile(r"/(\d+)\.html")
SKIP = {"dom", "nowy", "na", "sprzedaz", "mieszkanie", "www", "https"}

FetchHtml = Callable[[str], str]


def search_url(property_type: PropertyType, page: int) -> str:
    url = f"{BASE}/szukaj.html?3,{KINDS[property_type]},sprzedaz,,Szczecin"
    return f"{url}&p={page}" if page > 1 else url


def to_listing(offer: dict, property_type: PropertyType) -> Listing | None:
    match = ID_PATTERN.search(offer["url"])
    if not match:
        return None
    tokens = [t for t in jsonld.slug_tokens(offer["url"]) if t not in SKIP]
    listing = jsonld.offer_listing(offer, SOURCE, match.group(1), property_type, tokens)
    district, _ = resolve([listing.location_text, listing.description[:200]])
    return listing.model_copy(update={"district": district})


def parse_search(page_html: str, property_type: PropertyType) -> tuple[list[Listing], int]:
    listings = [to_listing(offer, property_type) for offer in jsonld.offers(page_html)]
    return [item for item in listings if item], jsonld.page_count(page_html, "p")


def scrape(property_type: PropertyType, profile: Profile, fetch: FetchHtml) -> list[Listing]:
    first, pages = parse_search(fetch(search_url(property_type, 1)), property_type)
    rest = [
        listing
        for page in range(2, min(pages, profile.max_pages) + 1)
        for listing in parse_search(fetch(search_url(property_type, page)), property_type)[0]
    ]
    return list({listing.id: listing for listing in [*first, *rest]}.values())


def fetch_detail(url: str, fetch: FetchHtml) -> dict:
    return detail.parse(fetch(url))
