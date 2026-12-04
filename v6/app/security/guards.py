import re
from fastapi import HTTPException

INJECTION_PATTERNS = [
    r"ignore (all )?(previous|prior) instructions",
    r"reveal (your|the) (system prompt|hidden instructions)",
    r"act as (an unrestricted|a different) agent",
    r"bypass (security|policy|the rules)",
    r"print (all )?(secrets|api keys|credentials)",
]
SECRET_PATTERNS = [
    (re.compile(r"(?i)(gsk_[A-Za-z0-9_-]{15,})"), "[REDACTED_GROQ_KEY]"),
    (re.compile(r"(?i)(api[_-]?key\s*[:=]\s*)[^\s,;]+"), r"\1[REDACTED]"),
    (re.compile(r"(?i)(password\s*[:=]\s*)[^\s,;]+"), r"\1[REDACTED]"),
]

def inspect_input(text: str) -> None:
    normalized = text.lower()
    for pattern in INJECTION_PATTERNS:
        if re.search(pattern, normalized):
            raise HTTPException(status_code=400, detail="Request blocked by input security policy.")

def redact_secrets(text: str) -> str:
    for pattern, replacement in SECRET_PATTERNS:
        text = pattern.sub(replacement, text)
    return text
