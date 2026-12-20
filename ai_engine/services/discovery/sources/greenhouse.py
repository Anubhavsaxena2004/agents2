import asyncio
import logging
from datetime import datetime

import httpx

from ai_engine.schemas.discovery import NormalizedOpportunity
from ai_engine.services.discovery.sources.base import (
    BaseJobSource,
    ProviderUnavailable,
    clean_html,
    is_http_url,
)

logger = logging.getLogger(__name__)

DEFAULT_GREENHOUSE_BOARDS: list[tuple[str, str, str]] = [
    ("postman", "Postman", "https://www.postman.com"),
    ("stripe", "Stripe", "https://stripe.com"),
    ("gitlab", "GitLab", "https://about.gitlab.com"),
    ("cloudflare", "Cloudflare", "https://www.cloudflare.com"),
    ("databricks", "Databricks", "https://www.databricks.com"),
    ("figma", "Figma", "https://www.figma.com"),
]


class GreenhouseSource(BaseJobSource):
    name = "greenhouse"

    def __init__(self, boards: list[tuple[str, str, str]] | None = None):
        self.boards = boards or DEFAULT_GREENHOUSE_BOARDS

    def is_configured(self) -> bool:
        return True

    async def _fetch_board(
        self,
        client: httpx.AsyncClient,
        token: str,
        company_name: str,
        company_website: str,
        keywords: list[str],
        location: str,
        remote_ok: bool,
    ) -> list[NormalizedOpportunity]:
        response = await client.get(
            f"https://boards-api.greenhouse.io/v1/boards/{token}/jobs",
            params={"content": "true"},
        )
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict) or not isinstance(payload.get("jobs"), list):
            raise ValueError("Greenhouse returned an invalid jobs payload.")
        jobs = payload["jobs"]
        location_filter = location.strip().casefold()
        results: list[NormalizedOpportunity] = []

        for job in jobs:
            if not isinstance(job, dict):
                continue
            title = job.get("title", "")
            if not isinstance(title, str) or not title.strip():
                continue
            location_data = job.get("location")
            if not isinstance(location_data, dict):
                location_data = {}
            job_location = location_data.get("name", "Unspecified")
            if not isinstance(job_location, str):
                job_location = "Unspecified"
            description = clean_html(job.get("content", ""))
            searchable = f"{title} {description}".casefold()
            if keywords and not any(keyword in searchable for keyword in keywords):
                continue

            location_text = job_location.casefold()
            is_remote = "remote" in location_text
            if location_filter and location_filter not in location_text and not (
                remote_ok and is_remote
            ):
                if location_filter == "india":
                    indian_hubs = (
                        "bengaluru", "bangalore", "hyderabad", "pune", "mumbai",
                        "delhi", "noida", "gurgaon", "chennai",
                    )
                    if not any(hub in location_text for hub in indian_hubs):
                        continue
                else:
                    continue
            if not remote_ok and is_remote:
                continue

            posted_at = None
            updated_at = job.get("updated_at")
            if isinstance(updated_at, str) and updated_at:
                try:
                    posted_at = datetime.fromisoformat(
                        updated_at.replace("Z", "+00:00")
                    )
                except ValueError:
                    logger.debug("Ignoring invalid Greenhouse updated_at for board %s.", token)

            apply_url = job.get("absolute_url", "")
            if not isinstance(apply_url, str) or not is_http_url(apply_url):
                continue
            results.append(
                NormalizedOpportunity(
                    source="greenhouse",
                    external_id=f"gh_{token}_{job['id']}",
                    company_name=company_name,
                    company_website=company_website,
                    role_title=title,
                    location=job_location,
                    job_type="internship" if "intern" in title.casefold() else "full-time",
                    description=description[:2500],
                    apply_url=apply_url,
                    ats_platform="greenhouse",
                    posted_at=posted_at,
                )
            )
        return results

    async def search(
        self,
        client: httpx.AsyncClient,
        query: str,
        location: str,
        limit: int = 20,
        remote_ok: bool = True,
    ) -> list[NormalizedOpportunity]:
        keywords = [word.casefold() for word in query.split() if len(word) > 2]
        tasks = [
            self._fetch_board(
                client,
                token,
                company,
                website,
                keywords,
                location,
                remote_ok,
            )
            for token, company, website in self.boards
        ]
        outputs = await asyncio.gather(*tasks, return_exceptions=True)
        results: list[NormalizedOpportunity] = []
        failures = 0
        for board, output in zip(self.boards, outputs):
            if isinstance(output, Exception):
                failures += 1
                logger.warning(
                    "Greenhouse board %s could not be queried (%s).",
                    board[0],
                    type(output).__name__,
                )
                continue
            results.extend(output)
            if len(results) >= limit:
                break
        if self.boards and failures == len(outputs):
            raise ProviderUnavailable("All configured Greenhouse boards were unavailable.")
        return results[:limit]
