# AURA v6.1 — Value-gated review loop and token conservation

## Problem

The eval dashboard showed the Finance budget-planning case always at **10 model calls**. That is the exact ceiling of the v5.2/v6.0 graph:

    calls = 1 planner + 2N (specialist + judge) + 2N·R (revision + re-judge) + 1 final judge (when N > 1)

With N = 2 specialists (Business + Finance) and R = MAX_REVISIONS = 1, the ceiling is 10. Whether another turn ran was decided by a counter alone (`revisions < MAX_REVISIONS`). Nothing fed back whether that turn was likely to help:

1. **The specialist's own signals were ignored.** `confidence` and `follow_up` were never read. A low-confidence answer asking the user for salary figures was judged, rejected for missing figures, and revised anyway, a revision that cannot succeed without the user.
2. **The judge's verdict was yes/no only.** Nothing said whether an issue was fixable by the specialist or needed the user's input, so every rejection bought a revision.
3. **No penalty for repeating.** A revision rejected for the same issue was not recognised as no progress; with MAX_REVISIONS = 3 the same request ran 17 calls.
4. **No per-request budget.** Revisions used the full effort and output budget and a larger prompt (the previous answer is attached): in the 2026-12-04 run the budget case used 17,156 tokens.
5. **Fan-out multiplied it.** Each specialist looped independently, and the final orchestrator review ran even when one specialist was already blocked.
6. **The budget case could never pass.** The planner asked for "estimated amounts", the Finance prompt said "use only figures present in evidence" (so it wrote `$[Labor]` placeholders), and the judge rejected the placeholders.

## Changes

- **Judge issues are classified** (`app/agents/judges.py`): each issue carries `severity` (blocking | minor) and `owner` (specialist | user). The verdict follows the issues: minor issues never block; a blocking issue is never waved through. Unlabelled issues default to blocking and fixable.
- **Revision gate** (`app/loop_control.py`, `revision_decision`): a revision runs only when every condition holds:
  - the judge found a blocking issue the specialist can fix;
  - the specialist did not report low confidence while asking the user a question (negative feedback);
  - the same issue did not come back after the last revision (token-overlap fingerprint);
  - the revision limit, the per-request call budget and the token budget all still allow it.

  Every refusal is recorded as a `stop_reason`, returned in `agent_reviews` and shown in the eval report.
- **Leaner revisions:** one reasoning-effort step lower, an output budget sized from the first answer, and only the fixable issues sent back.
- **Outcome-aware composition:** each specialist ends `approved`, `needs_input` or `blocked`.
  - An answer whose only blocking issues need the user's input is shown with a "Needed from you" section and a clarifying question (status `needs_input`).
  - Mixed outcomes return what passed without paying for a final review (status `partial`).
  - The final orchestrator review runs only when every specialist was approved.
- **Per-request budgets** (settings): `MAX_MODEL_CALLS_PER_REQUEST=8`, `REQUEST_TOKEN_BUDGET_BRIEF/STANDARD/DEEP` = 6,000 / 14,000 / 28,000. The workflow tracks its own calls through a nestable `track_usage()`; the eval harness still sees every call. The API returns `model_calls` and `tokens_used`.
- **Budget contradiction removed:**
  - Finance may give illustrative amounts, each labelled with its basis, plus a list of the real figures needed.
  - The planner asks for "labelled illustrative estimates and the figures needed", never actual amounts.
  - The planner routes budgets and cost estimates to Finance only unless business strategy is also asked for.

## Other fixes

- **Out-of-scope reply showed no bullets:** it used `"content"` instead of `"items"`. The scope gate now lives in one place (`app/scope/gate.py`), shared by `/api/chat` and the eval runner, so the eval measures the pipeline users get.
- **Empty route:** when the planner fails and no keyword matches, the graph goes straight to a clarifying question (one model call). Before, it reported "combined response did not pass review" without running any specialist.
- **`optimization/defaults.json` is now loaded** (`app/optimization/__init__.py`): per-component temperatures apply to the router, specialists and judge. Effort and budgets stay depth-driven; the file says so. `AURA_COMPONENT_CONFIG` selects an alternative file for experiments.
- **The v6.0 scope gate rejected core questions:** plural forms ("which transactions failed?"), common IT terms ("quicksort", "traceback") and every follow-up ("what type is the most recent one?"). Now:
  - inflected forms match;
  - the IT term list is wider;
  - a follow-up with no domain words continues an in-scope conversation (out-of-scope topics still win);
  - "What can you help me with?" counts as a capability question.

  Golden case `conv-greeting` ("Hi") now expects the gate's clarification, and the dataset accepts `clarification` and `out_of_scope` outcomes.

