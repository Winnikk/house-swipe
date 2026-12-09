import re
from collections.abc import Callable
from typing import Any

from house_swipe.districts import resolve
from house_swipe.models import Listing, Profile, PropertyType
from house_swipe.scrape import detail, jsonld
from house_swipe.scrape.otodom import dig, to_float

SOURCE = "gratka"
BASE = "https://gratka.pl"
PATHS = {"house": "domy", "apartment": "mieszkania"}
ID_PATTERN = re.compile(r"/ob/(\d+)")

FetchHtml = Callable[[str], str]


def search_url(property_type: PropertyType, page: int) -> str:
    url = f"{BASE}/nieruchomosci/{PATHS[property_type]}/szczecin"
    return f"{url}?page={page}" if page > 1 else url


def to_listing(offer: dict, property_type: PropertyType) -> Listing | None:
    match = ID_PATTERN.search(offer["url"])
    if not match:
        return None
    tokens = [
        t for t in jsonld.slug_tokens(offer["url"]) if t not in {"nieruchomosci", "ob", "dom"}
    ]
    listing = jsonld.offer_listing(offer, SOURCE, match.group(1), property_type, tokens)
    district, _ = resolve([listing.location_text])
    return listing.model_copy(update={"district": district})


def parse_search(page_html: str, property_type: PropertyType) -> tuple[list[Listing], int]:
    listings = [to_listing(offer, property_type) for offer in jsonld.offers(page_html)]
    return [item for item in listings if item], jsonld.page_count(page_html, "page")


def scrape(property_type: PropertyType, profile: Profile, fetch: FetchHtml) -> list[Listing]:
    first, pages = parse_search(fetch(search_url(property_type, 1)), property_type)
    rest = [
        listing
        for page in range(2, min(pages, profile.max_pages) + 1)
        for listing in parse_search(fetch(search_url(property_type, page)), property_type)[0]
    ]
    return list({listing.id: listing for listing in [*first, *rest]}.values())


PHOTO_URL = "https://thumbs.cdngr.pl/thumb/{id}/3x2_l:fill_and_crop/{name}.jpg"


def property_data(payload: Any) -> dict:
    found = (item["propertyData"] for item in jsonld.walk(payload) if "propertyData" in item)
    return next((data for data in found if isinstance(data, dict)), {})


def photo_urls(data: dict) -> list[str]:
    photos = data.get("photos") or []
    return [
        PHOTO_URL.format(id=photo["id"], name=photo.get("name") or "zdjecie")
        for photo in photos
        if isinstance(photo, dict) and photo.get("id")
    ]


def parse_detail(page_html: str) -> dict:
    generic = detail.parse(page_html)
    data = property_data(detail.nuxt_payload(page_html))
    center = dig(data, "location", "map", "center") or {}
    lat, lon = to_float(center.get("latitude")), to_float(center.get("longitude"))
    located = detail.in_szczecin_area(lat, lon)
    return {
        **generic,
        "photo_urls": photo_urls(data) or generic["photo_urls"],
        "lat": lat if located else generic["lat"],
        "lon": lon if located else generic["lon"],
    }


def fetch_detail(url: str, fetch: FetchHtml) -> dict:
    return parse_detail(fetch(url))
