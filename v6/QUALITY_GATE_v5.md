# AURA v5.0 acceptance checklist

## Local deterministic checks
- [ ] Install `requirements.txt` and `requirements-dev.txt` in the supported Python environment.
- [ ] Run `python -m compileall -q app tests`.
- [ ] Run `python -m pytest -q`.
- [ ] Run `node --check static/app.js` (if Node is available).

## TLS / corporate proxy
- [ ] Confirm `TRUSTSTORE_ENABLED=true` in `.env`.
- [ ] Confirm the approved corporate root CA is installed by IT in the Windows trusted root certificate store.
- [ ] Start AURA and check startup logs for truststore initialization success.
- [ ] Check `GET /api/health`; `truststore_enabled` should be true when initialization succeeded.
- [ ] Test a Groq and Tavily request from the managed network.
- [ ] Confirm TLS verification remains enabled; do not use `verify=False` or install an unverified CA.

## Model capacity
- [ ] Set conservative `MODEL_MAX_CONCURRENT`, `MODEL_REQUESTS_PER_MINUTE` and `MODEL_QUEUE_WAIT_SECONDS` values appropriate to the Groq account quota.
- [ ] Run multiple concurrent chat requests.
- [ ] Confirm active calls never exceed `MODEL_MAX_CONCURRENT` within one process.
- [ ] Confirm admitted logical calls do not exceed the rolling minute limit.
- [ ] Confirm overloaded requests receive HTTP 429 and a `Retry-After` header rather than an unhandled server error.
- [ ] If deploying multiple workers or machines, replace the process-local limiter with a shared Redis/database limiter.

## Response quality and UI
- [ ] Test a complex Business request and verify actionable recommendations with rationale, priority, steps, owner, metric and timeline.
- [ ] Test a Finance request with explicit numbers and verify calculations and assumptions.
- [ ] Test an IT debugging/DSA request and verify diagnosis, code/approach and verification guidance.
- [ ] Test a Business + Finance cross-domain request and confirm recommendation cards retain their specialist domain.
- [ ] Confirm `**important terms**` display as bold text and model output is rendered as text, not executable HTML.
- [ ] Confirm concise questions remain concise and the model does not invent owners, metrics, deadlines or facts.

## Operational security
- [ ] Keep the unauthenticated prototype bound to `127.0.0.1`.
- [ ] Do not expose it on a shared network without authentication, authorization, CSRF protection and deployment hardening.
- [ ] Confirm Groq/Tavily data handling is approved by the organization.
