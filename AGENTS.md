# Agent entry point

Read in order, fully, before doing anything:
1. `README.md` - spec, constraints, architecture, protocol (source of truth)
2. `TASKS.md` - what is done, what is next, session log
3. `DECISIONS.md` - why things are the way they are, open questions

Follow the working protocol in `README.md` section 10.

## No patching in the rewrite (owner rule, 2026-12-07)
Applies to the Go rewrite (R5), not to this Python MVP. The MVP exists to learn what the product needs; quick, pragmatic changes here are fine. It became a pile of patches because every request was implemented as the quickest change that works; the rewrite must not repeat that:
- Before changing code, check where the change belongs in the design (domains, boundaries, abstractions). If it does not fit cleanly, stop and tell the owner: say what structural change is needed and propose it, instead of patching around it.
- Prefer a small refactor that keeps the structure clear over a fast special case.
- KISS, DRY, SOLID, domain-driven split. No loose helper functions with no home, no duplicated logic, no "temporary" hacks without a task in `TASKS.md`.
- The Go rewrite (R5) starts with an architecture doc agreed with the owner; no Go code before that.
