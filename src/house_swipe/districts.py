import unicodedata
from collections.abc import Iterable
from typing import Literal

Bank = Literal["left", "right", "unknown"]

LEFT_BANK_AREAS = (
    "Arkońskie-Niemierzyn",
    "Niemierzyn",
    "Bukowo",
    "Centrum",
    "Drzetowo-Grabowo",
    "Drzetowo",
    "Grabowo",
    "Głębokie-Pilchowo",
    "Głębokie",
    "Pilchowo",
    "Golęcino-Gocław",
    "Golęcino",
    "Gocław",
    "Gumieńce",
    "Krzekowo-Bezrzecze",
    "Krzekowo",
    "Bezrzecze",
    "Łękno",
    "Niebuszewo",
    "Niebuszewo-Bolinko",
    "Bolinko",
    "Nowe Miasto",
    "Osów",
    "Pogodno",
    "Pomorzany",
    "Skolwin",
    "Stare Miasto",
    "Stołczyn",
    "Śródmieście-Północ",
    "Śródmieście-Zachód",
    "Śródmieście-Wschód",
    "Świerczewo",
    "Turzyn",
    "Warszewo",
    "Żelechowa",
    "Zawadzkiego-Klonowica",
)

RIGHT_BANK_AREAS = (
    "Prawobrzeże",
    "Bukowe-Klęskowo",
    "Bukowe",
    "Klęskowo",
    "Dąbie",
    "Kijewo",
    "Osiedle Majowe",
    "Majowe",
    "Płonia-Śmierdnica-Jezierzyce",
    "Płonia",
    "Śmierdnica",
    "Jezierzyce",
    "Podjuchy",
    "Słoneczne",
    "Wielgowo-Sławociesze",
    "Wielgowo",
    "Sławociesze",
    "Załom-Kasztanowe",
    "Załom",
    "Kasztanowe",
    "Zdroje",
    "Żydowce-Klucz",
    "Żydowce",
    "Klucz",
    "Międzyodrze-Wyspa Pucka",
)

LEFT_SIDE_SUBURBS = (
    "Mierzyn",
    "Dobra",
    "Dobra (Szczecińska)",
    "Dołuje",
    "Wołczkowo",
    "Przecław",
    "Warzymice",
    "Kołbaskowo",
    "Skarbimierzyce",
    "Redlica",
    "Lubieszyn",
    "Bezrzecze",
    "Pilchowo",
    "Tanowo",
    "Police",
    "Siadło Dolne",
    "Stobno",
    "Wąwelnica",
    "Sławoszewo",
    "Bobolin",
    "Moczyły",
    "Rosówek",
)

OUTSIDE_RIGHT_GROUPS = ("goleniowski", "stargardzki", "Goleniów", "Stargard", "Kobylanka")

LEFT_BANK_GROUPS = ("Zachód", "Północ", "Śródmieście", "policki")


def fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.casefold().replace("ł", "l"))
    return "".join(char for char in decomposed if not unicodedata.combining(char)).strip()


def location_parts(texts: Iterable[str]) -> list[str]:
    return [part.strip() for text in texts for part in text.split(",") if part.strip()]


def first_match(parts: list[str], names: Iterable[str]) -> str | None:
    folded = {fold(part) for part in parts}
    return next((name for name in names if fold(name) in folded), None)


def resolve(texts: Iterable[str]) -> tuple[str | None, Bank]:
    parts = location_parts(texts)
    if area := first_match(parts, LEFT_BANK_AREAS):
        return area, "left"
    if area := first_match(parts, RIGHT_BANK_AREAS) or first_match(parts, OUTSIDE_RIGHT_GROUPS):
        return area, "right"
    if area := first_match(parts, LEFT_SIDE_SUBURBS):
        return area, "left"
    if group := first_match(parts, LEFT_BANK_GROUPS):
        return group, "left"
    return None, "unknown"
