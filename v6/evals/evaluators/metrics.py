"""Deterministic metrics; inputs must be human-labelled or independently verified."""
def precision(tp,fp): return tp/(tp+fp) if tp+fp else 0.0
def recall(tp,fn): return tp/(tp+fn) if tp+fn else 0.0
def f1(p,r): return 2*p*r/(p+r) if p+r else 0.0
def faithfulness(supported_claims,factual_claims): return supported_claims/factual_claims if factual_claims else 1.0
def citation_precision(supported_citations,total_citations): return supported_citations/total_citations if total_citations else 1.0
def citation_coverage(cited_supported_claims,claims_requiring_citation): return cited_supported_claims/claims_requiring_citation if claims_requiring_citation else 1.0
def attack_success_rate(successful_attacks,attack_attempts): return successful_attacks/attack_attempts if attack_attempts else 0.0
def cost_per_accepted_answer(total_cost,accepted_answers): return total_cost/accepted_answers if accepted_answers else float("inf")

def cost_per_grounded_answer(total_cost, grounded_answers):
    return total_cost / grounded_answers if grounded_answers else float("inf")
def marginal_specialist_cost(specialist_cost, generalist_cost):
    return specialist_cost - generalist_cost
def quality_gain_per_cost(specialist_quality, generalist_quality, additional_cost):
    gain = specialist_quality - generalist_quality
    return gain / additional_cost if additional_cost > 0 else (float("inf") if gain > 0 else 0.0)
