from __future__ import annotations
from urllib.parse import urlparse
from app.config import settings


def _safe_http_url(value: object) -> str:
    url = str(value or "").strip()[:2048]
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return ""
    return url


def web_research(query: str, max_results: int = 5) -> dict:
    if not settings.tavily_api_key:
        return {"enabled": False, "results": [], "note": "Live web research is not configured. Add TAVILY_API_KEY to .env to enable current web sources; no real-time claims should be made."}
    try:
        from tavily import TavilyClient
        bounded_results = max(1, min(int(max_results), 8))
        response = TavilyClient(api_key=settings.tavily_api_key).search(
            query=str(query)[:12000], search_depth="advanced", max_results=bounded_results,
            include_answer=False,
        )
        results = []
        for item in response.get("results", []):
            url = _safe_http_url(item.get("url"))
            if not url:
                continue
            results.append({
                "title": str(item.get("title") or "Untitled")[:300],
                "url": url,
                "content": str(item.get("content") or "")[:1800],
                "published_date": str(item.get("published_date") or "")[:80] or None,
            })
        return {"enabled": True, "results": results, "note": "Web results are time-sensitive and should be checked against their linked publisher pages."}
    except Exception as exc:
        return {"enabled": True, "results": [], "note": f"Web search failed ({type(exc).__name__}). Treat live information as unavailable."}
