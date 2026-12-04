# AURA v4.0 — Change log

## Evidence and validation milestone

- Added `app/evidence.py` for deterministic freshness detection and safe evidence-context assembly.
- Added `app/routing.py` to isolate the conservative fallback classifier from LangGraph dependencies.
- Updated the API to use the shared evidence builder for document RAG and Tavily results.
- Hardened web research result normalization: bounded query/result fields, maximum eight results, and HTTP(S)-only source URLs.
- Replaced raw document-ingestion exception details in client responses with a generic error; server logs retain the exception type for diagnosis.
- Added tests for evidence provenance, live-research intent, provider unavailable/success paths, URL validation, text ingestion, document-scoped retrieval, and fallback routing.
- Updated service version to 4.0.0.

## Validation boundary

Automated tests use local fixtures and provider mocks. They do not verify live Groq/Tavily credentials, PostgreSQL connectivity, or browser behavior. See `QUALITY_GATE_v4.md` for the manual acceptance checklist.
