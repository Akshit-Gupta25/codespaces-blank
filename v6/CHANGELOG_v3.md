# AURA v3.0 — Change log

## Orchestration
- Added the IT specialist for software development, DSA, debugging, code review, testing, APIs, databases and technical operations.
- Replaced the two-agent fixed router with a context-aware dynamic router for Business, Finance, IT and supported multi-agent combinations.
- Removed manual agent selection from the request schema and user interface.
- Added bounded recent conversation history and conversation IDs to each chat request so topic changes can route to another specialist without opening a new conversation.
- Added independent judgement for each selected agent and retained a final orchestrator judgement pass.
- Judgement prompts now receive relevant retrieved evidence and must distinguish evidence-backed facts from assumptions.

## Agent quality
- Expanded Business instructions for governance, policy provenance, strategy, practical recommendations and cross-domain boundaries.
- Expanded Finance instructions for traceable calculations, transaction provenance, financial controls and read-only database boundaries.
- Added IT instructions requiring explicit uncertainty, safe fixes, complexity analysis for DSA, test recommendations and honest reporting about code execution.

## User experience
- Removed agent picker, specialist sidebar navigation and agent-specific start-conversation cards.
- Added one unified AURA entry point and automatic routing status in assistant replies.
- Replaced strong agent colors with a restrained neutral enterprise palette and removed gradient styling.
- Preserved responsive layout, profile, settings, recent conversations, attachments and message-only chat scrolling.
- Persisted uploaded document references with the browser conversation so they can be reused in that conversation.

## Important limitations
- IT Agent is an LLM-based engineering assistant; it does not execute code in a sandbox, run tests, deploy applications or modify source files autonomously.
- Model-based classification and judgement can still make mistakes; human review remains necessary for critical actions.
- The prototype's browser conversation history is local to the browser, not a server-side durable LangGraph checkpoint.
