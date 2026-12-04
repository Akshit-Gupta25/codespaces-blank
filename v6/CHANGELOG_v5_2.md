# AURA v5.2 — Depth-scaled effort, response modes and cited sources

## Problems addressed

1. **Rate limiting after every message.** One message used roughly 8–25k tokens: a fixed high-effort specialist, a judge that received up to 16k characters of evidence, and conversation history resent as truncated JSON of earlier answers. On an 8K tokens-per-minute Groq limit, every message exhausted the minute.
2. **Sources unrelated to the answer.** Every web result and every retrieved chunk was appended to Sources whether the answer used it or not, and the browser added one "Knowledge base" line per chunk.
3. **One rigid answer shape.** Every answer was a 2–5 sentence summary plus bullet arrays, whatever the question. Multi-specialist answers were rendered twice.

## Changes

- **Planner** (`app/planning.py`): the router now returns `agents`, `mode` and `depth` (brief / standard / deep). Wording such as "briefly" or "in detail" overrides the model's estimate. A keyword fallback covers all three when the router call fails, and the failure is now logged rather than silent.
- **Depth profiles**: reasoning effort, output-token budget, judge effort and budget, evidence volume, record limit and section/item caps all scale with depth. Deep uses the existing `GROQ_*` settings. Brief and standard use new settings: `GROQ_AGENT_TOKENS_BRIEF`, `GROQ_AGENT_TOKENS_STANDARD`, `GROQ_JUDGE_TOKENS_BRIEF`, `GROQ_JUDGE_TOKENS_STANDARD`.
- **Response modes** (`app/response_modes.py`): `answer`, `data`, `advisory`, `troubleshoot`, `explain`, `plan` and `compare`, each a section plan with per-section styles: `paragraph`, `bullets`, `steps`, `data`, `actions`, `options` and `code`. Adding a business case means adding one entry; the frontend renders any section by its style.
- **Specialized prompts**: one constant system prompt per specialist (shared rules plus a short domain block, about 580 tokens, down from about 950). The per-request response plan, history window, evidence and question go in the user message.
- **Sliding history**: the browser sends plain text. The server keeps the newest messages that fit `HISTORY_CHAR_BUDGET` (6,000 characters) for specialists and `ROUTER_HISTORY_CHAR_BUDGET` (2,000 characters) for the router and judge.
- **Cited evidence**: documents, web results and transaction records are numbered `D#`, `W#` and `T#`. Sources are built only from IDs the answer cites, in citation order, and chunks of one document collapse into a single source. Citations to IDs that were not supplied are removed. The judge sees only the cited evidence.
- **Evidence after planning**: retrieval, web research and transaction lookup moved into the workflow, so their volume follows depth. Transaction records now reach the judge too, so it can verify record-based answers.
- **Grounding rule**: facts about the user's organisation must come from the conversation or evidence, or be written as "Assumption: ...". The judge rejects unverified organisational claims.
- **Frontend**: renders the new section styles and inline citation markers, shows mode and depth in the message header, and no longer stitches sources together itself. Answers saved by v5 in the browser still render with the old layout.
- `app/db/seed_dev.sql`: development sample data for the transactions table.

## Measured (live Groq, `openai/gpt-oss-120b`)

| Request | Depth | Router | Specialist | Judge | Total |
|---|---|---|---|---|---|
| "Briefly, which transactions failed?" | brief | 526 | 1,142 | 666 | 2,334 |
| Warranty settlement advice | standard | 548 | 1,835 | 1,011 | 3,394 |
| Binary search, in detail, with code | deep | 549 | 3,127 | 1,026 | 4,702 |

Tests: 43 passed. The previous suite had 26.

## Judge-feedback loop and JSON reliability (v5.2, second pass)

### Bug fixed: "The orchestration workflow failed" on simple questions
The specialist occasionally emitted malformed JSON (an extra `]` after `sections`). Groq's JSON-mode validator rejected it with `400 json_validate_failed`, and nothing caught that error, so the whole request failed.
- `invoke_text` now retries once on `json_validate_failed`; any other 400 is still raised immediately.
- The output template gives each section style its own exact shape, instead of one shape listing every key. This removes the empty `items`/`language` keys the model was copying into paragraph sections.
- `as_json_object` parses only the first top-level object. Before, a malformed answer could silently parse as one of its own nested sections.

### Planner grounds the run; the judge's feedback loops back to the specialist
- The LLM planner also returns `intent` (what the user actually needs) and up to 3 `criteria` (checkable conditions a correct answer must meet).
- The specialist sees the intent and criteria in its response plan. The judge audits against them and returns each issue as `{problem, fix}`.
- A rejected answer goes back to its specialist with the issues and its previous answer, then is judged again: `review_agents -> revise_agents -> review_agents`. This happens at most `MAX_REVISIONS` times (default 1), then the answer is blocked as before. Each round costs one specialist call and one judge call, and only rejected answers pay it.
- Brief plans now offer optional sections when an acceptance criterion needs one, so "briefly, with code" can still get a code section.
- The API response includes `intent`, `criteria` and `revisions`; the chat header shows "REVIEW PASSED AFTER n REVISION(S)".
- All specialists now know AURA's three-specialist scope, so "what do you do?" describes AURA as a whole.

Tests: 53 passed.
