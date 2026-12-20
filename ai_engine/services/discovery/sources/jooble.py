import logging
import os
import re
from datetime import datetime

import httpx

from ai_engine.schemas.discovery import NormalizedOpportunity
from ai_engine.services.discovery.sources.base import (
    BaseJobSource,
    clean_html,
    is_http_url,
)

logger = logging.getLogger(__name__)


class JoobleSource(BaseJobSource):
    name = "jooble"

    def __init__(self):
        self.api_key = os.getenv("JOOBLE_API_KEY", "").strip()
        self.host = os.getenv("JOOBLE_HOST", "in.jooble.org").strip()

    def is_configured(self) -> bool:
        return bool(self.api_key)

    async def search(
        self,
        client: httpx.AsyncClient,
        query: str,
        location: str,
        limit: int = 20,
    ) -> list[NormalizedOpportunity]:
        if (
            not self.host
            or "/" in self.host
            or not self.host.casefold().endswith(".jooble.org")
            or not re.fullmatch(r"[A-Za-z0-9_-]+", self.api_key)
        ):
            raise ValueError("Jooble requires a valid key and a Jooble API hostname.")

        response = await client.post(
            f"https://{self.host}/api/{self.api_key}",
            json={
                "keywords": query,
                "location": location,
                "page": 1,
                "ResultOnPage": min(limit, 50),
            },
        )
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict) or not isinstance(payload.get("jobs"), list):
            raise ValueError("Jooble returned an invalid jobs payload.")
        results: list[NormalizedOpportunity] = []
        for item in payload["jobs"]:
            if not isinstance(item, dict):
                continue
            title = clean_html(item.get("title", ""))
            updated_at = None
            updated = item.get("updated")
            if isinstance(updated, str) and updated:
                try:
                    updated_at = datetime.fromisoformat(updated.split(".")[0])
                except ValueError:
                    logger.debug("Ignoring invalid Jooble updated timestamp.")

            apply_url = item.get("link", "")
            if not isinstance(apply_url, str) or not is_http_url(apply_url):
                continue
            results.append(
                NormalizedOpportunity(
                    source="jooble",
                    external_id=f"jbl_{item.get('id', '')}",
                    company_name=item.get("company") or "Unknown Company",
                    role_title=title,
                    location=item.get("location") or location,
                    job_type=(
                        "internship"
                        if "intern" in title.casefold()
                        else (item.get("type") or "unknown")
                    ),
                    description=clean_html(item.get("snippet", ""))[:2500],
                    apply_url=apply_url,
                    posted_at=updated_at,
                )
            )
        return results[:limit]
