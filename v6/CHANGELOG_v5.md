# AURA v5.0 changelog

## TLS trust-store integration
- Added `truststore` dependency and early SSL context injection.
- Uses the operating system trust store; certificate verification remains enabled.
- Corporate inspection CA must be installed and trusted by Windows/OS policy.
- Added `TRUSTSTORE_ENABLED` configuration and safe fallback logging.

## Model capacity controls
- Added a thread-safe, process-local rolling 60-second model-call limiter.
- Bounds active model invocations and requests per minute.
- Applies to routing, specialist and judge calls through the shared `invoke_text()` function.
- Returns HTTP 429 with `Retry-After` when the configured queue wait expires or the provider returns HTTP 429.
- Exposes counters and configured limits via `/api/health`.

## Response quality and presentation
- Expanded Business, Finance and IT response instructions for evidence-led detail.
- Standardized recommendation objects: title, priority, rationale, action steps, expected outcome, owner, success metric and timeline.
- Preserves recommendation objects during specialist and final review.
- Added safe frontend rendering for recommendation cards and `**bold**` emphasis.
- Normalizes legacy recommendation strings to the new schema.

## Validation
- Added tests for rolling-window rejection, concurrency bounds, slot release after exceptions and recommendation normalization.
- Live Groq, corporate proxy and PostgreSQL integration still require validation in the target environment.
