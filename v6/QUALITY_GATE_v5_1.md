# AURA v5.1 Quality Gate

## Changes validated offline

- Python compilation: `python -m compileall -q app tests`
- Automated tests: 25 passed, 1 skipped in the available build environment. The skipped workflow test requires LangGraph, which was not installed in this build container; it runs when the full `requirements.txt` is installed.
- Frontend JavaScript syntax: `node --check static/app.js`
- Groq request profile: GPT-OSS model default, explicit reasoning effort, output-token budgets, JSON mode and timeout are configured.
- Judge behavior: reviewer preserves the specialist candidate and reports only approval/issues.
- Single-specialist flow: avoids a redundant second judge; multi-specialist synthesis retains final review.
- Output truncation: one retry with a larger completion budget, then explicit error instead of returning partial text as a successful answer.
- Secrets: API key is read from `.env`; no API key is embedded in source or archive.

## Not validated in this build environment

- No live Groq API request (no user API key / network access available to the build environment).
- No corporate TLS inspection or Windows trust-store integration test.
- No live PostgreSQL, Tavily or browser interaction test.
- The LangGraph-specific workflow test was skipped because LangGraph was not installed in the build environment.

## Post-install checks on the user's Windows machine

```powershell
py -3.12 -m pip install -r requirements.txt
py -3.12 -m compileall -q app tests
py -3.12 -m pytest -q
node --check static/app.js
```

Then confirm `/api/health` reports `model: openai/gpt-oss-120b`, `reasoning_effort: high`, and the expected completion budget. Compare the same prompt with Groq Playground and AURA; capture model ID, reasoning effort, completion budget, finish reason and token usage from `logs/aura.log`.
