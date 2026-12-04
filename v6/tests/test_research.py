import sys
import types
from app.config import settings
from app.research import web_research


def test_web_research_fails_closed_when_key_missing(monkeypatch):
    monkeypatch.setattr(settings, "tavily_api_key", "")
    result = web_research("latest market data")
    assert result["enabled"] is False
    assert result["results"] == []
    assert "not configured" in result["note"]


def test_web_research_normalizes_provider_results(monkeypatch):
    monkeypatch.setattr(settings, "tavily_api_key", "test-key")

    class FakeClient:
        def __init__(self, api_key):
            assert api_key == "test-key"
        def search(self, **kwargs):
            assert kwargs["search_depth"] == "advanced"
            return {"results": [{"title": "Report", "url": "https://example.com", "content": "x" * 2000, "published_date": "2026-11-01"}]}

    monkeypatch.setitem(sys.modules, "tavily", types.SimpleNamespace(TavilyClient=FakeClient))
    result = web_research("latest market data")
    assert result["enabled"] is True
    assert len(result["results"]) == 1
    assert len(result["results"][0]["content"]) == 1800
    assert result["results"][0]["published_date"] == "2026-11-01"


def test_web_research_discards_non_http_urls(monkeypatch):
    monkeypatch.setattr(settings, "tavily_api_key", "test-key")

    class FakeClient:
        def __init__(self, api_key):
            pass
        def search(self, **kwargs):
            return {"results": [
                {"title": "Unsafe", "url": "javascript:alert(1)", "content": "bad"},
                {"title": "Safe", "url": "https://example.org/news", "content": "ok"},
            ]}

    monkeypatch.setitem(sys.modules, "tavily", types.SimpleNamespace(TavilyClient=FakeClient))
    result = web_research("news")
    assert len(result["results"]) == 1
    assert result["results"][0]["url"].startswith("https://")
