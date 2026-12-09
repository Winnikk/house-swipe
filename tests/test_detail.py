import json

from house_swipe.scrape import detail, gratka, morizon, nieruchomosci_online

GALLERY = [f"https://img.example-cdn.pl/photos/abc{i}/1280x960.jpg" for i in range(8)]
SIMILAR = [
    {"title": f"inna oferta {i}", "photo": f"https://img.example-cdn.pl/photos/x{i}.jpg"}
    for i in range(3)
]
DESCRIPTION = "Nowoczesny dom wolnostojący na Warszewie. " * 20 + "Działka o powierzchni 812 m2."


def page(ld: dict | None = None, state: dict | None = None, extra: str = "") -> str:
    parts = [
        "<html><head>",
        '<meta property="og:image" content="https://img.example-cdn.pl/og.jpg">',
    ]
    parts.append('<meta property="og:description" content="krótki opis">')
    if ld:
        parts.append(f'<script type="application/ld+json">{json.dumps(ld)}</script>')
    if state:
        parts.append(
            f'<script id="__NEXT_DATA__" type="application/json">{json.dumps(state)}</script>'
        )
    parts.append(f"</head><body>{extra}<p>Rok budowy: 2024</p></body></html>")
    return "".join(parts)


def test_gallery_from_state_wins_over_similar_offers_and_og():
    state = {
        "props": {
            "ad": {
                "description": f"<p>{DESCRIPTION}</p>",
                "photos": GALLERY,
                "map": {"lat": 53.47, "lng": 14.51},
            },
            "similar": SIMILAR,
        }
    }
    found = detail.parse(page(state=state))
    assert found["photo_urls"] == GALLERY
    assert found["description"].startswith("Nowoczesny dom")
    assert (found["lat"], found["lon"]) == (53.47, 14.51)
    assert found["plot_m2"] == 812
    assert found["year_built"] == 2024


def test_json_ld_images_and_geo():
    ld = {
        "@type": "Offer",
        "itemOffered": {
            "@type": "House",
            "description": DESCRIPTION,
            "geo": {"latitude": "53.43", "longitude": "14.49"},
        },
        "image": [{"@type": "ImageObject", "contentUrl": url} for url in GALLERY[:5]],
    }
    found = detail.parse(page(ld=ld))
    assert found["photo_urls"] == GALLERY[:5]
    assert found["lat"] == 53.43


def test_falls_back_to_meta_and_html_description():
    html = page(extra=f'<div class="offer-description">{DESCRIPTION}</div>')
    found = detail.parse(html)
    assert found["photo_urls"] == ["https://img.example-cdn.pl/og.jpg"]
    assert "Warszewie" in found["description"]
    assert found["lat"] is None


def test_ignores_coordinates_outside_szczecin_and_logos():
    state = {
        "office": {"lat": 52.23, "lng": 21.01, "logo": "https://img.example-cdn.pl/logo.png"},
        "photos": ["https://img.example-cdn.pl/logo-agency.jpg", GALLERY[0]],
    }
    found = detail.parse(page(state=state))
    assert found["lat"] is None
    assert "logo" not in " ".join(found["photo_urls"])


def test_plot_in_ares():
    assert detail.plot_area("Powierzchnia działki: 8,5 ar") == 850


def test_portals_use_detail_parser():
    html = page(state={"photos": GALLERY})
    for module in (gratka, morizon, nieruchomosci_online):
        assert module.fetch_detail("https://x", lambda _: html)["photo_urls"] == GALLERY


def test_extensionless_cdn_urls_count_as_photos():
    urls = [f"https://ireland.apollo.olxcdn.com/v1/files/eyJ{i}/image;s=1280x960" for i in range(4)]
    assert detail.parse(page(state={"gallery": urls}))["photo_urls"] == urls
    assert not detail.is_photo("https://static.example.pl/app.js")


def nuxt_page(flat: list) -> str:
    return f'<script type="application/json" id="__NUXT_DATA__">{json.dumps(flat)}</script>'


def test_nuxt_payload_is_unflattened():
    flat = [["ShallowReactive", 1], {"data": 2}, {"name": 3, "list": 4}, "dom", [3, 3]]
    assert detail.nuxt_payload(nuxt_page(flat)) == {"data": {"name": "dom", "list": ["dom", "dom"]}}


def test_gratka_photos_and_coordinates_from_property_data():
    flat = [
        {"pinia": 1},
        {"propertyData": 2, "advertiserProperties": 12},
        {"photos": 3, "location": 8},
        [4, 6],
        {"id": 5, "name": 15},
        "aWQx",
        {"id": 7, "name": 15},
        "aWQy",
        {"map": 9},
        {"center": 10},
        {"latitude": 16, "longitude": 11},
        14.77,
        [13],
        {"photos": 14},
        [],
        "dom-na-sprzedaz",
        53.39,
    ]
    found = gratka.parse_detail(nuxt_page(flat))
    assert found["photo_urls"] == [
        "https://thumbs.cdngr.pl/thumb/aWQx/3x2_l:fill_and_crop/dom-na-sprzedaz.jpg",
        "https://thumbs.cdngr.pl/thumb/aWQy/3x2_l:fill_and_crop/dom-na-sprzedaz.jpg",
    ]
    assert (found["lat"], found["lon"]) == (53.39, 14.77)
