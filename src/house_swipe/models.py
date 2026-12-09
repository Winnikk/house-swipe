from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field

PropertyType = Literal["house", "apartment"]
Market = Literal["primary", "secondary", "all"]
VerdictValue = Literal["accept", "reject", "unsure"]
Layer = Literal["L1", "L2", "L3"]


class Range(BaseModel):
    min: float | None = None
    max: float | None = None


class DistrictFilter(BaseModel):
    preferred: list[str] = Field(default_factory=list)
    include: list[str] = Field(default_factory=list)
    exclude: list[str] = Field(default_factory=list)


class Keywords(BaseModel):
    must: list[str] = Field(default_factory=list)
    deal_breakers: list[str] = Field(default_factory=list)


class Examples(BaseModel):
    liked: list[str] = Field(default_factory=list)
    disliked: list[str] = Field(default_factory=list)


class ExtractorConfig(BaseModel):
    command: list[str] = Field(
        default_factory=lambda: [
            "codex",
            "exec",
            "--skip-git-repo-check",
            "--sandbox",
            "read-only",
        ]
    )
    batch_size: int = 15
    timeout_s: int = 900
    daily_limit: int = 150


class Profile(BaseModel):
    property_types: list[PropertyType] = Field(default_factory=lambda: ["house"])
    sources: list[str] = Field(
        default_factory=lambda: [
            "otodom",
            "rynekpierwotny",
            "gratka",
            "morizon",
            "nieruchomosci-online",
        ]
    )
    market: Market = "all"
    radius_km: int = 0
    city_only: bool = False
    allowed_outside_city: list[str] = Field(default_factory=list)
    building_types: list[str] = Field(default_factory=list)
    require_garage: bool = False
    price_pln: Range = Field(default_factory=Range)
    area_m2: Range = Field(default_factory=Range)
    rooms: Range = Field(default_factory=Range)
    bedrooms: Range = Field(default_factory=Range)
    plot_m2: Range = Field(default_factory=Range)
    year_built: Range = Field(default_factory=Range)
    price_per_m2: Range = Field(default_factory=Range)
    districts: DistrictFilter = Field(default_factory=DistrictFilter)
    keywords: Keywords = Field(default_factory=Keywords)
    blocked_advertisers: list[str] = Field(default_factory=list)
    taste: str = ""
    examples: Examples = Field(default_factory=Examples)
    l1_slack: float = 0.1
    llm_gate: bool = False
    swipers: list[str] = Field(default_factory=lambda: ["me"])
    max_pages: int = 10
    photos_per_listing: int = 6
    download_photos: bool = False
    extractor: ExtractorConfig = Field(default_factory=ExtractorConfig)
    keep_removed_days: int = 30


class Listing(BaseModel):
    source: str
    source_id: str
    url: str
    property_type: PropertyType
    title: str = ""
    description: str = ""
    price_pln: float | None = None
    area_m2: float | None = None
    rooms: int | None = None
    plot_m2: float | None = None
    year_built: int | None = None
    district: str | None = None
    street: str | None = None
    location_text: str = ""
    lat: float | None = None
    lon: float | None = None
    photo_urls: list[str] = Field(default_factory=list)
    building_type: str | None = None
    has_garage: bool | None = None
    construction_status: str | None = None
    bank: str | None = None
    town: str | None = None
    bedrooms: int | None = None
    condition: str | None = None

    @property
    def id(self) -> str:
        return f"{self.source}:{self.source_id}"


class Verdict(BaseModel):
    layer: Layer
    verdict: VerdictValue
    reason: str
    score: float | None = None


class LlmVerdict(Verdict):
    id: str
    content_hash: str
    layer: Literal["L2", "L3"]


def load_profile(path: Path) -> Profile:
    return Profile.model_validate(yaml.safe_load(path.read_text()) or {})
