# AURA v5.1 — GPT-OSS 120B quality and reliability fixes

## Root causes addressed

1. The project defaulted to `llama-3.3-70b-versatile`, not `openai/gpt-oss-120b`, so a fresh installation did not actually use the model the operator expected unless `.env` was changed.
2. The Groq request did not explicitly set GPT-OSS `reasoning_effort` or `max_completion_tokens`. Groq documents a 1,024-token default completion budget for reasoning requests; reasoning tokens consume that budget and can leave very little user-visible answer.
3. Specialist responses were independently judged and then judged again by the orchestrator even for single-agent requests. The reviewer was allowed to rewrite the answer, which could compress a detailed answer into a short generic response.
4. Malformed/non-JSON output was silently converted into a `summary` string, concealing response-format failures and producing weak downstream results.

## Changes

- Default model changed to `openai/gpt-oss-120b`.
- Replaced implicit LangChain model defaults with direct Groq SDK calls and explicit GPT-OSS parameters: configurable reasoning effort (`high` by default for specialists), `max_completion_tokens` 16,384 for agents, 8,192 for judges, 2,048 for routing, `temperature` 0.6/0.5, `top_p` 0.95, `include_reasoning=false`, and JSON-object response mode.
- Added provider usage logging (prompt/completion/total tokens, purpose, reasoning effort, finish reason) without logging prompts or response content.
- Added explicit timeout and output-truncation detection.
- Changed judges to audit and return approval/issues only; original specialist content is preserved instead of being rewritten.
- Single-agent requests now receive one independent specialist review; multi-agent synthesis retains a final orchestration review.
- JSON parsing now fails explicitly instead of silently downgrading malformed output into a one-line summary.
- Bounded conversation history to the latest 12 messages (2,500 characters each) and evidence context to 24,000 characters to reduce irrelevant historical prompt load.
- Added tests for strict JSON parsing and judge answer preservation.

## Validation scope

Offline code checks and automated tests validate application logic only. No live Groq request can be claimed without the operator's API key and network environment. After installing requirements, run `python -m pytest -q`, start AURA and compare the same prompt in Groq Playground and AURA while recording model ID, reasoning effort, output-token budget and usage metadata.
