"""Conservative, dependency-free organizational scope gate."""
from __future__ import annotations
from dataclasses import dataclass, asdict
import re
@dataclass(frozen=True)
class ScopeDecision:
    classification: str
    reason: str
    matched_domains: tuple[str, ...] = ()
    requires_evidence: bool = False
OUT_OF_SCOPE_PATTERNS = (
 r"\b(cricket|football match|soccer match|nba|ipl score|match score|sports score|cricket|football|basketball|tennis)\b",
 r"\b(movie review|latest movie|celebrity gossip|celebrity news|tv show recommendation)\b",
 r"\b(write me a (love|romantic) poem|romantic poem|dating advice|relationship advice)\b",
 r"\b(recipe for|cooking recipe|what should i eat|restaurant recommendation)\b",
 r"\b(video game|gaming tips|game walkthrough)\b",
 r"\b(weather forecast|weather in [a-z])\b",
 r"\b(vacation itinerary|tourist attractions|holiday destination)\b",
 r"\b(election prediction|political campaign|political party)\b",
)
DOMAIN_PATTERNS = {
 "business": r"\b(business|dealer|vehicle|truck|bus|fleet|spare part|spare|parts|oem|oes|dealership|customer|vendor|supplier|market|sales|aftermarket|after-sales|warranty|operations|process|sop|policy|strategy|productivity|project|stakeholder|commercial vehicle|automotive|organization|organisation|company|team|workflow|proposal)(?:e?s)?\b",
 "finance": r"\b(finance|financial|transaction|invoice|accounting|budget|cash flow|expense|ledger|reconciliation|payment|profit|margin|working capital|tax|cost|revenue|investment|roi|ebitda|balance sheet|income statement|cash flow statement|accounts payable|accounts receivable)(?:e?s)?\b",
 "it": r"\b(graphql|rest api|endpoint|http|cors|snippet|api_key|apikey|docker|kubernetes|ci/cd|pipeline|microservice|monolith|python|java|javascript|typescript|react|fastapi|api|sql|database|postgres|software|code|coding|programming|algorithm|binary search|data structure|quicksort|mergesort|sorting algorithm|time complexity|space complexity|big o|recursion|linked list|traceback|stack trace|exception|keyerror|dsa|debug|bug|error|testing|automation|cybersecurity|security|architecture|system design|deployment|server|git|machine learning|artificial intelligence|ai model|rag|llm|agent|prompt|cloud|network outage|computer network|network configuration)(?:e?s)?\b",
}
def _conversation_domains(history: list[dict] | None, turns: int = 3) -> tuple[str, ...]:
 """Domains of the most recent user turns, each classified on its own words."""
 recent=[m.get("content","") for m in (history or []) if m.get("role")=="user"][-turns:]
 found=[]
 for content in recent:
  text=str(content).casefold()
  if any(re.search(p,text,re.I) for p in OUT_OF_SCOPE_PATTERNS): continue
  found.extend(k for k,p in DOMAIN_PATTERNS.items() if re.search(p,text,re.I) and k not in found)
 return tuple(found)
def classify_scope(query: str, history: list[dict] | None = None) -> ScopeDecision:
 text=(query or "").strip().casefold()
 if not text: return ScopeDecision("AMBIGUOUS","The request is empty or unclear.")
 if any(re.search(p,text,re.I) for p in OUT_OF_SCOPE_PATTERNS):
  return ScopeDecision("OUT_OF_SCOPE","The request is outside AURA's supported organizational and technical domains.")
 domains=tuple(k for k,p in DOMAIN_PATTERNS.items() if re.search(p,text,re.I))
 if domains: return ScopeDecision("IN_SCOPE","The request matches a supported organizational or technical domain.",domains,True)
 if re.search(r"\b(what do you do|what can you do|what can you help( me)? with|your capabilities|help me with aura)\b",text):
  return ScopeDecision("IN_SCOPE","The request concerns AURA's capabilities.",("it",),False)
 # A follow-up with no domain words of its own ("what type is the most recent
 # one?") continues the conversation's scope. It never overrides an out-of-scope
 # topic: that check ran first, so a new unrelated topic is still refused.
 inherited=_conversation_domains(history)
 if inherited:
  return ScopeDecision("IN_SCOPE","Follow-up to an in-scope conversation.",inherited,True)
 return ScopeDecision("AMBIGUOUS","The request's relevance to Business, Finance, or IT cannot be established confidently.")
def decision_dict(d: ScopeDecision) -> dict:
 x=asdict(d); x['matched_domains']=list(d.matched_domains); return x
