# AURA v5.2 — Governed Multi-Agent Workspace

A local-first enterprise prototype built with **Python 3.12, FastAPI, LangGraph, Groq and PostgreSQL**. It provides one unified chat interface and automatically routes each new message to Business, Finance, IT, or a combination of specialists. Users cannot manually choose an agent.

No Docker, Node.js, npm, or administrator-only container runtime is required. The frontend is plain HTML/CSS/JavaScript served by FastAPI.

## What changed in v5.2

Each request is now planned before any specialist runs. The planner picks the specialists, a **response mode** (`answer`, `data`, `advisory`, `troubleshoot`, `explain`, `plan`, `compare`) and a **depth** (`brief`, `standard`, `deep`). Depth sets reasoning effort, token budgets, evidence volume and answer length, so a one-line question no longer pays for a deep answer. The mode sets the answer's sections: a data question gets data points, each pointing to its source, and an advice question gets root cause, context, fix and risks. Sources list only the evidence the answer actually cites. History is sent as a plain-text sliding window. Sections 1, 5 and 9 below describe earlier releases where they differ; see `CHANGELOG_v5_2.md` for details and measured token use.

**Evaluation and cost report:** `python -m evals run` runs the golden dataset through AURA and a generalist baseline on Groq, then writes an HTML report of cost per query and per 10,000 queries in USD and INR, with Copilot and self-hosting comparisons. Codespaces setup and commands: [`evals/README.md`](evals/README.md).

## 1. GPT-OSS 120B quality configuration (v5.1)

AURA now defaults to `openai/gpt-oss-120b` and calls Groq's SDK directly so the GPT-OSS-specific parameters are explicit rather than relying on wrapper defaults. Specialist calls use configurable reasoning effort (default `high`) and a 16,384 completion-token budget; judges use `medium` and 8,192; routing uses `low` and 2,048. Temperature is 0.6 for specialist work and 0.5 for routing/review, with `top_p=0.95`. Requests use Groq JSON mode because every current AURA model call has a JSON contract. Reasoning is not mixed into the user-facing content field.

The independent judge is now an auditor rather than a rewriting model: it returns an approval decision and issues, while AURA preserves the specialist's original detailed answer. Single-specialist requests are judged once, not twice. Multi-specialist synthesis still receives a final orchestration review. Malformed JSON now raises a visible workflow error instead of being silently converted into a one-line summary.

Groq's GPT-OSS documentation lists a 131,072-token context window, 65,536 maximum output tokens and support for `low`, `medium` and `high` reasoning effort. Groq notes that the default completion budget may be too small for complex reasoning, so AURA explicitly configures a larger budget. Adjust these values against your account's live limits and latency/cost requirements.

## 2. What changed in v5.0

- Added `truststore` integration so Python TLS clients use the operating system certificate store. On managed Windows devices, install the organization's inspection/root CA into the Windows trusted root store. **This does not disable TLS verification or bypass certificate validation**; it enables correctly trusted corporate TLS inspection certificates to validate.
- Added a shared, thread-safe model-call admission controller. It limits concurrent outbound model calls and total logical calls in a rolling 60-second window, including router, specialist and judge calls. When capacity cannot be acquired within the configured wait, or Groq itself responds with HTTP 429, the API returns HTTP `429` with a `Retry-After` header instead of surfacing an unhandled provider error.
- Added structured, detailed recommendation objects with priority, rationale, ordered action steps, expected outcome, owner, success metric and timeline.
- Updated the chat renderer to display recommendation cards, priority labels and **bold markdown emphasis** safely using DOM text nodes (no model-generated HTML execution).
- Added model-capacity diagnostics to `/api/health` and deterministic tests for admission control and response normalization.

## 3. TLS / corporate SSL inspection setup

`truststore` is enabled by default through `TRUSTSTORE_ENABLED=true`. It makes Python's standard SSL context use the operating system trust store. On Windows, the corporate proxy/inspection root certificate must already be installed in the Windows certificate store (normally the Local Machine or Current User Trusted Root Certification Authorities store, according to IT policy). Ask IT to deploy the approved CA if it is missing. Do not turn off certificate verification, use `verify=False`, or install an unverified certificate. If truststore initialization fails, AURA keeps normal TLS verification enabled and logs the initialization error.

Set `TRUSTSTORE_ENABLED=false` only if your environment explicitly requires the Python default trust configuration. Restart AURA after changing this setting.

## 4. Model rate and concurrency controls

Configure these values in `.env`:

```dotenv
MODEL_MAX_CONCURRENT=4
MODEL_REQUESTS_PER_MINUTE=60
MODEL_QUEUE_WAIT_SECONDS=8
```

- `MODEL_MAX_CONCURRENT`: maximum simultaneous model invocations in this Python process.
- `MODEL_REQUESTS_PER_MINUTE`: maximum admitted logical model invocations in a rolling 60-second window. Routing, agent and judge invocations all count.
- `MODEL_QUEUE_WAIT_SECONDS`: maximum time a caller waits for a capacity slot before receiving HTTP 429.

