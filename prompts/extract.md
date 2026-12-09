You extract structured facts from Polish real-estate listings for a house search in Szczecin, Poland.
Do not run any commands or use any tools. Reply with ONLY a JSON array, no prose, no code fences.

For every listing in LISTINGS return one object:
{"id": "<copy>", "district": "<osiedle/district name in Polish or null>", "bank": "left|right|outside|unknown",
 "town": "<town if outside Szczecin, else 'Szczecin'>", "building_type": "detached|semi_detached|ribbon|apartment_in_house|apartment|other|null",
 "has_garage": true|false|null, "bedrooms": <int or null>, "condition": "new|ready|renovation|shell|null", "notes": "<max 12 words>"}

Rules:
- Use title, description, street and portal fields together. Portals often put only "Szczecin" in the location; the real place is usually in the text or the street name.
- bank: "left" = inside Szczecin on the west side of the Oder (e.g. Pogodno, Warszewo, Głębokie, Gumieńce, Osów, Krzekowo, Bezrzecze-Krzekowo, Niemierzyn, Turzyn, Śródmieście, Pomorzany, Żelechowa, Stołczyn, Skolwin, Bukowo).
  "right" = inside Szczecin east of the Oder (Prawobrzeże: Dąbie, Słoneczne, Podjuchy, Zdroje, Klęskowo, Kijewo, Załom, Wielgowo, Płonia, Majowe, Bukowe, Żydowce...).
  "outside" = any town or village outside Szczecin city limits (Mierzyn, Przylep, Przecław, Warzymice, Kołbaskowo, Bezrzecze village and Wołczkowo in gmina Dobra, Dobra, Pilchowo village in gmina Police, Police, Stargard, Gryfino, Goleniów...); "2 minuty od Gumieniec" or "przy granicy Szczecina" means outside; set town.
  "unknown" only if nothing in the listing indicates the place.
- If a street is given, use your knowledge of Szczecin streets to place it.
- building_type (pick exactly one; decide from the description, not only the portal category):
  - "detached" = dom wolnostojący: one house, no shared walls.
  - "semi_detached" = dom w zabudowie bliźniaczej / bliźniak / połówka bliźniaka: a whole half of a twin house,
    split VERTICALLY, own entrance, own ground floor AND upper floor/attic, own garden.
  - "ribbon" = dom szeregowy / szeregowiec / segment (also "segment skrajny" / end-of-terrace): one of 3 or more joined houses.
  - "apartment_in_house" = mieszkanie w domu: one unit on a single floor of a house split HORIZONTALLY
    (lokal na parterze / na piętrze, mieszkanie w domu dwulokalowym / w bliźniaku / w kamienicy, "piętro domu", "pół domu" by floors),
    even if the portal lists it as a house. "Dom dwulokalowy" split by floors is apartment_in_house; split side by side is semi_detached.
  - "apartment" = flat in a block of flats.
  - "other" = anything else (plot with a ruin, commercial building, holiday cottage).
- has_garage: true only for a garage (garaż, also in bryle budynku / wolnostojący); a carport (wiata) or parking spaces are false; not mentioned = null.
- bedrooms: count sypialnie if stated; otherwise rooms minus one living room if rooms are given; else null.
- condition: "new" = new build / stan deweloperski / under construction; "shell" = stan surowy; "renovation" = do remontu / do odświeżenia; "ready" = used, ready to live in.
