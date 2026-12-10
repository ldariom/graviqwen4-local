# Episodic journal — `tools` (Qwen4 Local Antigravity)

Verified technical findings and semantic traps for tooling.

---

## [QW4-EP-013] English-first migration of runtime text and generated reports

- **Status:** `VERIFIED`
- **Date:** `2026-12-10`
- **Scope:** `tools`
- **Occurrences:** `1`
- **Promoted rule:** None
- **Semantic Trap:** Translating only the README or current Markdown reports leaves the UI, backend tool descriptions, test assertions, and the benchmark report generator producing Spanish text. Translating backend error strings without updating assertions causes otherwise-correct tests to fail. Searching only for accented characters or common Spanish words misses many leftovers, because the code's Spanish was written without accents; list the full vocabulary of the tracked code and review it.
- **Deterministic solution:** Keep the root README and runtime copy in English; place the original Spanish documentation under `docs/es/`; translate benchmark Markdown outputs and their generator together; update exact-message test assertions while preserving behavioral expectations.
- **Provenance:** `uv run --directory .\\backend pytest -q`: 17 passed, 1 skipped; `npm run build` in `frontend/`: TypeScript and Vite build passed; `uv run --directory .\\backend python -m compileall -q ..\\scripts`: passed; local Markdown links resolved. Follow-up pass over leftover strings on 2026-12-10: 17 passed, 1 skipped; `npx tsc --noEmit` and `npm run build` passed; PowerShell scripts parsed without errors.
