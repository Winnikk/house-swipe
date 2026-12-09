import html
import json
import re
from collections.abc import Iterator
from typing import Any

from house_swipe.scrape.jsonld import blocks, walk
from house_swipe.scrape.otodom import to_float, to_int

JSON_SCRIPT = re.compile(
    r'<script[^>]*type=["\']application/json["\'][^>]*>(.*?)</script>', re.S | re.I
)
STATE_ASSIGN = re.compile(
    r"(?:window\.)?(?:__INITIAL_STATE__|__NUXT__|__PRELOADED_STATE__|__APP_STATE__|__DATA__)\s*=\s*",
)
META = re.compile(r"<meta\s+[^>]*>", re.I)
ATTR = re.compile(r'([\w:-]+)\s*=\s*["\']([^"\']*)["\']')
IMAGEISH_URL = re.compile(
    r"^https?://[^\s\"'<>]*(?:img|image|photo|foto|zdj|thumb|media|cdn|gallery)[^\s\"'<>]*$", re.I
)
OTHER_FILE = re.compile(r"\.(?:js|css|html?|json|svg|gif|ico|pdf|mp4|woff2?)(?:[?#;]|$)", re.I)
IMAGE_URL = re.compile(r"^https?://[^\s\"'<>]+?\.(?:jpe?g|webp|png)(?:[?;][^\s\"'<>]*)?$", re.I)
NOT_PHOTO = re.compile(
    r"logo|icon|avatar|sprite|placeholder|agent|broker|banner|favicon|\.svg", re.I
)
TAG = re.compile(r"<[^>]+>")
SCRIPTS = re.compile(r"<(script|style|noscript)[^>]*>.*?</\1>", re.S | re.I)
SPACE = re.compile(r"[ \t\r\f\v]+")
PLOT = re.compile(
    r"(?:powierzchnia\s+działki|działka(?:\s+o\s+pow(?:ierzchni)?\.?)?)\D{0,25}?(\d[\d\s]*(?:[.,]\d+)?)\s*(m2|m²|mkw|ar)",
    re.I,
)
YEAR = re.compile(r"rok\s+budowy\D{0,15}(19\d{2}|20\d{2})", re.I)
SZCZECIN_BOX = ((52.9, 54.0), (13.9, 15.6))


NUXT_DATA = re.compile(r'<script[^>]*id=["\']__NUXT_DATA__["\'][^>]*>(.*?)</script>', re.S | re.I)
NUXT_WRAPPERS = {"ShallowReactive", "Reactive", "Ref", "ShallowRef", "EmptyRef", "EmptyShallowRef"}


def unflatten(data: list) -> Any:
    memo: dict[int, Any] = {}

    def value(index: Any) -> Any:
        if not isinstance(index, int) or isinstance(index, bool) or not 0 <= index < len(data):
            return None
        if index in memo:
            return memo[index]
        raw = data[index]
        if isinstance(raw, list) and raw and isinstance(raw[0], str) and raw[0] in NUXT_WRAPPERS:
            memo[index] = value(raw[1]) if len(raw) > 1 else None
        elif isinstance(raw, list):
            memo[index] = items = []
            items.extend(value(item) for item in raw)
        elif isinstance(raw, dict):
            memo[index] = fields = {}
            fields.update({key: value(item) for key, item in raw.items()})
        else:
            memo[index] = raw
        return memo[index]

    return value(0)


def nuxt_payload(page_html: str) -> Any:
    match = NUXT_DATA.search(page_html)
    if not match:
        return None
    try:
        data = json.loads(match.group(1))
    except json.JSONDecodeError:
        return None
    return unflatten(data) if isinstance(data, list) else data


def embedded_json(page_html: str) -> list[Any]:
    found = []
    nuxt = nuxt_payload(page_html)
    if nuxt is not None:
        found.append(nuxt)
    for raw in JSON_SCRIPT.findall(NUXT_DATA.sub("", page_html)):
        try:
            found.append(json.loads(raw))
        except json.JSONDecodeError:
            continue
    decoder = json.JSONDecoder()
    for match in STATE_ASSIGN.finditer(page_html):
        start = page_html.find("{", match.end(), match.end() + 20)
        if start < 0:
            continue
        try:
            found.append(decoder.raw_decode(page_html, start)[0])
        except json.JSONDecodeError:
            continue
    return found


def metas(page_html: str) -> dict[str, list[str]]:
    collected: dict[str, list[str]] = {}
    for tag in META.findall(page_html):
        attrs = {key.lower(): value for key, value in ATTR.findall(tag)}
        key = attrs.get("property") or attrs.get("name") or attrs.get("itemprop")
        if key and "content" in attrs:
            collected.setdefault(key.lower(), []).append(html.unescape(attrs["content"]))
    return collected


def plain_text(fragment: str) -> str:
    text = re.sub(r"<br\s*/?>|</p>|</li>|</div>", "\n", fragment, flags=re.I)
    text = html.unescape(TAG.sub("", text))
    lines = (SPACE.sub(" ", line).strip() for line in text.splitlines())
    return "\n".join(line for line in lines if line)


