# AURA v6 — scope, security and evaluation foundation

## Added
- Pre-orchestration scope gate for IN_SCOPE, OUT_OF_SCOPE and AMBIGUOUS requests.
- Explicit out-of-scope response and clarification response at `/api/chat`.
- Topic changes in the current message take precedence over conversation history.
- Removed implicit Business routing when no keyword route matches.
- Expanded input security patterns and response secret redaction.
- Initial per-component hyperparameter experiment manifest.
- Deterministic grid-search and release-candidate selection helpers.
- Grounding/security metric helpers and starter evaluation datasets.

## Not yet implemented
- Semantic or trained scope classifier.
- Authentication, RBAC and document-level authorization.
- Hybrid vector + lexical retrieval and reranking.
- Claim-level evidence entailment integrated into workflow.
- Live security/grounding datasets wired into the runner.
- Automated Bayesian optimization and deployment of selected parameters.

The new classifier is deliberately conservative and requires organization-specific test coverage before production use.
