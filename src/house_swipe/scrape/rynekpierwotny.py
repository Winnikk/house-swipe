import json
import math
import re
from collections.abc import Callable, Iterator
from urllib.parse import urlencode

from house_swipe.districts import fold
from house_swipe.models import Listing, Profile, PropertyType
from house_swipe.photos import thumbnail_url
from house_swipe.scrape.otodom import dig, to_float, to_int

SOURCE = "rynekpierwotny"
BASE = "https://rynekpierwotny.pl"
SEARCH_PATH = "/s/nowe-domy-szczecin/"
UNIT_PAGE_SIZE = 20
MAX_UNIT_PAGES = 10
STATE_MARKER = "window.__INITIAL_STATE__"

FetchHtml = Callable[[str], str]


def search_url(profile: Profile, page: int) -> str:
    params = {"distance": profile.radius_km or 5, **({"page": page} if page > 1 else {})}
    return f"{BASE}{SEARCH_PATH}?{urlencode(params)}"


def units_url(offer_id: int, page: int) -> str:
    params = {
        "s": "property-list",
        "display_type": 1,
        "for_sale": "true",
        "limited_presentation": "false",
        "offer": offer_id,
        "page": page,
        "page_size": UNIT_PAGE_SIZE,
        "type": 2,
    }
    return f"{BASE}/api/v2/properties/property/?{urlencode(params)}"


def offer_url(offer_id: int) -> str:
    return f"{BASE}/api/v2/offers/offer/{offer_id}/?s=offer-detail"


def investment_url(offer: dict) -> str:
    vendor = dig(offer, "vendor", "slug", default="")
    return f"{BASE}/oferty/{vendor}/{offer['slug']}-{offer['id']}/"


def initial_state(page_html: str) -> dict:
    marker = page_html.find(STATE_MARKER)
    if marker < 0:
        return {}
    start = page_html.find("{", marker)
    end = page_html.find("\n", start)
    raw = page_html[start : end if end > 0 else None].strip().rstrip(";")
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return {}


def parse_search(state: dict) -> tuple[list[dict], int]:
    found = dig(state, "offerList", "list", default={}) or {}
    offers = [offer for offer in found.get("offers") or [] if offer.get("id") and offer.get("slug")]
    count = to_int(found.get("count")) or 0
    size = to_int(found.get("page_size")) or 24
    return offers, max(1, math.ceil(count / size))


def infer_building_type(text: str) -> str | None:
    folded = fold(text)
    if "szeregow" in folded:
        return "ribbon"
    if "blizniak" in folded or "blizniacz" in folded:
        return "semi_detached"
    if "wolnostojac" in folded:
        return "detached"
    return None


def year_of(date_text: str | None) -> int | None:
    match = re.match(r"(\d{4})", date_text or "")
    return int(match.group(1)) if match else None


def offer_text(offer: dict, detail: dict) -> str:
    parking = " ".join(
        place.get("description") or "" for place in detail.get("parking_places") or []
    )
    parts = [detail.get("description") or offer.get("description") or "", parking]
    return "\n".join(part.strip() for part in parts if part and part.strip())


def offer_photos(offer: dict) -> list[str]:
    gallery = [item.get("image_url") for item in offer.get("gallery") or []]
    return [thumbnail_url(url) for url in [offer.get("main_image_url"), *gallery] if url]


def unit_listing(offer: dict, detail: dict, unit: dict) -> Listing:
    lon, lat = (dig(offer, "geo_point", "coordinates", default=None) or [None, None])[:2]
    region = offer.get("region") or {}
    description = offer_text(offer, detail)
    street = " ".join(p for p in [offer.get("street_name"), offer.get("street_number")] if p)
    construction = detail.get("construction_date_range") or offer.get("construction_date_range")
    return Listing(
        source=SOURCE,
        source_id=f"{offer['id']}-{unit['id']}",
        url=investment_url(offer),
        property_type="house",
        title=f"{offer.get('name', '')} – dom {unit.get('number') or unit['id']}",
        description=description,
        price_pln=to_float(unit.get("price")),
        area_m2=to_float(unit.get("area")),
        rooms=to_int(unit.get("rooms")),
        plot_m2=to_float(unit.get("plot_area")),
        year_built=year_of(unit.get("construction_end_date"))
        or year_of((construction or {}).get("upper")),
        district=region.get("name"),
        street=street or None,
        location_text=region.get("full_name") or offer.get("address") or "",
        lat=to_float(lat),
        lon=to_float(lon),
        photo_urls=offer_photos(offer),
        building_type=infer_building_type(f"{offer.get('name', '')} {description}"),
        construction_status="primary",
    )


def available(unit: dict) -> bool:
    return bool(unit.get("for_sale")) and not unit.get("is_reserved")


def unit_pages(offer_id: int, fetch: FetchHtml) -> Iterator[dict]:
    for page in range(1, MAX_UNIT_PAGES + 1):
        data = json.loads(fetch(units_url(offer_id, page)))
        yield from data.get("results") or []
        if not data.get("next"):
            return


def investment_listings(offer: dict, fetch: FetchHtml) -> list[Listing]:
    if not dig(offer, "stats", "properties_count_for_sale", default=1):
        return []
    detail = json.loads(fetch(offer_url(offer["id"])))
    return [
        unit_listing(offer, detail, unit)
        for unit in unit_pages(offer["id"], fetch)
        if available(unit)
    ]


def scrape(property_type: PropertyType, profile: Profile, fetch: FetchHtml) -> list[Listing]:
    if property_type != "house":
        return []
    first, pages = parse_search(initial_state(fetch(search_url(profile, 1))))
    rest = [
        offer
        for page in range(2, min(pages, profile.max_pages) + 1)
        for offer in parse_search(initial_state(fetch(search_url(profile, page))))[0]
    ]
    offers = list({offer["id"]: offer for offer in [*first, *rest]}.values())
    return [listing for offer in offers for listing in investment_listings(offer, fetch)]
