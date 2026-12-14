"""Deterministic hyperparameter search helpers."""
from itertools import product
DEFAULT_SPACE={"router_temperature":[0.0,0.1,0.2],"agent_temperature":[0.1,0.2,0.3],"judge_temperature":[0.0,0.1,0.2],"retrieval_top_k":[3,5,8],"max_revisions":[0,1]}
def grid_configs(space=None):
 s=space or DEFAULT_SPACE; keys=list(s)
 for values in product(*(s[k] for k in keys)): yield dict(zip(keys,values))
def select_release_candidate(results):
 eligible=[r for r in results if r.get("security_critical_failures",1)==0 and r.get("unsupported_critical_claims",1)==0 and r.get("groundedness",0)>=0.95]
 return min(eligible,key=lambda r:r.get("cost_per_case",float("inf"))) if eligible else None
