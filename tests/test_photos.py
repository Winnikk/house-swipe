from house_swipe import photos

WEBP = b"RIFF\x00\x00\x00\x00WEBPVP8 "


def test_propertygroup_gets_size():
    url = "https://thumbs.propertygroup.pl/rp/offers/offer/1/main_image/a.jpg"
    assert photos.thumbnail_url(url) == url + "?format=auto&height=428&width=760"
    sized = url + "?format=auto&height=428&width=760"
    assert photos.thumbnail_url(sized) == sized


def test_extension_sniffing():
    assert photos.extension(WEBP) == "webp"
    assert photos.extension(b"\x89PNG\r\n\x1a\nxxxx") == "png"
    assert photos.extension(b"\xff\xd8\xff") == "jpg"


def test_same_url_downloaded_once(tmp_path):
    calls = []

    def fetch(url):
        calls.append(url)
        return WEBP

    first = photos.download_photos("a", ["https://x/1", "https://x/2"], fetch, tmp_path, 6)
    second = photos.download_photos("b", ["https://x/1"], fetch, tmp_path, 6)
    assert len(calls) == 2
    assert second == first[:1]
    assert first[0].endswith(".webp")


def test_failed_download_skipped(tmp_path):
    def fetch(url):
        raise RuntimeError("404")

    assert photos.download_photos("a", ["https://x/1"], fetch, tmp_path, 6) == []


def test_large_url():
    apollo = "https://ireland.apollo.olxcdn.com/v1/files/abc/image"
    assert photos.large_url(apollo) == apollo + ";s=1280x960"
    pg = "https://thumbs.propertygroup.pl/rp/x.jpg?format=auto&height=428&width=760"
    assert photos.large_url(pg).endswith("?format=auto&height=552&width=983")
