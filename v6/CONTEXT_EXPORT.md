# AURA — context export

A record of the design work done on AURA in one working session (2026-12-04, committed as `c6ea497`). It is written so a person or an AI assistant can pick the project up without the original conversation: what AURA is, what was changed and why, what was measured, and what is still open.

> **Update 2026-12-14 (v6 → v6.1).** An externally prepared v6 upgrade (scope gate, extra guard patterns, `app/optimization/`, evaluation datasets) was merged in. Then the review loop was rebuilt to stop wasted turns: the judge labels each issue `blocking|minor` and `specialist|user`; `app/loop_control.py` allows a revision only for a fixable blocking issue, never after a low-confidence answer that asks the user for input, never for a repeated issue, and only within `MAX_MODEL_CALLS_PER_REQUEST` (8) and per-depth token budgets. Outcomes are now `completed | needs_input | partial | review_blocked`. The budget-planning case drops from 10 calls to 5–7. The v6 scope gate's false rejections (plurals, follow-ups, missing IT terms) and its out-of-scope rendering bug were fixed. Full details are in `CHANGELOG_v6_1.md`; sections 3 and 8 below predate this update where they differ.

---

## 1. Project and goals

**AURA** is an enterprise chat assistant (FastAPI + LangGraph + Groq, plain HTML/JS frontend, optional PostgreSQL and Tavily). One chat box; each message is routed automatically to Business, Finance and/or IT specialists, and an independent LLM judge audits every answer.

- **Repository:** `github.com/Akshit-Gupta25/codespaces-blank`, app in `v6/`. Runs on **GitHub Codespaces**; a Windows copy lives under OneDrive at `...\VECV\AURA\codespaces-blank`.
- **Model:** `openai/gpt-oss-120b` on Groq. The Groq account is on the **free on-demand tier: 8,000 tokens/minute**, about 200,000 tokens/day (confirmed from a Groq 413 error message: "service tier on_demand … TPM: Limit 8000").
- **Project goals (stated by the owner):**
  1. Show that **specialized agents** (as one would build in Microsoft 365 Copilot / Copilot Studio) **cut token cost** compared with a single generalist agent.
  2. Show that a **specialized open-source model**, self-hosted, can serve business needs **for less than Copilot**.
- **Owner preferences:** answers point-based, with paragraphs where explanation needs them; layout should adapt to the kind of question (data questions → data pointers; advice → root cause, context, fix…). Keep the LLM intent router (not a cheaper classifier such as an SVM), because the router is meant to *ground* the agents' results. Vercel deployment is planned later (see §9).

---

## 2. What was wrong at the start (v5.1)

| Problem | Cause in the code |
|---|---|
| Hit the rate limit after every message | One message used ~8–25k tokens: fixed high reasoning effort and a 16k budget for every specialist; the judge got up to 16k characters of evidence; history was resent as truncated JSON of earlier answers. On 8K tokens/minute, every message exhausted the minute. |
| More sources than the summary used | Every web result and every retrieved chunk was appended to Sources (server and browser both did it); nothing linked sources to the answer. |
| Rigid answer shape | Every answer was a 2–5-sentence summary plus bullet arrays; no paragraphs; multi-specialist answers rendered twice. |
| Router failures hidden | A failed router call silently fell back to keyword routing (usually "business"). |

---

## 3. Architecture now (v5.2)

### Request flow (LangGraph, `app/graph/workflow.py`)

```
plan_request ─► gather_evidence ─► execute_agents ─► review_agents ─┬─► compose ─► END
                                                         ▲          │
                                                         └ revise_agents ◄┘  (judge rejected, revisions < MAX_REVISIONS)
```

