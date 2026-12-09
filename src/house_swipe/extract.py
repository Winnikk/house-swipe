import json
import re
import sqlite3
import subprocess
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ValidationError

from house_swipe import store
from house_swipe.models import Profile

Runner = Callable[[str], str]
Log = Callable[[str], None]

PROMPT_FILE = Path("prompts/extract.md")
DESCRIPTION_LIMIT = 2500
EXTRACTION_VERSION = "v2"

PENDING = """
SELECT l.* FROM listings l
JOIN verdicts v ON v.listing_id = l.id AND v.layer = 'L1' AND v.verdict != 'reject'
LEFT JOIN stage_state s ON s.listing_id = l.id
WHERE l.removed_at IS NULL
  AND l.duplicate_of IS NULL
  AND COALESCE(s.status, 'pending') NOT IN ('rejected', 'dropped')
  AND (l.extracted_hash IS NULL OR l.extracted_hash != l.content_hash || ':' || ?)
ORDER BY l.first_seen DESC
LIMIT ?
"""


class Extraction(BaseModel):
    id: str
    district: str | None = None
    bank: Literal["left", "right", "outside", "unknown"] = "unknown"
    town: str | None = None
    building_type: (
        Literal["detached", "semi_detached", "ribbon", "apartment_in_house", "apartment", "other"]
        | None
    ) = None
    has_garage: bool | None = None
    bedrooms: int | None = None
    condition: Literal["new", "ready", "renovation", "shell"] | None = None
    notes: str = ""


def payload(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "title": row["title"],
        "description": (row["description"] or "")[:DESCRIPTION_LIMIT],
        "portal_location": row["location_text"],
        "portal_district": row["district"],
        "street": row["street"],
        "price_pln": row["price_pln"],
        "area_m2": row["area_m2"],
        "rooms": row["rooms"],
        "url": row["url"],
    }


def build_prompt(template: str, rows: list[sqlite3.Row]) -> str:
    listings = json.dumps([payload(row) for row in rows], ensure_ascii=False, indent=1)
    return f"{template}\n\nLISTINGS:\n{listings}\n"


def json_array(text: str) -> list:
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("["), text.rfind("]")
        if start < 0 or end <= start:
            return []
        try:
            data = json.loads(text[start : end + 1])
        except json.JSONDecodeError:
            return []
    if isinstance(data, dict):
        data = data.get("listings") or data.get("results") or []
    return data if isinstance(data, list) else []


def parse_output(text: str) -> list[Extraction]:
    parsed = []
    for item in json_array(re.sub(r"```(?:json)?", "", text)):
        try:
            parsed.append(Extraction.model_validate(item))
        except ValidationError:
            continue
    return parsed


def command_runner(command: list[str], timeout_s: int) -> Runner:
    def run(prompt: str) -> str:
        result = subprocess.run(
            [*command, prompt], capture_output=True, text=True, timeout=timeout_s, check=False
        )
        if result.returncode != 0:
            raise RuntimeError(f"{command[0]} exit {result.returncode}: {result.stderr[-400:]}")
        return result.stdout

    return run


def apply(conn: sqlite3.Connection, found: Extraction, content_hash: str) -> None:
    conn.execute(
        "UPDATE listings SET district = COALESCE(?, district), bank = ?, town = ?,"
        " building_type = COALESCE(?, building_type), has_garage = COALESCE(has_garage, ?),"
        " bedrooms = ?, condition = ?, extracted_hash = ? WHERE id = ?",
        (
            found.district,
            found.bank,
            found.town,
            found.building_type,
            None if found.has_garage is None else int(found.has_garage),
            found.bedrooms,
            found.condition,
            f"{content_hash}:{EXTRACTION_VERSION}",
            found.id,
        ),
    )
    store.add_event(conn, found.id, "llm", "extract", **found.model_dump(exclude={"id"}))


def batches(rows: list, size: int) -> list[list]:
    return [rows[i : i + size] for i in range(0, len(rows), size)]


def run(
    conn: sqlite3.Connection,
    profile: Profile,
    runner: Runner,
    template: str,
    limit: int | None = None,
    log: Log = print,
) -> Counter:
    from house_swipe.pipeline import judge_l1

    rows = conn.execute(
        PENDING, (EXTRACTION_VERSION, limit or profile.extractor.daily_limit)
    ).fetchall()
    stats: Counter = Counter(pending=len(rows))
    for batch in batches(rows, profile.extractor.batch_size):
        by_id = {row["id"]: row for row in batch}
        try:
            output = runner(build_prompt(template, batch))
        except Exception as error:
            log(f"extract batch failed: {error}")
            stats["batch_failed"] += 1
            continue
        found = [item for item in parse_output(output) if item.id in by_id]
        stats["missing"] += len(by_id) - len(found)
        for item in found:
            apply(conn, item, by_id[item.id]["content_hash"])
            refreshed = store.listing_from_row(
                conn.execute("SELECT * FROM listings WHERE id = ?", (item.id,)).fetchone()
            )
            stats[f"l1_{judge_l1(conn, refreshed, profile)}"] += 1
        stats["extracted"] += len(found)
        conn.commit()
    return stats
