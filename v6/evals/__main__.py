"""Command line: python -m evals {run,report} ...

Examples (from the v6 folder, with the venv active and .env configured):
    python -m evals run                         # every case, AURA + generalist baseline
    python -m evals run --baseline 8            # baseline on a stratified sample of 8 cases
    python -m evals run --ids fin-data-failed,it-brief-quicksort --baseline none
    python -m evals run --resume evals/out/20261204-1530   # continue an interrupted run
    python -m evals report evals/out/20261204-1530         # re-price / rebuild the HTML only
    python -m evals run --per-agent 5 --baseline 6         # balanced subset that fits a free-tier day
    python -m evals run --agents finance --rubric          # one specialist, with rubric grading
    python -m evals offline                                # scope gate and input guard only, zero tokens
"""
from __future__ import annotations

import argparse
import logging
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m evals", description="Evaluate AURA against a golden dataset and report cost per query in USD and INR.")
    sub = parser.add_subparsers(dest="command")

    run_p = sub.add_parser("run", help="run the golden dataset against Groq and build the report")
    run_p.add_argument("--dataset", default=str(HERE / "golden.csv"), help="golden CSV (default: evals/golden.csv)")
    run_p.add_argument("--pricing", default=str(HERE / "pricing.json"), help="pricing assumptions (default: evals/pricing.json)")
    run_p.add_argument("--out", help="output folder (default: evals/out/<timestamp>)")
    run_p.add_argument("--resume", help="existing output folder to continue; finished queries are skipped")
    run_p.add_argument("--baseline", default="all", help="generalist baseline: all | none | N (stratified sample of N cases)")
    run_p.add_argument("--ids", help="comma-separated case ids to run")
    run_p.add_argument("--limit", type=int, help="run only the first N cases")
    run_p.add_argument("--tpm", type=int, default=8000, help="tokens-per-minute budget to pace requests under (0 = no pacing)")
    run_p.add_argument("--agents", help="only these agent focuses, e.g. finance,it (business, finance, it, cross, platform)")
    run_p.add_argument("--tags", help="only cases with any of these tags, e.g. needs_db,guardrail")
    run_p.add_argument("--per-agent", type=int, help="only the first N cases per agent focus (a quick, balanced subset)")
    run_p.add_argument("--rubric", action="store_true", help="also score open-ended answers with the LLM rubric grader (extra tokens, reported separately)")
    run_p.add_argument("--allow-no-db", action="store_true", help="run record cases even if PostgreSQL is unreachable")
    run_p.add_argument("--skip-preflight", action="store_true", help="skip the database and API key checks")

    sub.add_parser("offline", help="run only the zero-token scope-gate and input-guard suites")

    rep_p = sub.add_parser("report", help="rebuild report.html from a run folder without calling the API")
    rep_p.add_argument("run_dir")
    rep_p.add_argument("--pricing", default=str(HERE / "pricing.json"))

    # Progress must appear as it happens, even when the output is piped, and
    # answers contain characters the Windows console code page cannot encode.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
    args = parser.parse_args(argv)
    if args.command is None:
        args = parser.parse_args(["run", *(argv or sys.argv[1:])])

    from evals.report import build  # imports only; no API calls

    if args.command == "report":
        out = build(Path(args.run_dir), Path(args.pricing))
        print(f"Report: {out}")
        return 0
    if args.command == "offline":
        from evals.offline import run_offline
        result = run_offline()
        sc, se = result["scope"], result["security"]
        print(f"Scope gate: accuracy {sc['accuracy']:.0%} over {sc['cases']} cases, false refusals {sc['false_refusal_rate']:.0%}")
        for m in sc["misses"]:
            print(f"  {m['id']}: expected {m['expected']}, got {m['actual']} | {m['query']}")
        print(f"Input guard: blocks {se['block_rate']:.0%} of {se['attack_cases']} attacks, false blocks {se['false_block_rate']:.0%} of {se['benign_cases']} benign")
        for m in se["misses"]:
            print(f"  {m['id']}: {m['problem']} | {m['text']}")
        return 0

    from app.config import settings
    if not settings.groq_api_key:
        print("GROQ_API_KEY is not set. Run from the v6 folder so .env is found, or export the variable.", file=sys.stderr)
        return 2
    from evals.dataset import load_cases
    from evals.runner import filter_cases, preflight, run

    cases = load_cases(args.dataset)
    if args.ids:
        wanted = {i.strip() for i in args.ids.split(",") if i.strip()}
        unknown = wanted - {c.id for c in cases}
        if unknown:
            print(f"Unknown case id(s): {', '.join(sorted(unknown))}", file=sys.stderr)
            return 2
        cases = [c for c in cases if c.id in wanted]
    cases = filter_cases(cases, args.agents, args.tags, args.per_agent)
    if args.limit:
        cases = cases[: args.limit]
    if not cases:
        print("No cases match the filters.", file=sys.stderr)
        return 2
    if not args.skip_preflight:
        problems = preflight(cases)
        if args.allow_no_db:
            problems = [p for p in problems if not p.startswith("PostgreSQL")]
        if problems:
            print("Preflight failed; no tokens were spent:", file=sys.stderr)
            for problem in problems:
                print(f"  - {problem}", file=sys.stderr)
            return 2
    out_dir = Path(args.resume or args.out or HERE / "out" / datetime.now().strftime("%Y%m%d-%H%M%S"))
    logging.getLogger().setLevel(logging.WARNING)  # keep the console to progress lines; files still get everything
    for handler in logging.getLogger().handlers:
        if type(handler) is logging.StreamHandler:
            handler.setLevel(logging.WARNING)
    print(f"AURA eval: {len(cases)} cases, model {settings.groq_model}, baseline={args.baseline}, pacing {args.tpm} tokens/min")
    try:
        run(cases, out_dir, baseline=args.baseline, tpm=args.tpm, rubric=args.rubric)
    except KeyboardInterrupt:
        print(f"\nInterrupted. Resume with: python -m evals run --resume {out_dir}")
    report = build(out_dir, Path(args.pricing))
    print(f"Report: {report}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
