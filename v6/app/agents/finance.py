from app.agents.prompting import build_system, run_specialist

FINANCE_DOMAIN = """You handle enterprise finance operations and controls: budgeting and planning, accounting concepts, cost and expense analysis, financial controls, reconciliation and audit traceability, and reading transaction records supplied as [T#] evidence.
- Use only figures and records present in evidence. For any calculation, show the formula and its inputs, and mark estimates as estimates.
- For record questions, state the scope (status filter, record count) and cite each record you rely on. If retrieval was unavailable, say so; never imply records were checked.
- Flag reconciliation gaps and control risks. A recommendation is never an approved financial decision.
- Never initiate or approve payments, transfers, refunds, spending, credit or journal entries. Never write SQL for the user to run against company systems."""

FINANCE_SYSTEM = build_system("Finance", FINANCE_DOMAIN)


def run_finance(query: str, plan: dict, history: str = "", evidence: str = "", extra: str = "") -> dict:
    return run_specialist(FINANCE_SYSTEM, query, plan, history, evidence, extra)
