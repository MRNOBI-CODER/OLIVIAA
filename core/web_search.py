"""Lightweight live web search helper so Olivia can answer current news/weather/cricket/fact queries."""

import logging
import re

import httpx

logger = logging.getLogger(__name__)

LIVE_QUERY_HINTS = re.compile(
    r"\b(news|weather|mausam|score|cricket|ipl|match|price|rate|bitcoin|gold|aaj ka|today|latest|live|current|winner|released|2026|2027)\b",
    re.IGNORECASE,
)


def needs_live_search(text: str) -> bool:
    cleaned = (text or "").strip()
    if len(cleaned) < 8:
        return False
    return bool(LIVE_QUERY_HINTS.search(cleaned))


async def quick_web_search(query: str, max_results: int = 3, timeout: float = 8.0) -> str:
    """Fetch concise DuckDuckGo instant + lite snippets without requiring an API key."""
    q = (query or "").strip()
    if not q:
        return ""
    snippets: list[str] = []
    headers = {"User-Agent": "Mozilla/5.0 (compatible; OliviaBot/3.0)"}
    try:
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=True, headers=headers) as client:
            # 1) DuckDuckGo Instant Answer API
            resp = await client.get(
                "https://api.duckduckgo.com/",
                params={"q": q, "format": "json", "no_html": "1", "skip_disambig": "1"},
            )
            if resp.status_code == 200:
                data = resp.json()
                if data.get("AbstractText"):
                    snippets.append(data["AbstractText"][:300])
                for topic in (data.get("RelatedTopics") or [])[:max_results]:
                    if isinstance(topic, dict) and topic.get("Text"):
                        snippets.append(topic["Text"][:220])
            # 2) Fallback to DuckDuckGo HTML lite results if instant answer was empty
            if not snippets:
                html_resp = await client.post("https://html.duckduckgo.com/html/", data={"q": q})
                if html_resp.status_code == 200:
                    matches = re.findall(r'class="result__snippet"[^>]*>(.*?)</a>', html_resp.text, re.S)
                    for m in matches[:max_results]:
                        clean = re.sub(r"<[^>]+>", "", m).strip()
                        if clean:
                            snippets.append(clean[:240])
    except Exception as exc:
        logger.debug("Live web search skipped: %s", exc)
    return "\n".join(f"- {s}" for s in snippets[:max_results])
