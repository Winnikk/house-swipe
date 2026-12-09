import hashlib
import re
from collections.abc import Callable
from pathlib import Path

SIZE_PATTERN = re.compile(r";s=\d+x\d+")
PROPERTYGROUP_SIZE = "format=auto&height=428&width=760"


def thumbnail_url(url: str) -> str:
    if SIZE_PATTERN.search(url):
        return SIZE_PATTERN.sub(";s=640x480", url)
    if "apollo.olxcdn.com" in url and url.endswith("/image"):
        return f"{url};s=640x480"
    if "thumbs.propertygroup.pl" in url and "?" not in url:
        return f"{url}?{PROPERTYGROUP_SIZE}"
    return url


PROPERTYGROUP_LARGE = "format=auto&height=552&width=983"


def large_url(url: str) -> str:
    if SIZE_PATTERN.search(url):
        return SIZE_PATTERN.sub(";s=1280x960", url)
    if "apollo.olxcdn.com" in url and url.endswith("/image"):
        return f"{url};s=1280x960"
    if "thumbs.propertygroup.pl" in url:
        return f"{url.split('?')[0]}?{PROPERTYGROUP_LARGE}"
    return url


def extension(data: bytes) -> str:
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    return "jpg"


def photo_stem(base: Path, url: str) -> Path:
    digest = hashlib.sha1(url.encode()).hexdigest()
    return base / digest[:2] / digest


def cached(stem: Path) -> Path | None:
    return next(iter(sorted(stem.parent.glob(f"{stem.name}.*"))), None)


def download_photo(url: str, fetch: Callable[[str], bytes], base: Path) -> Path | None:
    stem = photo_stem(base, url)
    if existing := cached(stem):
        return existing
    try:
        data = fetch(thumbnail_url(url))
    except Exception:
        return None
    if not data:
        return None
    stem.parent.mkdir(parents=True, exist_ok=True)
    path = stem.with_suffix(f".{extension(data)}")
    path.write_bytes(data)
    return path


def download_photos(
    listing_id: str,
    urls: list[str],
    fetch: Callable[[str], bytes],
    base: Path,
    limit: int,
) -> list[str]:
    paths = (download_photo(url, fetch, base) for url in urls[:limit])
    return [str(path) for path in paths if path]
