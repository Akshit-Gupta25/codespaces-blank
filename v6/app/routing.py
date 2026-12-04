"""Dependency-light routing fallback used when the classification model is unavailable."""
VALID_AGENTS = {"business", "finance", "it"}


def fallback_routes(text: str) -> list[str]:
    q = text.casefold()
    it_terms = (
        "debug", "bug", "stack trace", "exception", "python", "javascript", "typescript",
        "java code", "write code", "coding", "programming", "algorithm", "dsa", "leetcode",
        "unit test", "integration test", "pytest", "api error", "compile", "compiler",
        "sql query", "database error", "deployment", "server error", "git", "refactor",
        "code review", "function", "class ",
    )
    finance_terms = (
        "transaction", "transactions", "invoice", "accounting", "budget", "cash flow", "expense",
        "financial statement", "ledger", "reconciliation", "payment status", "successful transaction",
        "failed transaction", "pending transaction", "roi", "return on investment", "profit margin",
        "profitability", "financial impact", "cost calculation", "working capital",
    )
    business_terms = (
        "business strategy", "business policy", "business plan", "business model", "business proposal",
        "sop", "dealer", "dealer network", "market opportunity", "business growth", "growth strategy",
        "business development", "vendor onboarding", "customer retention", "aftermarket", "after-sales",
        "business operations", "process improvement",
    )
    routes = []
    if any(term in q for term in it_terms): routes.append("it")
    if any(term in q for term in finance_terms): routes.append("finance")
    if any(term in q for term in business_terms): routes.append("business")
    return list(dict.fromkeys(routes or ["business"]))
