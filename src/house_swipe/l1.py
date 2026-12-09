import re

from house_swipe.districts import fold, location_parts, resolve
from house_swipe.models import Listing, Profile, Range, Verdict

Finding = tuple[str, str]


def widen(bounds: Range, slack: float) -> Range:
    return Range(
        min=None if bounds.min is None else bounds.min * (1 - slack),
        max=None if bounds.max is None else bounds.max * (1 + slack),
    )


def describe(bounds: Range) -> str:
    low = "" if bounds.min is None else f"{bounds.min:g}"
    high = "" if bounds.max is None else f"{bounds.max:g}"
    return f"[{low}..{high}]"


def price_per_m2(listing: Listing) -> float | None:
    if listing.price_pln and listing.area_m2:
        return round(listing.price_pln / listing.area_m2)
    return None


def check_range(
    name: str, value: float | None, bounds: Range, slack: float = 0.0
) -> Finding | None:
    if bounds.min is None and bounds.max is None:
        return None
    if value is None:
        return ("unsure", f"{name} missing")
    loose = widen(bounds, slack)
    too_low = loose.min is not None and value < loose.min
    too_high = loose.max is not None and value > loose.max
    if too_low or too_high:
        return ("reject", f"{name} {value:g} outside {describe(bounds)}")
    return None


def range_findings(listing: Listing, profile: Profile) -> list[Finding | None]:
    slack = profile.l1_slack
    checks = [
        ("price", listing.price_pln, profile.price_pln, slack),
        ("area", listing.area_m2, profile.area_m2, slack),
        ("rooms", listing.rooms, profile.rooms, 0.0),
        ("bedrooms", listing.bedrooms, profile.bedrooms, 0.0),
        ("year built", listing.year_built, profile.year_built, 0.0),
        ("price/m2", price_per_m2(listing), profile.price_per_m2, slack),
    ]
    if listing.property_type == "house":
        checks.append(("plot", listing.plot_m2, profile.plot_m2, slack))
    return [check_range(*check) for check in checks]


def check_type(listing: Listing, profile: Profile) -> Finding | None:
    if listing.property_type in profile.property_types:
        return None
    return ("reject", f"type {listing.property_type} not wanted")


def words(text: str) -> list[str]:
    return [word for word in re.split(r"[^\w]+", fold(text)) if word]


def mentions(name: str, text: str) -> bool:
    wanted, found = words(name), words(text)
    return bool(wanted) and any(
        found[i : i + len(wanted)] == wanted for i in range(len(found) - len(wanted) + 1)
    )


def vague_allowed(names: list[str], texts: list[str]) -> str | None:
    return next((text for text in texts for name in names if text and mentions(name, text)), None)


def check_extracted_location(listing: Listing, profile: Profile) -> Finding | None:
    place = listing.district or listing.town or "?"
    if listing.bank == "right":
        return ("reject", f"right bank ({place})")
    if listing.bank == "outside":
        allowed = {fold(name) for name in profile.allowed_outside_city}
        if fold(listing.town or "") in allowed or fold(listing.district or "") in allowed:
            return None
        if not profile.city_only:
            return None
        vague = vague_allowed(
            profile.allowed_outside_city, [listing.town or "", listing.district or ""]
        )
        if vague:
            return ("unsure", f"only the commune is known ({vague}), village unclear")
        return ("reject", f"outside Szczecin ({listing.town or place})")
    if listing.bank == "unknown":
        return ("unsure", "location unclear (LLM)")
    return None


def check_district(listing: Listing, profile: Profile) -> Finding | None:
    if listing.bank:
        found = check_extracted_location(listing, profile)
        if found or listing.bank != "left":
            return found
        return check_district_lists(listing, profile)
    texts = [listing.district or "", listing.location_text.replace("|", ",")]
    district, bank = resolve(texts)
    if bank == "right":
        return ("reject", f"right bank ({district})")
    parts = {fold(part) for part in location_parts(texts)}
    allowed = {fold(name) for name in ["Szczecin", *profile.allowed_outside_city]}
    if profile.city_only and listing.location_text and not allowed & parts:
        vague = vague_allowed(profile.allowed_outside_city, [district] if district else list(parts))
        if vague:
            return ("unsure", f"only the commune is known ({vague}), village unclear")
        return ("reject", f"outside Szczecin ({district or 'unknown place'})")
    excluded = next((name for name in profile.districts.exclude if fold(name) in parts), None)
    if excluded:
        return ("reject", f"district {excluded} excluded")
    included = profile.districts.include
    if included and not any(fold(name) in parts for name in included):
        return (
            "reject" if bank == "left" else "unsure",
            f"district {district} not in include list",
        )
    if bank == "unknown":
        return ("unsure", "district unknown")
    return None


def check_building_type(listing: Listing, profile: Profile) -> Finding | None:
    wanted = profile.building_types
    if not wanted or listing.property_type != "house":
        return None
    if listing.building_type is None:
        return ("unsure", "building type unknown")
    if listing.building_type not in wanted:
        return ("reject", f"building type {listing.building_type}")
    return None


def check_garage(listing: Listing, profile: Profile) -> Finding | None:
    if not profile.require_garage or listing.has_garage:
        return None
    if "garaz" in fold(f"{listing.title} {listing.description}"):
        return None
    if listing.has_garage is False:
        return ("reject", "no garage")
    return ("unsure", "garage not confirmed")


def check_district_lists(listing: Listing, profile: Profile) -> Finding | None:
    name = fold(listing.district or "")
    if any(fold(excluded) == name for excluded in profile.districts.exclude):
        return ("reject", f"district {listing.district} excluded")
    included = profile.districts.include
    if included and not any(fold(item) == name for item in included):
        return ("reject", f"district {listing.district} not in include list")
    return None


def keyword_findings(listing: Listing, profile: Profile) -> list[Finding | None]:
    text = fold(f"{listing.title} {listing.description}")
    breakers = [
        ("reject", f"deal-breaker '{word}'")
        for word in profile.keywords.deal_breakers
        if fold(word) in text
    ]
    missing = [
        ("unsure", f"missing keyword '{word}'")
        for word in profile.keywords.must
        if fold(word) not in text
    ]
    return [*breakers, *missing]


def slug(text: str) -> str:
    return "-".join(words(text))


def check_blocked(listing: Listing, profile: Profile) -> Finding | None:
    fields = [
        listing.title,
        listing.description,
        listing.url,
        listing.location_text,
        listing.street or "",
    ]
    text = " ".join(fold(field or "") for field in fields)
    slugs = " ".join(slug(field or "") for field in fields)
    hit = next(
        (name for name in profile.blocked_advertisers if fold(name) in text or slug(name) in slugs),
        None,
    )
    return ("reject", f"blocked advertiser/investment '{hit}'") if hit else None


def evaluate(listing: Listing, profile: Profile) -> Verdict:
    findings = [
        finding
        for finding in [
            check_type(listing, profile),
            check_blocked(listing, profile),
            check_district(listing, profile),
            check_building_type(listing, profile),
            check_garage(listing, profile),
            *range_findings(listing, profile),
            *keyword_findings(listing, profile),
        ]
        if finding
    ]
    rejects = [reason for verdict, reason in findings if verdict == "reject"]
    unsures = [reason for verdict, reason in findings if verdict == "unsure"]
    if rejects:
        return Verdict(layer="L1", verdict="reject", reason="; ".join(rejects))
    if unsures:
        return Verdict(layer="L1", verdict="unsure", reason="; ".join(unsures))
    return Verdict(layer="L1", verdict="accept", reason="all hard criteria met")