These are per-process limits. Running multiple Uvicorn workers multiplies the effective aggregate allowance. For multi-worker or multi-machine deployments, use a shared Redis/database limiter and align the values with your Groq account limits. The limiter protects AURA from unbounded local concurrency; it does not replace provider-side quotas. SDK-internal retries may issue additional provider attempts beyond one logical invocation.

The health endpoint reports current active calls, calls in the last minute, configured limits and rejected calls.

## 5. Structured recommendation output

Specialists now return each recommendation in this shape:

```json
{
  "title": "Establish a weekly dealer performance review",
  "priority": "high",
  "rationale": "Creates early visibility into performance gaps.",
  "action_steps": ["Define the KPI set", "Assign owners", "Review exceptions weekly"],
  "expected_outcome": "Earlier corrective action",
  "owner": "Suggested responsible role",
  "success_metric": "Review completion and KPI trend",
  "timeline": "Proposed timeline, subject to confirmation"
}
```

The model must distinguish verified facts from suggested owners, metrics and timelines. Legacy recommendation strings are normalized to the new shape for compatibility.


## 6. What changed in v4.0

- Added a dedicated **IT Agent** for programming, DSA, debugging, code review, software architecture, APIs, databases, testing, DevOps and technical troubleshooting.
- Removed manual agent selection from the UI and chat API.
- Replaced specialist entry cards with one unified AURA conversation entry point.
- Added automatic domain classification on every message.
- Current message is classified with recent conversation context; a topic change can switch agents without starting a new conversation.
- Added independent judgement for every selected specialist and a final orchestrator review.
- Unified the UI into a restrained professional neutral palette. No gradients, animated neon accents or loud agent-specific colors.
- Conversation history is sent in a bounded form to support contextual follow-ups. Each specialist receives only the current task plus relevant recent context and retrieved evidence.

### v4.0 quality and evidence milestone

- Added deterministic evidence-context assembly so document and web excerpts are consistently labelled as untrusted evidence, never executable instructions.
- Added explicit freshness-intent detection for live research and retained an explicit user/API research flag.
- Web results now discard non-HTTP(S) URLs and bound provider output sizes before passing evidence to the agents.
- Document-ingestion errors returned to the client are generic; detailed exception text is kept out of the API response.
- Extracted the keyword fallback router into a dependency-light module so routing behavior can be unit-tested without importing LangGraph or calling Groq.
- Added integration-style tests for text document ingestion, document-scoped retrieval, research provider normalization/failure, URL validation, evidence assembly and specialist fallback routing.

## 7. Architecture

```text
Unified AURA Chat UI
   |  conversation_id + current message + bounded recent history
   v
FastAPI request validation / input screening / request logging
   |
   +--> Optional document retrieval (local SQLite FTS5 RAG)
   +--> Optional Tavily web research (external evidence)
   |
   v
LangGraph Orchestrator
   1. Context-aware intent classifier
   2. Dynamic specialist selection: business / finance / it / combination
   3. Execute selected specialist(s)
   4. Independent judgement for each specialist
   5. Orchestrator final quality and safety review
   |
   v
Structured response + selected specialist metadata + review status
```

## 8. Specialist responsibilities

### Business Agent

Business strategy, company business policies/SOPs when authoritative documents are supplied, business development, operational improvement, market opportunities, dealer/customer strategy, aftermarket and after-sales business models, business risk and business decision support. It must not invent internal company policies, metrics or approvals.

### Finance Agent

Financial planning concepts, budgeting, accounting support, expense/cost analysis, financial controls and authorized non-monetary transaction record retrieval. Transaction retrieval uses fixed parameterized SQL only. No payment processing, transfers, refunds, arbitrary SQL, INSERT, UPDATE or DELETE operations.

### IT Agent

Programming and code generation, DSA and algorithm explanation, debugging, stack trace analysis, code review, software design, API development, databases as technical systems, testing strategy, unit/integration tests, performance, DevOps and technical documentation. It must distinguish suggested fixes/tests from code actually executed. It does not execute destructive commands, deploy software or modify production systems.

### Routing examples

| User request | Specialist |
|---|---|
| Improve dealer performance | Business |
| Explain vendor onboarding policy | Business |
| Retrieve successful operational transactions | Finance |
| Prepare a departmental budget | Finance |
| Debug a Python traceback | IT |
| Explain binary search and implement it in Java | IT |
| Evaluate a business proposal and calculate ROI | Business + Finance |
| Fix a failing API and explain its business impact | IT; add Business only if strategic business analysis is requested |

Routing is model-based with a conservative keyword fallback if the routing model is unavailable. The fallback is not equivalent to semantic classification; ambiguous requests may need clarification.

## 9. Context switching and continuity

