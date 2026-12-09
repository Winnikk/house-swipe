import json

from house_swipe import extract, pipeline
from house_swipe.l1 import evaluate
from house_swipe.models import Listing

TEMPLATE = "extract please"


def seed(conn, profile, fake_fetchers, tmp_path):
    pipeline.run(conn, profile, fake_fetchers(), tmp_path, log=lambda _: None)


def answer(items):
    return lambda prompt: "Here you go:\n```json\n" + json.dumps(items) + "\n```"


def test_parse_output_tolerates_noise():
    text = 'thinking...\n[{"id": "a", "bank": "right"}, {"id": "b", "bank": "nonsense"}, 5]\nbye'
    parsed = extract.parse_output(text)
    assert [item.id for item in parsed] == ["a"]
    assert extract.parse_output("no json here") == []


def test_prompt_contains_listings(conn, profile, fake_fetchers, tmp_path):
    seed(conn, profile, fake_fetchers, tmp_path)
    rows = conn.execute(extract.PENDING, (extract.EXTRACTION_VERSION, 10)).fetchall()
    prompt = extract.build_prompt(TEMPLATE, rows)
    assert prompt.startswith(TEMPLATE)
    assert "otodom:1" in prompt


def test_right_bank_from_llm_rejected(conn, profile, fake_fetchers, tmp_path):
    seed(conn, profile, fake_fetchers, tmp_path)
    runner = answer(
        [
            {"id": "otodom:3", "district": "Słoneczne", "bank": "right", "town": "Szczecin"},
            {
                "id": "otodom:1",
                "district": "Pogodno",
                "bank": "left",
                "town": "Szczecin",
                "has_garage": True,
                "bedrooms": 4,
                "building_type": "detached",
            },
        ]
    )
    stats = extract.run(conn, profile, runner, TEMPLATE, log=lambda _: None)
    assert stats["extracted"] == 2
    verdicts = dict(conn.execute("SELECT listing_id, verdict FROM verdicts WHERE layer = 'L1'"))
    assert verdicts["otodom:3"] == "reject"
    assert verdicts["otodom:1"] != "reject"
    row = conn.execute(
        "SELECT bank, bedrooms, building_type FROM listings WHERE id = 'otodom:1'"
    ).fetchone()
    assert (row["bank"], row["bedrooms"], row["building_type"]) == ("left", 4, "detached")
    assert extract.run(conn, profile, runner, TEMPLATE, log=lambda _: None)["pending"] == 0


def test_failed_batch_does_not_crash(conn, profile, fake_fetchers, tmp_path):
    seed(conn, profile, fake_fetchers, tmp_path)

    def broken(prompt):
        raise RuntimeError("codex not logged in")

    stats = extract.run(conn, profile, broken, TEMPLATE, log=lambda _: None)
    assert stats["batch_failed"] == 1
    assert stats["extracted"] == 0


def house(**overrides) -> Listing:
    base = {
        "source": "t",
        "source_id": "1",
        "url": "u",
        "property_type": "house",
        "price_pln": 1_000_000,
        "area_m2": 130,
        "rooms": 5,
        "plot_m2": 600,
        "location_text": "Szczecin",
    }
    return Listing(**base | overrides)


def test_l1_uses_extracted_location(profile):
    city = profile.model_copy(update={"city_only": True, "allowed_outside_city": ["Dobra"]})
    assert evaluate(house(bank="right", district="Dąbie"), city).verdict == "reject"
    assert evaluate(house(bank="outside", town="Stargard"), city).verdict == "reject"
    assert evaluate(house(bank="outside", town="Dobra"), city).verdict != "reject"
    assert evaluate(house(bank="left", district="Pogodno"), city).verdict == "accept"
    assert evaluate(house(bank="unknown"), city).verdict == "unsure"


def test_bedrooms_range(profile):
    from house_swipe.models import Range

    strict = profile.model_copy(update={"bedrooms": Range(min=3)})
    assert evaluate(house(bedrooms=2, bank="left"), strict).verdict == "reject"
    assert evaluate(house(bedrooms=3, bank="left"), strict).verdict == "accept"


def test_command_runner_passes_prompt_as_last_arg():
    runner = extract.command_runner(
        ["python3", "-c", "import sys; print(sys.argv[-1].upper())"], 30
    )
    assert runner("hello").strip() == "HELLO"


def test_command_runner_raises_on_error():
    runner = extract.command_runner(["python3", "-c", "import sys; sys.exit(3)"], 30)
    try:
        runner("x")
    except RuntimeError as error:
        assert "exit 3" in str(error)
    else:
        raise AssertionError("expected failure")


def test_flat_in_house_rejected_and_reextraction_on_new_version(
    conn, profile, fake_fetchers, tmp_path
):
    seed(conn, profile, fake_fetchers, tmp_path)
    strict = profile.model_copy(update={"building_types": ["detached", "semi_detached"]})
    runner = answer(
        [
            {
                "id": "otodom:1",
                "bank": "left",
                "district": "Pogodno",
                "building_type": "apartment_in_house",
            },
            {"id": "otodom:3", "bank": "left", "district": "Pogodno", "building_type": "ribbon"},
        ]
    )
    extract.run(conn, strict, runner, TEMPLATE, log=lambda _: None)
    verdicts = dict(conn.execute("SELECT listing_id, reason FROM verdicts WHERE layer = 'L1'"))
    assert "apartment_in_house" in verdicts["otodom:1"]
    assert "ribbon" in verdicts["otodom:3"]
    row = conn.execute(
        "SELECT building_type, extracted_hash FROM listings WHERE id = 'otodom:1'"
    ).fetchone()
    assert row["building_type"] == "apartment_in_house"
    assert row["extracted_hash"].endswith(":" + extract.EXTRACTION_VERSION)
