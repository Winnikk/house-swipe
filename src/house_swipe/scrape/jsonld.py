import json
import re
from collections.abc import Iterator
from typing import Any
from urllib.parse import urlparse

from house_swipe.models import Listing, PropertyType
from house_swipe.scrape.otodom import dig, to_float, to_int
from house_swipe.scrape.rynekpierwotny import infer_building_type

LD_BLOCK = re.compile(
    r'<script[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', re.S | re.I
)


def blocks(page_html: str) -> list[Any]:
    parsed = []
    for raw in LD_BLOCK.findall(page_html):
        try:
            parsed.append(json.loads(raw))
        except json.JSONDecodeError:
            continue
    return parsed


def walk(node: Any) -> Iterator[dict]:
    if isinstance(node, dict):
        yield node
        for value in node.values():
            yield from walk(value)
    elif isinstance(node, list):
        for value in node:
            yield from walk(value)


def offers(page_html: str) -> list[dict]:
    found = (
        node
        for block in blocks(page_html)
        for node in walk(block)
        if node.get("@type") == "Offer"
        and node.get("url")
        and isinstance(node.get("itemOffered"), dict)
    )
    return list({offer["url"]: offer for offer in found}.values())


def page_count(page_html: str, param: str) -> int:
    numbers = [int(n) for n in re.findall(rf"[?&;]{param}=(\d+)", page_html.replace("&amp;", "&"))]
    return max([1, *numbers])


def slug_tokens(url: str) -> list[str]:
    path = urlparse(url).path
    words = re.split(r"[/,\-]+", path)
    return [word for word in words if word and not word.isdigit() and not word.endswith(".html")]


def images(offer: dict) -> list[str]:
    image = offer.get("image")
    candidates = image if isinstance(image, list) else [image]
    return [(item.get("url") if isinstance(item, dict) else item) for item in candidates if item]


def offer_listing(
    offer: dict,
    source: str,
    source_id: str,
    property_type: PropertyType,
    location_parts: list[str],
) -> Listing:
    item = offer["itemOffered"]
    description = item.get("description") or ""
    locality = dig(item, "address", "addressLocality")
    street = dig(item, "address", "streetAddress") or None
    title = offer.get("name") or ""
    return Listing(
        source=source,
        source_id=source_id,
        url=offer["url"],
        property_type=property_type,
        title=title,
        description=description,
        price_pln=to_float(offer.get("price")),
        area_m2=to_float(dig(item, "floorSize", "value")),
        rooms=to_int(item.get("numberOfRooms")),
        district=None,
        street=street,
        location_text=", ".join(part for part in [locality, *location_parts] if part),
        photo_urls=[url for url in images(offer) if isinstance(url, str)],
        building_type=infer_building_type(f"{title} {description}"),
    )
