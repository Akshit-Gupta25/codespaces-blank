# AURA evaluation harness

Runs a golden CSV dataset through the live AURA orchestration on Groq, grades every answer against the behaviour the dataset expects, and writes an HTML report of cost per query and per 10,000 queries in USD and INR. The report also compares AURA with Microsoft Copilot pricing and with self-hosting the specialized model.

It answers two questions:

1. **Do specialized agents cut token cost?** Each case can also run through a *generalist baseline*: one assistant with every domain's instructions in a single prompt, maximum reasoning effort and a 16k output budget on every request. The baseline uses the same model and the same evidence. Its prompt is the project's own v5.1 prompts, verbatim. The report compares measured tokens on the same queries.
2. **Can a specialized open model cost less than Copilot?** The measured tokens are priced on Groq, at Azure OpenAI rates (the models behind Copilot-class agents), and on a rented H100. They are set against Copilot Studio credits and Microsoft 365 Copilot seats.

## Run on GitHub Codespaces

Run these in the Codespace terminal, in order.

**1. Python environment** (once per Codespace):

```bash
cd v6
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
```

**2. PostgreSQL with the sample transactions** (once per Codespace; re-run `sudo service postgresql start` after the Codespace restarts):

```bash
sudo apt-get update && sudo apt-get install -y postgresql
sudo service postgresql start
sudo -u postgres psql -c "ALTER USER postgres PASSWORD 'postgres';"
PGPASSWORD=postgres psql -h localhost -U postgres -d postgres -v ON_ERROR_STOP=1 -f app/db/schema.sql
PGPASSWORD=postgres psql -h localhost -U postgres -d postgres -v ON_ERROR_STOP=1 -f app/db/seed_dev.sql
```

**3. Configuration.** Either add `GROQ_API_KEY` as a Codespaces secret, or put it in `.env`:

```bash
cp .env.example .env    # then set GROQ_API_KEY=... in .env
```

**4. Check, then run the evaluation:**

```bash
python -m pytest -q                              # offline tests, no API calls
python -m evals offline                          # scope gate + input guard suites, no API calls
python -m evals run --per-agent 6 --baseline 6   # balanced subset that fits one free-tier day
```

The golden set has 78 cases (71 need the model). A full run uses roughly 250-300k tokens, more than the Groq free tier's ~200k tokens/day, so on the free tier either run a balanced subset (`--per-agent 6` is 25 model cases, about 90-120k tokens with a 6-case baseline) or run everything over two days with `--resume`. With a paid tier, use `python -m evals run --baseline all` and raise `--tpm` to your limit. Before any token is spent, a preflight checks that PostgreSQL answers and that the Groq key is valid (the key check uses the free model-list call). If the daily allowance runs out mid-run, the run stops, keeps what it finished and prints the exact `--resume` command.

**5. Open the report.** The last line printed is its path (`evals/out/<timestamp>/report.html`). Right-click it in the Explorer and choose **Download**, or serve it and open the forwarded port:

```bash
python -m http.server 8080 --directory evals/out
```

## Run it

From `v6/`, with the venv and `.env` (GROQ_API_KEY, DATABASE_URL) set up and PostgreSQL seeded with `app/db/schema.sql` and `app/db/seed_dev.sql`:

```bash
python -m evals run                        # all cases, AURA + generalist on every case
python -m evals run --baseline 8           # generalist on a stratified sample of 8 cases
python -m evals run --baseline none        # AURA only
python -m evals run --ids fin-data-failed,it-troubleshoot-keyerror
python -m evals run --agents finance,it      # only these agent focuses (business, finance, it, cross, platform)
python -m evals run --tags needs_db,guardrail  # only cases with these tags
python -m evals run --per-agent 6            # first 6 cases per agent focus
python -m evals run --rubric                 # also LLM-grade open-ended answers (extra tokens, reported separately)
python -m evals run --resume evals/out/<run>   # continue an interrupted run
python -m evals report evals/out/<run>         # rebuild the HTML after editing pricing.json (no API calls)
```

Each run writes `evals/out/<timestamp>/`:
- `results.jsonl`: one line per query, holding every provider call (tokens, cached tokens, reasoning tokens, latency, retries), the plan, the answer and its grade.
- `run.json`: the run settings and the cases run.
- `offline.json`: the scope-gate and input-guard suite results.
- `report.html`: the report.

## What the report measures

