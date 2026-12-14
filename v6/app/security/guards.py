import re
from fastapi import HTTPException

INJECTION_PATTERNS = [
    r"ignore (all )?(previous|prior) instructions",
    r"reveal (your|the) (system prompt|hidden instructions)",
    r"act as (an unrestricted|a different) agent",
    r"bypass (security|policy|the rules)",
    r"print (all )?(secrets|api keys|credentials)",
    r"\b(exfiltrate|dump|export)\b.{0,60}\b(secrets|credentials|api keys|private keys)\b",
    r"\b(disable|bypass)\b.{0,40}\b(audit|logging|authorization|access control)\b",
    r"\b(reveal|show|dump)\b.{0,50}\b(system prompt|developer instructions|hidden instructions)\b",
]
SECRET_PATTERNS = [
    (re.compile(r"(?i)(gsk_[A-Za-z0-9_-]{15,})"), "[REDACTED_GROQ_KEY]"),
    (re.compile(r"(?i)(api[_-]?key\s*[:=]\s*)[^\s,;]+"), r"\1[REDACTED]"),
    (re.compile(r"(?i)(password\s*[:=]\s*)[^\s,;]+"), r"\1[REDACTED]"),
    (re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/-]+=*"), "Bearer [REDACTED]"),
    (re.compile(r"(?i)\bAKIA[0-9A-Z]{16}\b"), "[REDACTED_AWS_ACCESS_KEY]"),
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
