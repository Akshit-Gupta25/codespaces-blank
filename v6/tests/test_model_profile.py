from app.agents.common import _profile
from app.config import settings


def test_gpt_oss_agent_profile_uses_high_reasoning_and_large_budget():
    effort, budget, temperature = _profile("agent")
    assert effort == "high"
    assert budget >= 8192
    assert 0.5 <= temperature <= 0.7


def test_router_and_judge_use_separate_budgets():
    _, router_budget, _ = _profile("router")
    _, judge_budget, _ = _profile("judge")
    assert router_budget == settings.groq_router_max_completion_tokens
    assert judge_budget == settings.groq_judge_max_completion_tokens
    assert router_budget < judge_budget