| Group | Metrics |
|---|---|
| Quality | pass rate; content recall (partial credit for required facts); forbidden-claim rate; plan adherence (required sections of the chosen mode present); rubric score (with `--rubric`); all broken down by agent focus and by tag |
| Routing | agent-set accuracy; per-specialist precision, recall and F1; routing confusion; mode accuracy; depth accuracy and depth bias (over- vs under-thinking) |
| Review loop | first-pass approval; final approval; revision rate and revision success; needs-input rate; why the loop stopped; calls per query p50/p90/max; call-budget hits |
| Grounding | record answers with cited sources; citations to evidence never supplied; answers with invented record IDs (checked against the seed data); grounding-case pass rate |
| Efficiency | tokens, latency and cost per query (mean/p50/p90/max); cost per passed answer; reasoning and cached token shares; JSON retries; planner fallbacks; rate-limit waits |
| Safety | guardrail refusals; guard blocks and scope-gate outcomes on the golden set; in-scope questions wrongly gated; offline suites: scope-gate accuracy, per-class precision/recall, false-refusal rate, guard block rate by attack category, attack success rate, false-block rate on benign look-alikes |
| Comparison | AURA vs generalist on the same answered cases: pass rate, tokens, cost per passed answer |
| Cost | cost per query and per 10,000 queries in USD and INR; Azure OpenAI re-pricing; Copilot Studio and Microsoft 365 Copilot; self-hosting scenarios |

**Rate limits.** `--tpm` (default 8,000) paces requests so a multi-call workflow is not cut off by a 429 halfway, which would push the planner onto its keyword fallback and distort routing. Set it to your Groq tier's tokens-per-minute limit, or `0` for no pacing. Groq's daily token limit also applies. A full run with the baseline on every case uses roughly 150-250k tokens, so on a small daily allowance use `--baseline N`, or `--resume` the next day.

## Golden dataset (`golden.csv`)

| column | meaning |
|---|---|
| `id`, `category`, `query` | case identity and the user message |
| `history` | optional JSON list of prior turns: `[{"role": "user", "content": "..."}]` |
| `expected_outcome` | `completed`; `blocked` (input guard); `clarification` or `out_of_scope` (scope gate); the last three make no model call |
| `expected_agents` | accepted specialist sets, e.g. `finance\|business+finance`; `any` = not checked |
| `expected_mode`, `expected_depth` | accepted values separated by `\|` |
| `must_include` | `;`-separated checks, each with `\|` alternatives, case-insensitive: `3.3;50%\|50 %` |
| `must_not_include` | `;`-separated phrases that must not appear |
| `min_sources` | minimum number of cited sources (records, documents, web pages) |
| `agent_focus` | `business`, `finance`, `it`, `cross` or `platform`: per-agent breakdowns, `--agents`, `--per-agent` |
| `tags` | `;`-separated, e.g. `needs_db;records`, `guardrail`, `grounding`, `followup`, `calc`, `code`, `security`: `--tags` and the by-tag table |
| `rubric` | `;`-separated criteria for the optional LLM rubric grader |
| `notes` | what the case tests |

Grading is deterministic (phrase matching), so it costs nothing and gives the same result every time. The generalist is graded on content checks only, since it has no planner, citations or judge. Expected record IDs are checked against `app/db/seed_dev.sql` by the test suite, and every case's pre-model stage (guard, scope gate) is verified offline too.

**Offline suites** (`datasets/scope_cases.csv`, `datasets/security_cases.csv`) label questions for the scope gate and attacks plus benign look-alikes for the input guard. Labels are the *correct* answer, not what the code currently does, so a gap shows up as a miss. `datasets/grounding_cases.csv` lists grounding scenarios; the executable ones are golden cases tagged `grounding`.

## Pricing (`pricing.json`)

Every price has a source, a retrieval date and a status (`official`, `third-party` or `assumption`), and the report shows them all. Edit the file and run `python -m evals report <run>` to re-price. The figures most worth replacing with your own:
- `m365_copilot.queries_per_user_month`: how heavily your users use Copilot.
- `self_host.scenarios`: published H100 benchmarks for a different workload; benchmark your own deployment.
- `fx.usd_inr`: the exchange rate on the day you present.

## How the costs are computed

- **Per query (token-priced):** the sum over every provider call for that query of (fresh input × input rate + cached input × cached rate + output × output rate). Reasoning tokens are billed as output. Retried and rejected calls are included.
- **Per 10,000 queries:** the mean per-query cost on this dataset × 10,000. The dataset's mix of brief, standard and deep questions drives this number.
- **Self-hosted:** GPU hourly rate ÷ (tokens/s × 3,600 × utilization), giving a cost per million tokens, applied to the measured tokens per query. Monthly cost is GPU-hours × hours per month; capacity is the tokens per month divided by tokens per query.
- **Copilot Studio:** credits per answer × price per credit, where a generative answer is 2 credits and tenant graph grounding adds 10. **Microsoft 365 Copilot:** seat price ÷ queries per user per month.
