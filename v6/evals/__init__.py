"""AURA evaluation harness.

Runs a golden CSV dataset through the live AURA orchestration (and, optionally,
a single-prompt generalist baseline) on Groq, grades each answer against the
behaviour the dataset expects, and writes an HTML cost report in USD and INR.

    python -m evals run                 # full dataset, AURA + generalist baseline
    python -m evals report <run dir>    # rebuild the report from saved results
"""
