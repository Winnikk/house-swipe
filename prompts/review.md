# LLM review task (layers L2 + L3)

You are the L2 (text) and L3 (visual) filter of house-swipe. Read `README.md` sections 2-3 first if you have not.

## Input
`data/private/llm/batch.json`, produced by `uv run house-swipe export`. Fields:
- `profile.taste`, `profile.keywords`, `profile.examples`, `profile.districts`: what the owners want.
- `human_feedback`: recent human swipe decisions with reasons. Treat as the strongest signal about taste. If it contradicts `profile.taste`, follow the feedback and mention the conflict in your summary.
- `listings[]`: each has `id`, `content_hash`, `needs` (any of `"extract"`, `"L2"`, `"L3"`), fields, `description`, `photos` (local file paths or URLs).

## Procedure per listing
0. If `extract` in `needs`: fill the structured facts exactly as `prompts/extract.md` defines them (district, bank, town, building_type, has_garage, bedrooms, condition, notes). Read title + description + street, not only the portal fields: portals often say only "Szczecin". The code filter re-runs on your extraction, so wrong or missing facts let bad listings through. Listings without an extraction never reach the swipe queue.
1. If `L2` in `needs`: judge from text and fields only.
   - Check: real location vs claimed (left-bank Szczecin only), condition, renovation scope, legal red flags (share ownership, perpetual usufruct, no access road), noise sources (main road, railway, industry), missing key info, deal-breakers.
   - Location: if `profile.city_only` is true, the house must be inside Szczecin city limits or in a place listed in `profile.allowed_outside_city`. Read the description: portals often put "Szczecin" in the location while the text says e.g. "w Przylepie", "w Mierzynie", "Kołbaskowo", "Bezrzecze". A house in any other village or gmina is `reject` with the place named in the reason.
   - Blocked advertisers: if the developer, agency or investment named in the text matches `profile.blocked_advertisers`, verdict `reject` with the name in the reason.
   - Building type must be one of `profile.building_types`; garage required if `profile.require_garage`.
   - Verdict `reject` only when clearly unsuitable. Unclear -> `unsure`.
2. If `L3` in `needs` and your L2 verdict is not `reject`: open every photo (Read the local file). Judge against `profile.taste` and `human_feedback`.
3. Score 0-10 (10 = must see). Reason: one line, concrete, in Polish, because the owner reads it on the swipe card (e.g. "cegła z lat 90. i siding, ciemne wnętrza, mały ogród").

## Output
Write `data/private/llm/verdicts.json`:
```json
{"verdicts": [
  {"id": "otodom:123", "content_hash": "<copy from input>", "layer": "L2", "verdict": "accept", "score": 7, "reason": "..."},
  {"id": "otodom:123", "content_hash": "<copy from input>", "layer": "L3", "verdict": "reject", "score": 3, "reason": "..."}
],
 "extractions": [
  {"id": "otodom:123", "district": "Gumieńce", "bank": "left", "town": "Szczecin", "building_type": "detached", "has_garage": true, "bedrooms": 4, "condition": "new", "notes": "..."}
]}
```
Allowed `verdict`: `accept` | `reject` | `unsure`. Allowed `layer`: `L2` | `L3`. Always copy `content_hash` unchanged.

Then run `uv run house-swipe import-verdicts data/private/llm/verdicts.json`. Verdicts for listings that no longer need that layer (already judged since the batch was exported) are ignored. Same for extractions of listings that do not need one.

## Finish
Reply to the owner with: number judged, top 3 listings (id, score, reason), and any suggested edit to `profile.taste` based on `human_feedback`. Never edit the profile yourself.
