from house_swipe.districts import resolve
from house_swipe.l1 import evaluate
from house_swipe.models import DistrictFilter, Keywords, Listing, Range


def house(**overrides) -> Listing:
    base = {
        "source": "t",
        "source_id": "1",
        "url": "u",
        "property_type": "house",
        "price_pln": 1_200_000,
        "area_m2": 130,
        "rooms": 5,
        "plot_m2": 600,
        "district": "Pogodno",
        "location_text": "Pogodno, Zachód, Szczecin",
    }
    return Listing(**base | overrides)


def test_accepts_listing_inside_all_ranges(profile):
    assert evaluate(house(), profile).verdict == "accept"


def test_slack_keeps_slightly_out_of_range(profile):
    assert evaluate(house(area_m2=160), profile).verdict == "accept"


def test_rejects_far_out_of_range(profile):
    verdict = evaluate(house(area_m2=200), profile)
    assert verdict.verdict == "reject"
    assert "area" in verdict.reason


def test_missing_value_is_unsure(profile):
    assert evaluate(house(plot_m2=None), profile).verdict == "unsure"


def test_null_bounds_mean_unbounded(profile):
    assert (
        evaluate(house(price_pln=None), profile.model_copy(update={"price_pln": Range()})).verdict
        == "accept"
    )


def test_right_bank_rejected(profile):
    verdict = evaluate(house(district="Dąbie", location_text="Dąbie, Prawobrzeże"), profile)
    assert verdict.verdict == "reject"


def test_unknown_district_is_unsure(profile):
    assert evaluate(house(district=None, location_text="Szczecin"), profile).verdict == "unsure"


def test_include_list(profile):
    only_osow = profile.model_copy(update={"districts": DistrictFilter(include=["Osów"])})
    assert evaluate(house(), only_osow).verdict == "reject"
    assert evaluate(house(district="Osów", location_text="Osów"), only_osow).verdict == "accept"


def test_deal_breaker(profile):
    breakers = profile.model_copy(update={"keywords": Keywords(deal_breakers=["udział"])})
    assert evaluate(house(description="Sprzedam udział 1/2"), breakers).verdict == "reject"


def test_wrong_type_rejected(profile):
    assert evaluate(house(property_type="apartment"), profile).verdict == "reject"


def test_resolve_handles_diacritics():
    assert resolve(["glebokie, Zachod"]) == ("Głębokie", "left")
    assert resolve(["Słoneczne"])[1] == "right"


def test_no_slack_on_rooms_and_year(profile):
    strict = profile.model_copy(
        update={"rooms": Range(min=4), "year_built": Range(min=2025), "l1_slack": 0.5}
    )
    assert evaluate(house(rooms=3, year_built=2025), strict).verdict == "reject"
    assert evaluate(house(rooms=4, year_built=2020), strict).verdict == "reject"
    assert evaluate(house(rooms=4, year_built=2026), strict).verdict == "accept"


def test_suburbs_and_counties():
    assert resolve(["Mierzyn, Dobra (Szczecińska), policki"]) == ("Mierzyn", "left")
    assert resolve(["Pucice, Goleniów, goleniowski"])[1] == "right"
    assert resolve(["Wołczkowo, policki"])[1] == "left"


def test_city_only_rejects_suburbs(profile):
    city = profile.model_copy(update={"city_only": True})
    suburb = house(district="Mierzyn", location_text="Mierzyn, Dobra (Szczecińska), policki")
    assert evaluate(suburb, city).verdict == "reject"
    assert evaluate(suburb, profile).verdict == "accept"
    assert evaluate(house(), city).verdict == "accept"


def test_city_only_with_allowed_places(profile):
    city = profile.model_copy(update={"city_only": True, "allowed_outside_city": ["Dobra"]})
    dobra = house(district="Dobra", location_text="Dobra, Dobra (Szczecińska), policki")
    mierzyn = house(district="Mierzyn", location_text="Mierzyn, Dobra (Szczecińska), policki")
    assert evaluate(dobra, city).verdict == "accept"
    assert evaluate(mierzyn, city).verdict == "reject"


def test_building_type_and_garage(profile):
    strict = profile.model_copy(
        update={"building_types": ["detached", "semi_detached"], "require_garage": True}
    )
    assert evaluate(house(building_type="ribbon", has_garage=True), strict).verdict == "reject"
    assert evaluate(house(building_type="detached", has_garage=True), strict).verdict == "accept"
    assert evaluate(house(building_type="detached", has_garage=False), strict).verdict == "reject"
    garage_in_text = house(building_type="detached", has_garage=False, description="dom z garażem")
    assert evaluate(garage_in_text, strict).verdict == "accept"
    assert evaluate(house(building_type=None, has_garage=None), strict).verdict == "unsure"


def test_commune_only_location_is_unsure_not_rejected(profile):
    city = profile.model_copy(update={"city_only": True, "allowed_outside_city": ["Dobra"]})
    commune = house(district=None, location_text="Dobra (Szczecińska), policki, zachodniopomorskie")
    assert evaluate(commune, city).verdict == "unsure"
    extracted = house(district="Dobra (Szczecińska)", location_text="Szczecin").model_copy(
        update={"bank": "outside", "town": None}
    )
    assert evaluate(extracted, city).verdict == "unsure"
    wolczkowo = extracted.model_copy(update={"town": "Wołczkowo", "district": "Wołczkowo"})
    assert evaluate(wolczkowo, city).verdict == "reject"


def test_blocked_advertiser_matches_text_and_url_slug(profile):
    blocked = profile.model_copy(
        update={"blocked_advertisers": ["Leśny Trzeszczyn", "Inicjatywa X"]}
    )
    by_url = house(url="https://trzeszczyn.example.pl/nowy-dom,osiedle-lesny-trzeszczyn/1.html")
    by_text = house(description="Deweloper: inicjatywa x sp. z o.o.")
    assert evaluate(by_url, blocked).verdict == "reject"
    assert "blocked" in evaluate(by_text, blocked).reason
    assert evaluate(house(), blocked).verdict == "accept"
