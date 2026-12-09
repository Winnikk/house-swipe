import json

import pytest

from house_swipe import store
from house_swipe.http import Fetchers
from house_swipe.models import Profile, Range


def otodom_item(ad_id, slug, locations, price=1_200_000, area=130, rooms="FIVE", plot=600):
    return {
        "id": ad_id,
        "slug": slug,
        "title": f"Dom {slug}",
        "shortDescription": "Dom z ogrodem",
        "totalPrice": {"value": price, "currency": "PLN"},
        "areaInSquareMeters": area,
        "roomsNumber": rooms,
        "terrainAreaInSquareMeters": plot,
        "location": {
            "address": {"street": {"name": "ul. Testowa", "number": "5"}},
            "reverseGeocoding": {"locations": [{"fullName": text} for text in locations]},
            "mapDetails": {"latitude": 53.44, "longitude": 14.5},
        },
        "images": [{"url": f"https://img.test/{ad_id}/l.jpg"}],
    }


def page(data: dict) -> str:
    return (
        '<html><body><script id="__NEXT_DATA__" type="application/json">'
        f"{json.dumps(data)}</script></body></html>"
    )


def search_page(items: list[dict], total_pages: int = 1) -> str:
    return page(
        {
            "props": {
                "pageProps": {
                    "data": {
                        "searchAds": {
                            "items": items,
                            "pagination": {"totalPages": total_pages},
                        }
                    }
                }
            }
        }
    )


def detail_page(
    description: str = "<p>Piękny dom, cicha okolica</p>", year="2010", extras=("garage",)
) -> str:
    ad = {
        "description": description,
        "images": [{"url": "https://img.test/d/1/image"}, {"url": "https://img.test/d/2/image"}],
        "location": {"coordinates": {"latitude": 53.45, "longitude": 14.49}},
        "target": {
            "Build_year": [year],
            "Terrain_area": "650",
            "Building_type": ["semi_detached"],
            "Extras_types": list(extras),
            "Construction_status": ["unfinished_open"],
        },
    }
    return page({"props": {"pageProps": {"ad": ad}}})


SEARCH_ITEMS = [
    otodom_item(1, "pogodno-dom-ID1", ["Pogodno, Zachód, Szczecin, zachodniopomorskie"]),
    otodom_item(2, "dabie-dom-ID2", ["Dąbie, Prawobrzeże, Szczecin, zachodniopomorskie"]),
    otodom_item(3, "nowhere-dom-ID3", ["Szczecin, zachodniopomorskie"], rooms=4),
]


@pytest.fixture
def profile() -> Profile:
    return Profile(
        property_types=["house"],
        price_pln=Range(max=1_500_000),
        area_m2=Range(min=100, max=150),
        rooms=Range(min=3, max=6),
        plot_m2=Range(min=300),
        swipers=["me", "wife"],
        max_pages=3,
        photos_per_listing=2,
    )


@pytest.fixture
def conn(tmp_path):
    connection = store.connect(tmp_path / "test.db")
    yield connection
    connection.close()


@pytest.fixture
def fake_fetchers():
    def build(items=None, detail=None):
        def html(url: str) -> str:
            if "/pl/oferta/" in url:
                return detail or detail_page()
            return search_page(SEARCH_ITEMS if items is None else items)

        return Fetchers(html=html, binary=lambda url: b"jpegbytes")

    return build
