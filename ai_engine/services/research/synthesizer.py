import json
import logging
import os

import httpx

from ai_engine.schemas.research import CompanyResearchSummary

logger = logging.getLogger(__name__)


class GeminiSynthesizer:
    """Optional lightweight Gemini summary refiner using plain httpx."""

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
    ):
        raw_key = api_key if api_key is not None else os.getenv("GEMINI_API_KEY", "")
        self.api_key = raw_key.strip()
        self.model = (model or os.getenv("GEMINI_MODEL", "gemini-2.5-flash")).strip()

    def is_configured(self) -> bool:
        return bool(self.api_key)

    async def refine(
        self,
        client: httpx.AsyncClient,
        summary: CompanyResearchSummary,
    ) -> tuple[str | None, str | None]:
        """Return optional (overview, reason) grounded strictly in extracted JSON evidence."""
        if not self.is_configured():
            return None, None

        compact_context = {
            "company": summary.company,
            "overview": summary.overview,
            "products": [item.name for item in summary.products_and_services[:5]],
            "tech_stack": summary.tech_stack[:12],
            "required_skills": summary.required_skills[:12],
            "matching_skills": summary.matching_skills[:12],
            "missing_skills": summary.missing_skills[:12],
            "candidate_match": summary.candidate_match,
            "relevant_projects": [
                {"project": item.project, "matched_skills": item.matched_skills}
                for item in summary.project_alignments[:3]
            ],
            "evidence_confidence": summary.score_breakdown.evidence_confidence,
        }
        prompt = (
            "Write a concise, factual JSON object with exactly two string keys: "
            "'overview' (1-2 sentences describing the company's products/work) and "
            "'reason' (1-2 sentences explaining the candidate match score strictly from "
            "the provided evidence without inventing skills or changing facts).\n"
            f"DATA:\n{json.dumps(compact_context)}"
        )
        endpoint = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{self.model}:generateContent"
        )
        response = await client.post(
            endpoint,
            headers={"x-goog-api-key": self.api_key},
            json={
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {
                    "temperature": 0.2,
                    "responseMimeType": "application/json",
                },
            },
        )
        response.raise_for_status()
        payload = response.json()
        candidates = payload.get("candidates") if isinstance(payload, dict) else None
        if not isinstance(candidates, list) or not candidates:
            return None, None
        content = candidates[0].get("content", {})
        parts = content.get("parts", [])
        if not isinstance(parts, list) or not parts:
            return None, None
        raw_text = parts[0].get("text", "")
        parsed = json.loads(raw_text)
        if not isinstance(parsed, dict):
            return None, None
        overview = parsed.get("overview")
        reason = parsed.get("reason")
        clean_overview = overview.strip()[:500] if isinstance(overview, str) and overview.strip() else None
        clean_reason = reason.strip()[:500] if isinstance(reason, str) and reason.strip() else None
        return clean_overview, clean_reason
