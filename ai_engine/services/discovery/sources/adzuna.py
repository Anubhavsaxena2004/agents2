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


class AdzunaSource(BaseJobSource):
    name = "adzuna"

    def __init__(self):
        self.app_id = os.getenv("ADZUNA_APP_ID", "").strip()
        self.app_key = os.getenv("ADZUNA_APP_KEY", "").strip()
        self.country = os.getenv("ADZUNA_COUNTRY", "in").strip().lower()

    def is_configured(self) -> bool:
        return bool(self.app_id and self.app_key)

    async def search(
        self,
        client: httpx.AsyncClient,
        query: str,
        location: str,
        limit: int = 20,
    ) -> list[NormalizedOpportunity]:
        if not re.fullmatch(r"[a-z]{2}", self.country):
            raise ValueError("ADZUNA_COUNTRY must be a two-letter country code.")
        params = {
            "app_id": self.app_id,
            "app_key": self.app_key,
            "what": query,
            "results_per_page": min(limit, 50),
            "content-type": "application/json",
        }
        if location.strip().casefold() not in {"", "india", "in", "us", "usa", "uk", "gb"}:
            params["where"] = location

        response = await client.get(
            f"https://api.adzuna.com/v1/api/jobs/{self.country}/search/1",
            params=params,
        )
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict) or not isinstance(payload.get("results"), list):
            raise ValueError("Adzuna returned an invalid results payload.")
        results: list[NormalizedOpportunity] = []
        for item in payload["results"]:
            if not isinstance(item, dict):
                continue
            title = clean_html(item.get("title", ""))
            created_at = None
            created = item.get("created")
            if isinstance(created, str) and created:
                try:
                    created_at = datetime.fromisoformat(
                        created.replace("Z", "+00:00")
                    )
                except ValueError:
                    logger.debug("Ignoring invalid Adzuna created timestamp.")

            apply_url = item.get("redirect_url", "")
            if not isinstance(apply_url, str) or not is_http_url(apply_url):
                continue
            company = item.get("company")
            if not isinstance(company, dict):
                company = {}
            location_data = item.get("location")
            if not isinstance(location_data, dict):
                location_data = {}
            results.append(
                NormalizedOpportunity(
                    source="adzuna",
                    external_id=f"adz_{item.get('id', '')}",
                    company_name=company.get("display_name") or "Unknown Company",
                    role_title=title,
                    location=location_data.get("display_name") or location,
                    job_type=(
                        "internship"
                        if "intern" in title.casefold()
                        else (item.get("contract_time") or "unknown")
                    ),
                    description=clean_html(item.get("description", ""))[:2500],
                    apply_url=apply_url,
                    posted_at=created_at,
                )
            )
        return results[:limit]
