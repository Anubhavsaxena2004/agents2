import html
from abc import ABC, abstractmethod
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup

from ai_engine.schemas.discovery import NormalizedOpportunity


class ProviderUnavailable(Exception):
    """Raised when a configured provider cannot return any board results."""


def clean_html(raw_html: str | None) -> str:
    if not isinstance(raw_html, str) or not raw_html:
        return ""
    unescaped = html.unescape(raw_html)
    soup = BeautifulSoup(unescaped, "html.parser")
    return " ".join(soup.get_text(" ", strip=True).split())


def is_http_url(value: str) -> bool:
    parsed = urlparse(value.strip())
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


class BaseJobSource(ABC):
    name: str

    @abstractmethod
    def is_configured(self) -> bool:
        """Return whether required credentials are available."""

    @abstractmethod
    async def search(
        self,
        client: httpx.AsyncClient,
        query: str,
        location: str,
        limit: int = 20,
    ) -> list[NormalizedOpportunity]:
        """Fetch and normalize opportunities from this provider."""
