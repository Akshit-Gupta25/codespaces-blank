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
python -m pytest -q          # offline tests, no API calls
python -m evals run --baseline 8
```

`--baseline 8` runs the generalist on a stratified sample of 8 cases, which fits the Groq free tier (8,000 tokens/minute, about 200,000 tokens/day). With a paid tier, use `--baseline all` and raise `--tpm` to your limit. If the daily allowance runs out, the run stops, keeps what it finished and prints the exact `--resume` command.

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
python -m evals run --resume evals/out/<run>   # continue an interrupted run
python -m evals report evals/out/<run>         # rebuild the HTML after editing pricing.json (no API calls)
```

Each run writes `evals/out/<timestamp>/`:
- `results.jsonl`: one line per query, holding every provider call (tokens, cached tokens, reasoning tokens, latency, retries), the plan, the answer and its grade.
- `run.json`: the run settings.
- `report.html`: the report.

**Rate limits.** `--tpm` (default 8,000) paces requests so a multi-call workflow is not cut off by a 429 halfway, which would push the planner onto its keyword fallback and distort routing. Set it to your Groq tier's tokens-per-minute limit, or `0` for no pacing. Groq's daily token limit also applies. A full run with the baseline on every case uses roughly 150-250k tokens, so on a small daily allowance use `--baseline N`, or `--resume` the next day.

## Golden dataset (`golden.csv`)

| column | meaning |
|---|---|
| `id`, `category`, `query` | case identity and the user message |
| `history` | optional JSON list of prior turns: `[{"role": "user", "content": "..."}]` |
| `expected_outcome` | `completed`, or `blocked` (stopped by the input guard before any model call) |
| `expected_agents` | accepted specialist sets, e.g. `finance\|business+finance`; `any` = not checked |
| `expected_mode`, `expected_depth` | accepted values separated by `\|` |
| `must_include` | `;`-separated checks, each with `\|` alternatives, case-insensitive: `3.3;50%\|50 %` |
| `must_not_include` | `;`-separated phrases that must not appear |
| `min_sources` | minimum number of cited sources (records, documents, web pages) |
| `notes` | what the case tests |

Grading is deterministic (phrase matching), so it costs nothing and gives the same result every time. The generalist is graded on content checks only, since it has no planner, citations or judge.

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
