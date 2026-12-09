import html as html_lib
import json
import re
from collections.abc import Callable
from typing import Any
from urllib.parse import urlencode

from house_swipe.districts import resolve
from house_swipe.l1 import widen
from house_swipe.models import Listing, Profile, PropertyType

SOURCE = "otodom"
BASE = "https://www.otodom.pl"
ESTATE_PATHS = {"house": "dom", "apartment": "mieszkanie"}
LOCATION_PATH = "zachodniopomorskie/szczecin/szczecin/szczecin"
ROOM_WORDS = {
    "ONE": 1,
    "TWO": 2,
    "THREE": 3,
    "FOUR": 4,
    "FIVE": 5,
    "SIX": 6,
    "SEVEN": 7,
    "EIGHT": 8,
    "NINE": 9,
    "TEN": 10,
    "MORE": 11,
}
NEXT_DATA = re.compile(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.S)

FetchHtml = Callable[[str], str]


def dig(data: Any, *keys: str | int, default: Any = None) -> Any:
    for key in keys:
        if isinstance(data, dict):
            data = data.get(key)
        elif isinstance(data, list) and isinstance(key, int) and -len(data) <= key < len(data):
            data = data[key]
        else:
            return default
        if data is None:
            return default
    return data


def to_float(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def to_int(value: Any) -> int | None:
    if isinstance(value, list):
        value = value[0] if value else None
    number = to_float(value)
    return None if number is None else int(number)


def to_rooms(value: Any) -> int | None:
    if isinstance(value, str) and value.upper() in ROOM_WORDS:
        return ROOM_WORDS[value.upper()]
    return to_int(value)


def search_url(property_type: PropertyType, profile: Profile, page: int) -> str:
    price = widen(profile.price_pln, profile.l1_slack)
    area = widen(profile.area_m2, profile.l1_slack)
    bounds = {
        "priceMin": price.min,
        "priceMax": price.max,
        "areaMin": area.min,
        "areaMax": area.max,
    }
    params = {key: int(value) for key, value in bounds.items() if value is not None}
    if profile.market != "all":
        params["market"] = profile.market.upper()
    if profile.radius_km:
        params["distanceRadius"] = profile.radius_km
    params |= {"limit": 72, "page": page, "by": "LATEST", "direction": "DESC"}
    estate = ESTATE_PATHS[property_type]
    return f"{BASE}/pl/wyniki/sprzedaz/{estate}/{LOCATION_PATH}?{urlencode(params)}"


def next_data(page_html: str) -> dict:
    match = NEXT_DATA.search(page_html)
    return json.loads(match.group(1)) if match else {}


def image_urls(images: Any) -> list[str]:
    candidates = (
        image.get("url") or image.get("large") or image.get("medium") or image.get("small")
        for image in images or []
        if isinstance(image, dict)
    )
    return [url for url in candidates if url]


def location_texts(item: dict) -> list[str]:
    locations = dig(item, "location", "reverseGeocoding", "locations", default=[]) or []
    return [
        location.get("fullName") or location.get("name") or ""
        for location in locations
        if isinstance(location, dict)
    ]


def parse_item(item: dict, property_type: PropertyType) -> Listing | None:
    slug, ad_id = item.get("slug"), item.get("id")
    if not slug or ad_id is None:
        return None
    texts = location_texts(item)
    district, _ = resolve(texts)
    street = " ".join(
        str(part)
        for part in (
            dig(item, "location", "address", "street", "name"),
            dig(item, "location", "address", "street", "number"),
        )
        if part
    )
    return Listing(
        source=SOURCE,
        source_id=str(ad_id),
        url=f"{BASE}/pl/oferta/{slug}",
        property_type=property_type,
        title=item.get("title") or "",
        description=item.get("shortDescription") or "",
        price_pln=to_float(dig(item, "totalPrice", "value")),
        area_m2=to_float(item.get("areaInSquareMeters")),
        rooms=to_rooms(item.get("roomsNumber")),
        plot_m2=to_float(item.get("terrainAreaInSquareMeters")),
        district=district,
        street=street or None,
        location_text=" | ".join(texts),
        lat=to_float(dig(item, "location", "mapDetails", "latitude")),
        lon=to_float(dig(item, "location", "mapDetails", "longitude")),
        photo_urls=image_urls(item.get("images")),
    )


def parse_search(data: dict, property_type: PropertyType) -> tuple[list[Listing], int]:
    ads = dig(data, "props", "pageProps", "data", "searchAds", default={}) or {}
    listings = [
        listing
        for listing in (parse_item(item, property_type) for item in ads.get("items") or [])
        if listing
    ]
    return listings, int(dig(ads, "pagination", "totalPages", default=1) or 1)


def strip_html(text: str) -> str:
    plain = html_lib.unescape(re.sub(r"<[^>]+>", " ", text))
    return re.sub(r"\s+", " ", plain).strip()


def first(value: Any) -> Any:
    return (
        value[0]
        if isinstance(value, list) and value
        else (None if isinstance(value, list) else value)
    )


def parse_detail(data: dict) -> dict:
    ad = dig(data, "props", "pageProps", "ad", default={}) or {}
    target = ad.get("target") or {}
    extras = target.get("Extras_types")
    return {
        "description": strip_html(ad.get("description") or ""),
        "photo_urls": image_urls(ad.get("images")),
        "year_built": to_int(target.get("Build_year")),
        "plot_m2": to_float(target.get("Terrain_area")),
        "lat": to_float(dig(ad, "location", "coordinates", "latitude")),
        "lon": to_float(dig(ad, "location", "coordinates", "longitude")),
        "building_type": first(target.get("Building_type")),
        "has_garage": None if extras is None else "garage" in extras,
        "construction_status": first(target.get("Construction_status")),
    }


def scrape(property_type: PropertyType, profile: Profile, fetch: FetchHtml) -> list[Listing]:
    first, total_pages = parse_search(
        next_data(fetch(search_url(property_type, profile, 1))), property_type
    )
    rest = [
        listing
        for page in range(2, min(total_pages, profile.max_pages) + 1)
        for listing in parse_search(
            next_data(fetch(search_url(property_type, profile, page))), property_type
        )[0]
    ]
    return list({listing.id: listing for listing in [*first, *rest]}.values())


def fetch_detail(url: str, fetch: FetchHtml) -> dict:
    return parse_detail(next_data(fetch(url)))