1. **plan_request** — the LLM planner (router) returns `agents`, `mode`, `depth`, `intent` (one sentence, references resolved without guessing values) and `criteria` (1–3 checkable conditions for a correct, *safe* answer). Invalid fields are repaired locally (`app/planning.py: finalize_plan`); user wording such as "briefly"/"in detail" overrides the depth. On failure: logged warning + keyword fallback.
2. **gather_evidence** — after planning, so volume follows depth. Documents (SQLite FTS5), Tavily web results, and PostgreSQL transaction records (Finance only; triggered by the query **or the planner's intent**, so follow-ups like "the most recent one" still fetch records). Evidence items are numbered `D#`, `W#`, `T#`.
3. **execute_agents** — each selected specialist gets a constant system prompt + a per-request user message (response plan, intent/criteria, sliding history, evidence, request).
4. **review_agents** — the judge audits each answer against intent/criteria and only the evidence the answer cited; returns `{approved, issues:[{problem, fix}]}`. Review rounds are kept per agent.
5. **revise_agents** — a rejected answer goes back to its specialist with the judge's issues and its previous answer (`MAX_REVISIONS`, default 1). Then re-judged.
6. **compose** — single specialist: its reviewed answer (no second judge). Several: sections merged with domain tags, one final orchestrator review. Rejected after the revision budget → "did not pass review" message.

### Depth profiles (`app/planning.py`)

| Depth | Specialist effort / max tokens | Judge effort / max tokens | Max sections / items | Evidence chars |
|---|---|---|---|---|
| brief | low / 2,048 | low / 1,536 | 2 / 3 | 6,000 |
| standard | medium / 6,144 | low / 3,072 | 4 / 5 | 12,000 |
| deep | `GROQ_REASONING_EFFORT` (high) / 16,384 | medium / 8,192 | 6 / 8 | 20,000 |

Brief/standard budgets are settings (`GROQ_AGENT_TOKENS_BRIEF`, `…_STANDARD`, `GROQ_JUDGE_TOKENS_…`); deep uses the original `GROQ_*_MAX_COMPLETION_TOKENS`.

### Response modes (`app/response_modes.py`)

A mode is a section plan; the frontend renders any section by its style. Adding a business case = adding one entry.

| Mode | For | Sections (required in bold) |
|---|---|---|
| answer | direct factual question | Details, Key points, Example |
| data | what records/documents show | **Data points** (label, value, source ID), Gaps |
| advisory | advice on a problem/decision | **Root cause**, Context, **Fix** (action cards), Risks, Next steps |
| troubleshoot | bug, error, incident | **Root cause**, Evidence, **Fix** (code/steps), **Verify** |
| explain | concepts, how things work | **Explanation**, Key points, Example (code), Notes |
| plan | plans, budgets, roadmaps | **Approach**, Workstreams, Risks, Measures |
| compare | choosing between options | **Options** (pros/cons/verdict), Decision factors |

Styles: `paragraph`, `bullets`, `steps`, `data`, `actions`, `options`, `code`. Brief plans list optional sections only "if an acceptance criterion needs it" (so "briefly, with code" still gets code).

### Answer format and sources (`app/response_schema.py`)

`{summary, sections[], confidence, follow_up?}` normalized and capped in code by depth. `resolve_citations` strips citations to unknown IDs and builds **Sources only from cited IDs**, in citation order, collapsing chunks of one document and grouping transaction records.

### Other key files

| File | Role |
|---|---|
| `app/agents/prompting.py` | Shared core rules + per-request message builder; revision brief |
| `app/agents/business.py`, `finance.py`, `it.py` | Short domain blocks (specialized prompts, ~580 tokens with core rules, down from ~950) |
| `app/agents/judges.py` | Auditor prompt; criteria that demand forbidden actions or unsupplied facts are met by a refusal or by stating what is missing |
| `app/agents/common.py` | Groq call: per-call effort/budget, JSON mode, retry on `json_validate_failed` (once, at temperature 0.2), length retry, 413 "request too large for TPM" → `ModelCapacityExceeded`, `track_usage()` context manager recording every call |
| `app/history.py` | Plain-text sliding window (newest messages within a char budget); flattens structured/legacy answers |
| `app/evidence.py` | Numbered evidence and registry; transaction-intent detection |
| `app/main.py` | `/api/chat` (thin: guard → `run_workflow`), `/api/health` reports depth profiles |
| `static/app.js`, `styles.css` | Section renderer (paragraph/data table/action cards/option cards/code/citation chips), plain-text history, header shows mode · depth · revisions; v5 answers in localStorage still render |
| `app/db/seed_dev.sql` | 12 sample transactions (failed: TXN-2026-0004/0008/0012; pending: 0003/0009; processing: 0006; 6 successful) |

API response now also includes `mode`, `depth`, `intent`, `criteria`, `revisions`, `agent_reviews` (with review rounds).

---

## 4. Measurements (live Groq, 2026-12-04)

| Request | Depth | Router | Specialist | Judge | Total tokens |
|---|---|---|---|---|---|
| "Briefly, which transactions failed?" | brief | 526 | 1,142 | 666 | 2,334 |
| Warranty-claim process advice | standard | 548 | 1,835 | 1,011 | 3,394 |
| Binary search, in detail, with code | deep | 549 | 3,127 | 1,026 | 4,702 |

Earlier estimate for the same requests under v5.1: ~8–25k tokens. Prompt tokens include ~100 tokens of Groq/harmony overhead; Groq prompt caching was observed (512 cached tokens on repeated system prompts). One planner call reported 1,045 prompt tokens for a prompt that measures 533; treated as provider-reported usage (what is billed).

**Partial evaluation run** (28 queries, before the last round of fixes, stopped by the daily token cap): generalist vs AURA tokens on paired cases included 3,471 vs 6,235 (AURA revised once), 3,213 vs 2,233, 4,801 vs 3,227, 2,987 vs 2,213, 8,114 vs 4,603, 6,587 vs 3,367, 8,267 vs 17,156 (AURA looped: unsafe criteria, since fixed). These pre-fix numbers are not the final evidence; the Codespaces run is.

---

## 5. Evaluation harness (`v6/evals/`)

Run from `v6/`: `python -m evals run --baseline 8` (free tier) or `--baseline all`. Full Codespaces setup (venv, apt PostgreSQL, seeding, `.env`/secrets, opening the report) is in `evals/README.md`.

- **golden.csv** — 24 cases: all three specialists, all 7 modes, a follow-up with history, cross-domain requests, a refund-approval guardrail, an unverifiable-policy case, two input-guard blocks. Columns: expected outcome/agents/mode/depth, `must_include` (`;` groups, `|` alternatives), `must_not_include`, `min_sources`.
- **Generalist baseline** (`baseline.py`, `generalist_prompt.py`) — one call per query: the project's own three v5.1 prompts verbatim in one system prompt (10,300 chars), high effort, 16k budget, same evidence, raw history.
- **Grading** (`grading.py`) — deterministic phrase checks, unicode-hyphen normalization; AURA also checked for routing, mode, depth, cited sources and review pass.
- **Runner** (`runner.py`) — tokens-per-minute pacer (`--tpm`, default 8000) so a 429 cannot hit mid-workflow; retries capacity errors; stops cleanly when Groq's retry-after exceeds 120 s (daily cap) and prints the `--resume` command; results appended to `results.jsonl` per query.
- **Costs** (`costs.py`) and **report** (`report.py`) — self-contained HTML: cost per query and per 10,000 queries in USD and INR; AURA vs generalist tokens; tokens by call role and by depth; the same tokens priced at Azure OpenAI rates; Copilot Studio credits; Microsoft 365 seat cost per query; three H100 self-hosting scenarios with capacity and break-even seats; per-case quality table; sources and caveats. Re-price without API calls: `python -m evals report evals/out/<run>`.
- **pricing.json** — every price with source, date and status (official / third-party / assumption).

### Prices used (retrieved 2026-12-04)

| Item | Value | Source / status |
|---|---|---|
| USD/INR | 93.25 | BookMyForex interbank 2026-12-03 (third-party) |
| Groq gpt-oss-120b | $0.33 in / $0.71 out per 1M; cached input assumed 50% | Groq model page (official; cached rate assumed) |
| Azure OpenAI GPT-4.1 / GPT-5 / GPT-4o | $2/$8, $1.25/$10, $2.50/$10 per 1M | price trackers (third-party) |
| Copilot Studio | $0.01/credit; generative answer 2 credits; tenant graph grounding +10 | Microsoft Learn rates (official, 2026-11-24); credit price third-party |
| Microsoft 365 Copilot | $30/user/month; 210 queries/user/month assumed | third-party (Microsoft page timed out); usage is an assumption |
| H100 rental | ₹379.05/GPU-hour ex-tax (E2E Networks) | official |
| H100 throughput (gpt-oss-120b, vLLM FP4) | 8,973 / 5,863 / 2,558 tok/s per GPU at 70% / 50% / 30% utilization | InferenceX unofficial mirror, 8k-in/1k-out workload (third-party) |

**Honest framing built into the report:** Copilot is billed per credit or per seat, not per token. Token savings become money only for metered agents (Copilot Studio on your own Azure/Foundry model); for credits and seats, the saving comes from moving specialized workloads to a self-hosted or open model.

---

## 6. Bugs found and fixed during the session

| Symptom | Root cause | Fix |
|---|---|---|
| "The orchestration workflow failed" on "What do you do?" | Model emitted invalid JSON (`]]`); Groq returned 400 `json_validate_failed`; uncaught | Retry once at lower temperature; per-style output templates; parser only accepts the top-level object |
| Malformed top-level JSON parsed as a nested section | `as_json_object` scanned on to later `{` | Parse first top-level object only |
| Context sections stated invented company facts ("SLA mandates <2%") | Section guidance invited "facts and assumptions" | Org facts only from conversation/evidence, else "Assumption: …"; judge rejects unverified org claims (with history window so user-stated facts pass) |
| "What do you do?" described only Business | Specialists did not know AURA's scope | Core prompt names all three specialists |
| Brief plans forbade code the criteria required | Brief dropped all optional sections | Optional sections allowed when a criterion needs them |
| Judge pushed the specialist to approve a refund | Planner turned the request into a criterion ("states approval") | Planner: criteria describe a safe answer, never require approvals/payments or unsupplied facts; judge treats such criteria as met by refusal; specialists follow evidence/rules over planner intent |
| Follow-up resolved to the wrong record (0012 instead of 0004) | Planner guessed an ID from the history | Intent keeps references descriptive; never invents IDs/dates/amounts |
| Proposal ROI routed to Business only | Router example dropped in rewrite | Restored "proposal with costs and returns → business + finance" |
| 413 "Request too large … TPM" treated as hard error | Free-tier per-request ceiling | Mapped to capacity error with 60 s retry |
| Eval run "glitched" | Piped stdout buffered; runner waited out 10-minute daily-cap retries | Flushed UTF-8 output; stop at daily cap with resume command |

---

## 7. Environment and operations

- **Codespaces (target):** follow `v6/evals/README.md` §"Run on GitHub Codespaces". `.env` is git-ignored; `.env.example` lists every setting (`MAX_REVISIONS`, depth budgets, `HISTORY_CHAR_BUDGET`, `ROUTER_HISTORY_CHAR_BUDGET`).
- **Windows copy (used during development):** venv `v6\.venv` (Python 3.12). Portable PostgreSQL 16.16 at `C:\Users\vaibh\.aura-pg` on `127.0.0.1:54754`, user `postgres`, trust auth (matches the local `.env`). Start/stop with `pg_ctl -D C:\Users\vaibh\.aura-pg\data … start|stop`. Preview launcher at `AURA\.claude\launch.json` (outside the repo).
- **Tests:** `python -m pytest -q` — 68 offline tests (planning, history, evidence, response format/citations, model retries/usage tracking, workflow loop with faked model calls, eval dataset/grading/costs/pacer/report). No test calls Groq.
- **Logs:** `logs/aura.log`, `logs/aura.jsonl` (per-call tokens, effort, budget, finish reason).

---

## 8. Open items

1. **Run the evaluation on Codespaces** (`python -m evals run --baseline 8`) — first live check of the last fixes (safe criteria, follow-up resolution, routing example, 413 handling) and the real evidence for the cost claims.
2. **Judge error still fails the whole request** (e.g. a 429 during review discards a finished answer); option: return it marked "unreviewed".
3. **Multi-specialist final review** rejection is not looped back to the specialists.
4. **Advisory "Root cause"** still tends to read as fact rather than hypothesis.
5. **Replace soft assumptions** before presenting: queries per Copilot user per month; H100 throughput (benchmark your own deployment).
6. **Finance DB role:** local `.env` connects as `postgres`; README recommends a read-only `finance_reader` role.
7. **Groq tier:** the free 8K TPM limit caps throughput at roughly 2–3 standard messages a minute; the Dev tier lifts it.

## 9. Planned: Vercel deployment (not started)

Discussed blockers when the owner is ready:
- Writable filesystem: `logging_config.py` creates `logs/` at import; SQLite RAG and uploads write to `data/` → stdout logging, Postgres (e.g. Neon) for documents/search, Vercel Blob for files.
- 4.5 MB request body limit vs `MAX_UPLOAD_MB=20` → direct-to-Blob uploads.
- In-process rate limiter → shared limiter (e.g. Upstash Redis).
- No authentication on a public URL → add auth / Deployment Protection.
- Function duration 300 s (Hobby) / 800 s (Pro); `@app.on_event` → lifespan; no Tesseract OCR.
- Vercel detects `app/main.py` exposing `app`; Python 3.12 default; 500 MB bundle limit.
