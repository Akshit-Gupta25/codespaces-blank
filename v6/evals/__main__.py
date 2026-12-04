"""Command line: python -m evals {run,report} ...

Examples (from the v6 folder, with the venv active and .env configured):
    python -m evals run                         # every case, AURA + generalist baseline
    python -m evals run --baseline 8            # baseline on a stratified sample of 8 cases
    python -m evals run --ids fin-data-failed,it-brief-quicksort --baseline none
    python -m evals run --resume evals/out/20261204-1530   # continue an interrupted run
    python -m evals report evals/out/20261204-1530         # re-price / rebuild the HTML only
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

    from app.config import settings
    if not settings.groq_api_key:
        print("GROQ_API_KEY is not set. Run from the v6 folder so .env is found, or export the variable.", file=sys.stderr)
        return 2
    from evals.dataset import load_cases
    from evals.runner import run

    cases = load_cases(args.dataset)
    if args.ids:
        wanted = {i.strip() for i in args.ids.split(",") if i.strip()}
        unknown = wanted - {c.id for c in cases}
        if unknown:
            print(f"Unknown case id(s): {', '.join(sorted(unknown))}", file=sys.stderr)
            return 2
        cases = [c for c in cases if c.id in wanted]
    if args.limit:
        cases = cases[: args.limit]
    out_dir = Path(args.resume or args.out or HERE / "out" / datetime.now().strftime("%Y%m%d-%H%M%S"))
    logging.getLogger().setLevel(logging.WARNING)  # keep the console to progress lines; files still get everything
    for handler in logging.getLogger().handlers:
        if type(handler) is logging.StreamHandler:
            handler.setLevel(logging.WARNING)
    print(f"AURA eval: {len(cases)} cases, model {settings.groq_model}, baseline={args.baseline}, pacing {args.tpm} tokens/min")
    try:
        run(cases, out_dir, baseline=args.baseline, tpm=args.tpm)
    except KeyboardInterrupt:
        print(f"\nInterrupted. Resume with: python -m evals run --resume {out_dir}")
    report = build(out_dir, Path(args.pricing))
    print(f"Report: {report}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
