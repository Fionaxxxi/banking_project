from __future__ import annotations
from dataclasses import dataclass
import json
import httpx
import os
from .sources import canonicalize_url, assess_source_quality, assert_safe_fetch_target
from .security import UntrustedContentScanner
from .budget import ResearchBudget


@dataclass
class WebSearchResult:
    title: str; url: str; snippet: str; quality: str = "unknown"


@dataclass
class WebFetchResult:
    url: str; title: str; text: str; quality: str; safe: bool; matched_patterns: list[str]


class WebResearchClient:
    def __init__(self, *, transport=None, timeout: float = 15.0, budget: ResearchBudget | None = None, search_endpoint: str | None = None, search_api_key: str | None = None):
        self.transport = transport; self.timeout = timeout; self.budget = budget or ResearchBudget(); self.scanner = UntrustedContentScanner(); self.cache: dict[str, WebFetchResult] = {}; self.search_endpoint = search_endpoint or os.getenv("WEB_SEARCH_ENDPOINT", ""); self.search_api_key = search_api_key or os.getenv("WEB_SEARCH_API_KEY", "")

    async def search(self, query: str, *, limit: int = 5) -> list[WebSearchResult]:
        self.budget.consume_search()
        if not self.search_endpoint:
            # Provider-neutral baseline: deployments may inject a connector endpoint.
            return []
        async with httpx.AsyncClient(timeout=self.timeout, transport=self.transport) as client:
            headers = {"Authorization": f"Bearer {self.search_api_key}"} if self.search_api_key else {}
            response = await client.get(self.search_endpoint, params={"q": query, "limit": limit}, headers=headers)
            response.raise_for_status()
        payload = response.json()
        rows = payload.get("results", payload if isinstance(payload, list) else [])
        return [WebSearchResult(str(row.get("title", "")), canonicalize_url(str(row.get("url", ""))), str(row.get("snippet", "")), assess_source_quality(str(row.get("url", ""))).value) for row in rows[:limit] if row.get("url")]

    async def fetch(self, url: str) -> WebFetchResult:
        canonical = canonicalize_url(url)
        assert_safe_fetch_target(canonical)
        if canonical in self.cache: return self.cache[canonical]
        async with httpx.AsyncClient(timeout=self.timeout, follow_redirects=True, transport=self.transport) as client:
            response = await client.get(canonical, headers={"User-Agent": "ResearchAgent/1.0", "Accept": "text/html,application/xhtml+xml,text/plain;q=0.9"})
            response.raise_for_status(); raw = response.content; self.budget.consume_fetch(len(raw))
        text = self._clean_html(response.text, response.headers.get("content-type", ""))
        scan = self.scanner.scan(text)
        result = WebFetchResult(canonical, response.url.host or canonical, scan.sanitized_text, assess_source_quality(canonical).value, scan.safe, scan.matched_patterns)
        self.cache[canonical] = result
        return result

    @staticmethod
    def _clean_html(text: str, content_type: str) -> str:
        if "html" not in content_type.lower(): return text
        try:
            from bs4 import BeautifulSoup
            soup = BeautifulSoup(text, "html.parser")
            for tag in soup(["script", "style", "noscript", "nav", "footer", "header"]): tag.decompose()
            return "\n".join(line.strip() for line in soup.get_text("\n").splitlines() if line.strip())
        except ImportError:
            return text