def strings(node: Any) -> Iterator[tuple[str, str]]:
    for item in walk(node):
        for key, value in item.items():
            if isinstance(value, str):
                yield key, value


def is_photo(url: str) -> bool:
    looks_like_image = IMAGE_URL.match(url) or (
        IMAGEISH_URL.match(url) and not OTHER_FILE.search(url)
    )
    return bool(looks_like_image) and not NOT_PHOTO.search(url)


def photo_key(url: str) -> str:
    return re.sub(r"[?;].*$", "", url)


def image_of(value: Any) -> str | None:
    if isinstance(value, str):
        return value if is_photo(value) else None
    if isinstance(value, dict):
        for key in ("contentUrl", "url", "large", "big", "original", "src", "full", "medium"):
            found = image_of(value.get(key))
            if found:
                return found
    return None


def photo_lists(node: Any) -> Iterator[list[str]]:
    for item in walk(node):
        for value in item.values():
            if isinstance(value, list) and value:
                urls = [image_of(entry) for entry in value]
                if all(urls):
                    yield urls
    if isinstance(node, list):
        urls = [image_of(entry) for entry in node]
        if node and all(urls):
            yield urls


def unique_photos(urls: list[str]) -> list[str]:
    seen: dict[str, str] = {}
    for url in urls:
        seen.setdefault(photo_key(url), url)
    return list(seen.values())


def best_photos(ld: list[Any], state: list[Any], meta: dict[str, list[str]]) -> list[str]:
    ld_images = [
        url
        for node in ld
        for item in walk(node)
        for url in [image_of(entry) for entry in as_list(item.get("image"))]
        if url
    ]
    gallery = max(
        (unique_photos(urls) for node in state for urls in photo_lists(node)),
        key=len,
        default=[],
    )
    candidates = [unique_photos(ld_images), gallery, unique_photos(meta.get("og:image", []))]
    return max(candidates, key=len)


def as_list(value: Any) -> list:
    return value if isinstance(value, list) else [value] if value else []


def in_szczecin_area(lat: float | None, lon: float | None) -> bool:
    (lat_lo, lat_hi), (lon_lo, lon_hi) = SZCZECIN_BOX
    return lat is not None and lon is not None and lat_lo < lat < lat_hi and lon_lo < lon < lon_hi


def coordinates(nodes: list[Any], meta: dict[str, list[str]]) -> tuple[float | None, float | None]:
    pairs = (
        (to_float(item.get(lat_key)), to_float(item.get(lon_key)))
        for node in nodes
        for item in walk(node)
        for lat_key, lon_key in (
            ("latitude", "longitude"),
            ("lat", "lng"),
            ("lat", "lon"),
            ("geoLat", "geoLng"),
        )
        if lat_key in item and lon_key in item
    )
    meta_lat = meta.get("place:location:latitude") or [None]
    meta_lon = meta.get("place:location:longitude") or [None]
    meta_pair = (to_float(meta_lat[0]), to_float(meta_lon[0]))
    return next((pair for pair in [*pairs, meta_pair] if in_szczecin_area(*pair)), (None, None))


def description(nodes: list[Any], meta: dict[str, list[str]], page_html: str) -> str:
    from_json = [
        plain_text(value)
        for node in nodes
        for key, value in strings(node)
        if "descr" in key.lower() or key.lower() == "opis"
    ]
    from_meta = meta.get("og:description", []) + meta.get("description", [])
    from_html = [
        plain_text(block)
        for block in re.findall(
            r'<(?:div|section|p)[^>]*(?:class|id|data-cy|data-testid)=["\'][^"\']*(?:description|opis)[^"\']*["\'][^>]*>(.*?)</(?:div|section|p)>',
            page_html,
            re.S | re.I,
        )
    ]
    return max([*from_json, *from_meta, *from_html, ""], key=len)


def number(text: str) -> float | None:
    return to_float(re.sub(r"\s", "", text).replace(",", "."))


def plot_area(text: str) -> float | None:
    match = PLOT.search(text)
    if not match:
        return None
    value = number(match.group(1))
    return value * 100 if value is not None and match.group(2).lower() == "ar" else value


def parse(page_html: str) -> dict:
    ld = blocks(page_html)
    state = embedded_json(page_html)
    meta = metas(page_html)
    nodes = [*ld, *state]
    text = description(nodes, meta, page_html)
    lat, lon = coordinates(nodes, meta)
    page_text = plain_text(SCRIPTS.sub(" ", page_html))
    year = YEAR.search(page_text)
    return {
        "description": text,
        "photo_urls": best_photos(ld, state, meta),
        "lat": lat,
        "lon": lon,
        "plot_m2": plot_area(text) or plot_area(page_text),
        "year_built": to_int(year.group(1)) if year else None,
    }


def coverage(detail: dict) -> dict:
    return {
        "photos": len(detail.get("photo_urls") or []),
        "description_chars": len(detail.get("description") or ""),
        "coords": detail.get("lat") is not None,
        "plot": detail.get("plot_m2"),
        "year": detail.get("year_built"),
    }