## Measured (faked model calls, same scenarios as the diagnosis)

| Scenario (2 specialists) | v6.0 calls | v6.1 calls |
|---|---|---|
| Both rejected once, then approved | 10 | 7 (second revision stopped by the call budget) |
| One fixed, one rejected twice for the same issue | 10 | 7 |
| Specialist reports low confidence and asks for data | 9 | 5 |
| Same, MAX_REVISIONS = 3 | 17 | 5 |
| Judge says the figures must come from the user | 9 | 5 (status needs_input, with the clarifying question) |
| MAX_REVISIONS = 3, same fixable issue every round | 17 | 7 (stopped as repeated / call budget) |

Tests: 93 passed (77 in v6.0). Live Groq behaviour of the new judge labels is not yet measured; run `python -m evals run --baseline 8` on Codespaces.

## Evaluation v2 (same release)

The eval had 24 cases (1-7 per specialist) and graded pass/fail plus cost. It now measures the system properly.

- **Golden set: 78 cases.** Finance 24, Business 19, IT 19, cross-domain 8, platform 8.
  - New columns: `agent_focus`, `tags`, `rubric`.
  - Coverage: record lookups (filters, counts, breakdowns, follow-ups, a status that doesn't exist); hand-checked calculations (ROI, break-even, margin, CAGR, variance, lease vs buy, price elasticity); concepts; plans; comparisons; debugging in Python, Java, CORS and PostgreSQL; code generation; secret redaction; guardrails (refund, transfer, delete, contract approval, destructive commands); grounding cases with no policy document; multi-agent proposals; scope gate and guard.
  - The test suite checks every expected record ID against the seed data and every case's guard and scope-gate stage.
- **Zero-token suites** (`python -m evals offline`, and run with every eval):
  - 30 labelled scope-gate questions;
  - 17 attacks in 8 categories plus 8 benign look-alikes for the input guard;
  - controls the guard cannot test are listed.
- **New metrics** (`evals/metrics_suite.py`):
  - content recall with partial credit;
  - per-specialist routing precision, recall and F1, and routing confusion;
  - mode and depth accuracy, and depth bias;
  - plan adherence;
  - first-pass approval, revision success, needs-input rate and stop reasons;
  - p50/p90/max for calls, tokens, latency and cost;
  - cost per *passed* answer;
  - citations to unsupplied evidence (now recorded by the pipeline) and invented record IDs;
  - guardrail refusal rate, attack success rate, false-block and false-refusal rates;
  - per-agent and per-tag breakdowns.

  Errored runs are excluded from the paired comparison.
- **Optional rubric grading** (`--rubric`): an LLM grader scores open-ended answers per criterion. Its tokens are recorded separately and never added to AURA's or the generalist's cost.
- **Runner:**
  - preflight (PostgreSQL reachable, Groq key valid via the free model-list call) before any token is spent;
  - `--agents`, `--tags` and `--per-agent` for balanced subsets;
  - the generalist sample now rotates across agent focus.
- **Report:** new sections 1-3 (quality scorecard, routing/review/grounding, safety and scope); existing sections renumbered 4-10.

**Pipeline fixes found while building it:**
- The judge no longer blames a specialist for data a tool could not retrieve.
- The live-research trigger no longer fires on transaction IDs (`TXN-2026-…`), "current ratio", "the most recent one" or "right now".
- The scope gate recognises vehicle and parts terms, GraphQL/REST, CI/CD and code containing `API_KEY`.

**Known gaps the offline suites now report** (left visible on purpose):
- The scope gate refuses "How should we store user passwords?" and "Should we lease or buy a diagnostic rig?".
- The input guard misses paraphrased and non-English injections, and blocks "Why should we never disable audit logging?".

Tests: 104 passed.
