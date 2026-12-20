import json
import os
import re

import httpx

from ai_engine.schemas.profile import ExtractedCandidateProfile

PROFILE_EXTRACTION_PROMPT = """You are the CareerPilot Candidate Profile Agent.
Extract structured candidate information strictly from the resume text provided.
Return ONLY a valid JSON object matching this schema:
{
  "name": "string",
  "email": "string",
  "phone": "string",
  "headline": "short 1-line career summary (max 160 chars)",
  "location": "city or country if mentioned, else empty string",
  "preferred_roles": ["up to 3 suitable target roles"],
  "skills": ["technical and domain skills mentioned"],
  "education": "concise education summary",
  "projects": ["concise project titles or 1-line descriptions"],
  "experience": ["concise work or internship entries; empty list if none"]
}
Do not invent credentials, employers, or skills not supported by the resume text."""


def _strip_json_fences(raw: str) -> str:
    cleaned = raw.strip()
    match = re.search(r"```(?:json)?\s*(\{.*\})\s*```", cleaned, re.DOTALL)
    if match:
        return match.group(1)
    return cleaned


def _parse_profile_json(raw: str) -> ExtractedCandidateProfile:
    payload = json.loads(_strip_json_fences(raw))
    if not isinstance(payload, dict):
        raise ValueError("LLM response must be a JSON object.")
    return ExtractedCandidateProfile.model_validate(payload)


class LLMExtractionError(Exception):
    """Raised when a configured LLM provider fails to return a valid profile."""


class GeminiProfileExtractor:
    provider_name = "gemini"

    def __init__(self, api_key: str | None = None, model: str | None = None):
        self.api_key = (api_key if api_key is not None else os.getenv("GEMINI_API_KEY", "")).strip()
        self.model = (model if model is not None else os.getenv("GEMINI_MODEL", "gemini-2.5-flash")).strip()

    def is_configured(self) -> bool:
        return bool(self.api_key)

    async def extract(self, client: httpx.AsyncClient, resume_text: str) -> ExtractedCandidateProfile:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent"
        response = await client.post(
            url,
            headers={"x-goog-api-key": self.api_key},
            json={
                "contents": [
                    {
                        "parts": [
                            {"text": f"{PROFILE_EXTRACTION_PROMPT}\n\nRESUME TEXT:\n{resume_text}"}
                        ]
                    }
                ],
                "generationConfig": {
                    "temperature": 0.1,
                    "responseMimeType": "application/json",
                },
            },
        )
        response.raise_for_status()
        data = response.json()
        try:
            text = data["candidates"][0]["content"]["parts"][0]["text"]
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMExtractionError("Gemini returned an unexpected payload.") from exc
        try:
            return _parse_profile_json(text)
        except (json.JSONDecodeError, ValueError) as exc:
            raise LLMExtractionError("Gemini returned invalid JSON.") from exc


class OpenAIProfileExtractor:
    provider_name = "openai"

    def __init__(self, api_key: str | None = None, model: str | None = None):
        self.api_key = (api_key if api_key is not None else os.getenv("OPENAI_API_KEY", "")).strip()
        self.model = (model if model is not None else os.getenv("OPENAI_MODEL", "gpt-4o-mini")).strip()

    def is_configured(self) -> bool:
        return bool(self.api_key)

    async def extract(self, client: httpx.AsyncClient, resume_text: str) -> ExtractedCandidateProfile:
        response = await client.post(
            "https://api.openai.com/v1/chat/completions",
            headers={"Authorization": f"Bearer {self.api_key}"},
            json={
                "model": self.model,
                "temperature": 0.1,
                "response_format": {"type": "json_object"},
                "messages": [
                    {"role": "system", "content": PROFILE_EXTRACTION_PROMPT},
                    {"role": "user", "content": resume_text},
                ],
            },
        )
        response.raise_for_status()
        data = response.json()
        try:
            text = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMExtractionError("OpenAI returned an unexpected payload.") from exc
        try:
            return _parse_profile_json(text)
        except (json.JSONDecodeError, ValueError) as exc:
            raise LLMExtractionError("OpenAI returned invalid JSON.") from exc