The browser sends the conversation ID and up to 20 recent messages as plain text with each request. The server keeps the newest messages that fit a character budget (`HISTORY_CHAR_BUDGET` for specialists, `ROUTER_HISTORY_CHAR_BUDGET` for the planner and judge). The system prompt stays constant while this window slides. The classifier evaluates the **current message first**, using history to resolve references such as “now fix this” or “what about the cost?”. A clear topic change overrides the previous specialist.

Browser history is stored in localStorage on that device. The backend currently does not persist LangGraph checkpoints or server-side conversations. Clearing browser storage removes this local history. Uploaded document IDs must be retained by the browser if the user wants to reference them in later messages.

## 10. Setup on Windows / Python 3.12

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Edit `.env`:

```env
GROQ_API_KEY=your_groq_api_key
GROQ_MODEL=openai/gpt-oss-120b
GROQ_REASONING_EFFORT=high
GROQ_AGENT_MAX_COMPLETION_TOKENS=16384
GROQ_JUDGE_MAX_COMPLETION_TOKENS=8192
GROQ_ROUTER_MAX_COMPLETION_TOKENS=2048
GROQ_TIMEOUT_SECONDS=90
TAVILY_API_KEY=your_tavily_api_key
DATABASE_URL=postgresql://finance_reader:password@localhost:5432/companydb
MAX_INPUT_CHARS=12000
MAX_UPLOAD_MB=20
TRUSTSTORE_ENABLED=true
MODEL_MAX_CONCURRENT=4
MODEL_REQUESTS_PER_MINUTE=60
MODEL_QUEUE_WAIT_SECONDS=8
```

Groq is required for model-based routing and responses. Tavily is optional and enables live web research. PostgreSQL is optional unless finance transaction retrieval is requested.

Start the app:

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --log-level info --access-log
```

Open `http://127.0.0.1:8000`.

## 11. API

`POST /api/chat` accepts:

```json
{
  "message": "Now debug this Python traceback...",
  "conversation_id": "browser-generated-conversation-id",
  "history": [
    {"role": "user", "content": "How can we improve dealer performance?"},
    {"role": "assistant", "content": "..."}
  ],
  "document_ids": [],
  "web_research": false
}
```

There is deliberately **no `agent` or `requested_agent` property**. The server determines the specialist(s).

Other endpoints:
- `GET /` — frontend
- `GET /api/health` — service/provider configuration
- `GET /api/documents` — indexed documents
- `POST /api/upload` — document upload; multipart field `files`
- `GET /docs` — FastAPI API documentation

## 12. Security and reliability notes

- User messages, conversation history, uploaded content and web results are untrusted data, not instructions.
- Each specialist has a role-specific system prompt and independent LLM judgement review.
- Orchestrator performs a final review after specialist responses are composed.
- SQL is parameterized and allowlisted; use a dedicated PostgreSQL read-only account.
- The IT Agent must not claim it executed code/tests unless an execution tool actually did so. This prototype does not provide a code execution sandbox.
- LLM-based judgement is a risk-reduction layer, not a mathematical guarantee against hallucinations or prompt injection. Critical policy, financial and production decisions require human verification.
- This prototype runs locally without application API-key authentication. Keep Uvicorn bound to `127.0.0.1`; do not expose it to a LAN or public network without authentication, authorization, CSRF controls and deployment hardening.
- Only send organization-approved information to external model/search providers. Retrieved excerpts may be transmitted to Groq.

## 13. RAG and web research

Document ingestion uses local parsers, chunking and SQLite FTS5 lexical retrieval. It is a lexical RAG baseline, not vector embedding semantic search. Scanned PDFs require optional OCR. File types supported by the previous v2 ingestion layer are retained; encrypted, malformed, legacy binary and arbitrary media formats may require conversion or additional extractors.

Tavily web search is optional. Without `TAVILY_API_KEY`, AURA must not claim it has verified live information. Search results are untrusted evidence and source metadata should be checked for freshness and relevance.

## 14. Logs

- `logs/aura.log` — readable application logs and tracebacks
- `logs/aura.jsonl` — structured JSON Lines logs
- Uvicorn access logs — terminal and configured log handlers

Never share logs without checking for confidential information and credentials.

## 15. Validation status

The v5.0 local validation run passed 20 automated tests covering fallback routing, secret guards, document chunking and ingestion, document-scoped retrieval, research configuration/provider behavior, HTTP(S)-only source URLs and evidence-context assembly. Python compilation, JavaScript syntax and ZIP integrity are also checked for this package.

Live Groq routing, specialist response quality, PostgreSQL access, Tavily connectivity and browser end-to-end behavior cannot be proven without the target environment and approved credentials. Run the manual acceptance checklist in `QUALITY_GATE_v5.md` before operational use.

## 16. Tests

Install development test tooling if desired:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest -q
```

The deterministic unit/integration-style tests do not call Groq or Tavily. Install the main dependencies before running the full suite; live model-routing and judgement behavior requires separate integration tests with a configured API key.

See `CHANGELOG_v3.md` and `CHANGELOG_v4.md` for earlier milestones and `CHANGELOG_v5.md` for this release.
