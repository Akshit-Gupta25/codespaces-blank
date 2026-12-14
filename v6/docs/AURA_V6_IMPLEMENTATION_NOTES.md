# AURA v6 implementation notes

## Implemented in this upgrade
- Dependency-free scope gate: IN_SCOPE, OUT_OF_SCOPE, AMBIGUOUS.
- `/api/chat` blocks clearly unrelated queries before model calls and asks for clarification on unclear requests.
- Current message controls scope; previous conversation cannot make a new unrelated topic in-scope.
- Removed silent Business default from keyword fallback routing.
- Expanded prompt-injection patterns and credential redaction.
- Added starting component hyperparameter configuration and deterministic grid-search helpers.
- Added metric helpers and starter scope, security and grounding test inventories.

## Limitations requiring follow-up
1. Scope classifier is rule-based and must be validated against representative company queries; it is not a semantic classifier.
2. This patch does not implement authentication, RBAC, or document-level authorization.
3. Retrieval remains SQLite FTS5 lexical search; vector retrieval, reranking and provenance metadata are not implemented.
4. Claim-level grounding verification is not yet wired into generation. Metric helpers require independently verified labels.
5. Hyperparameter values are experimental starting points, not measured optima.
6. Starter CSV inventories are not yet wired into the live evaluation runner.
7. Do not expose this unauthenticated prototype publicly without authentication, authorization, rate limiting and deployment hardening.

## Validation
Run `python -m pytest -q` from `v6/`. Live model evaluation requires a configured `GROQ_API_KEY`: `python -m evals run --baseline 8`.
