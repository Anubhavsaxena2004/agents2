import logging
import os
from abc import ABC, abstractmethod
from dataclasses import dataclass

import httpx

from ai_engine.services.discovery.sources.base import clean_html, is_http_url

logger = logging.getLogger(__name__)


@dataclass
class SearchSnippet:
    source: str
    title: str
    url: str
    snippet: str


class BaseSearchProvider(ABC):
    name: str

    @abstractmethod
    def is_configured(self) -> bool:
        """Return whether required API credentials are configured."""

    @abstractmethod
    async def search(
        self,
        client: httpx.AsyncClient,
        query: str,
        limit: int = 5,
    ) -> list[SearchSnippet]:
        """Search web context for company research."""


class BraveSearchProvider(BaseSearchProvider):
    name = "brave"

    def __init__(self, api_key: str | None = None):
        raw_key = api_key if api_key is not None else os.getenv("BRAVE_SEARCH_API_KEY", "")
        self.api_key = raw_key.strip()

    def is_configured(self) -> bool:
        return bool(self.api_key)

    async def search(
        self,
        client: httpx.AsyncClient,
        query: str,
        limit: int = 5,
    ) -> list[SearchSnippet]:
        response = await client.get(
            "https://api.search.brave.com/res/v1/web/search",
            headers={
                "Accept": "application/json",
                "X-Subscription-Token": self.api_key,
            },
            params={"q": query, "count": min(max(limit, 1), 10)},
        )
        response.raise_for_status()
        payload = response.json()
        web_section = payload.get("web") if isinstance(payload, dict) else None
        items = web_section.get("results") if isinstance(web_section, dict) else None
        if not isinstance(items, list):
            raise ValueError("Brave Search returned an invalid results payload.")

        results: list[SearchSnippet] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            url = item.get("url", "")
            if not isinstance(url, str) or not is_http_url(url):
                continue
            title = clean_html(item.get("title", ""))[:180]
            snippet = clean_html(item.get("description", ""))[:500]
            if not (title or snippet):
                continue
            results.append(
                SearchSnippet(
                    source=self.name,
                    title=title,
                    url=url,
                    snippet=snippet,
                )
            )
            if len(results) >= limit:
                break
        return results


class TavilySearchProvider(BaseSearchProvider):
    name = "tavily"

    def __init__(self, api_key: str | None = None):
        raw_key = api_key if api_key is not None else os.getenv("TAVILY_API_KEY", "")
        self.api_key = raw_key.strip()

    def is_configured(self) -> bool:
        return bool(self.api_key)

    async def search(
        self,
        client: httpx.AsyncClient,
        query: str,
        limit: int = 5,
    ) -> list[SearchSnippet]:
        response = await client.post(
            "https://api.tavily.com/search",
            json={
                "api_key": self.api_key,
                "query": query,
                "search_depth": "basic",
                "max_results": min(max(limit, 1), 10),
            },
        )
        response.raise_for_status()
        payload = response.json()
        items = payload.get("results") if isinstance(payload, dict) else None
        if not isinstance(items, list):
            raise ValueError("Tavily returned an invalid results payload.")

        results: list[SearchSnippet] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            url = item.get("url", "")
            if not isinstance(url, str) or not is_http_url(url):
                continue
            title = clean_html(item.get("title", ""))[:180]
            snippet = clean_html(item.get("content", ""))[:500]
            if not (title or snippet):
                continue
            results.append(
                SearchSnippet(
                    source=self.name,
                    title=title,
                    url=url,
                    snippet=snippet,
                )
            )
            if len(results) >= limit:
                break
        return results


async def search_with_fallback(
    client: httpx.AsyncClient,
    providers: list[BaseSearchProvider],
    query: str,
    limit: int = 5,
) -> tuple[list[SearchSnippet], str | None, list[tuple[str, str]]]:
    """Use the first configured provider; fall back only if it fails or returns empty."""
    active = [provider for provider in providers if provider.is_configured()]
    failures: list[tuple[str, str]] = []

    for provider in active:
        try:
            snippets = await provider.search(client, query=query, limit=limit)
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
            logger.warning(
                "Search provider %s failed for query %r (%s).",
                provider.name,
                query,
                type(exc).__name__,
            )
            failures.append((provider.name, f"Provider request failed ({type(exc).__name__})."))
            continue

        if snippets:
            return snippets, provider.name, failures

    return [], None, failures
