import logging
from typing import Protocol

import httpx

from ai_engine.schemas.profile import (
    ExtractedCandidateProfile,
    ProfileInput,
    ProfileMeta,
    ProfileOutput,
)
from ai_engine.services.profile.heuristic_parser import heuristic_extract_profile
from ai_engine.services.profile.llm_parser import (
    GeminiProfileExtractor,
    LLMExtractionError,
    OpenAIProfileExtractor,
)
from ai_engine.services.profile.pdf_extractor import (
    PDFExtractionError,
    extract_text_from_pdf,
)

logger = logging.getLogger(__name__)


class ProfileExtractorProtocol(Protocol):
    provider_name: str

    def is_configured(self) -> bool: ...

    async def extract(
        self, client: httpx.AsyncClient, resume_text: str
    ) -> ExtractedCandidateProfile: ...


def _merge_with_heuristic(
    primary: ExtractedCandidateProfile,
    fallback: ExtractedCandidateProfile,
) -> ExtractedCandidateProfile:
    """Fill any blank LLM fields from the deterministic heuristic parser."""
    return ExtractedCandidateProfile(
        name=primary.name or fallback.name,
        email=primary.email or fallback.email,
        phone=primary.phone or fallback.phone,
        headline=primary.headline or fallback.headline,
        location=primary.location or fallback.location,
        preferred_roles=primary.preferred_roles or fallback.preferred_roles,
        skills=primary.skills or fallback.skills,
        education=primary.education or fallback.education,
        projects=primary.projects or fallback.projects,
        experience=primary.experience or fallback.experience,
    )


async def run_profile_extraction(
    request: ProfileInput,
    extractors: list[ProfileExtractorProtocol] | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> ProfileOutput:
    """Extract text from a resume PDF and return a structured candidate profile."""
    warnings: list[str] = []
    page_count = 0

    if request.raw_text.strip():
        extracted_text = request.raw_text.strip()
    else:
        try:
            extracted_text, page_count = extract_text_from_pdf(
                pdf_bytes=request.pdf_bytes,
                file_path=request.file_path,
            )
        except PDFExtractionError as exc:
            return ProfileOutput(
                status="failed",
                extracted_text="",
                profile=ExtractedCandidateProfile(),
                meta=ProfileMeta(
                    extraction_method="heuristic",
                    page_count=0,
                    char_count=0,
                    warnings=[str(exc)],
                ),
            )

    heuristic_profile = heuristic_extract_profile(extracted_text)
    configured_extractors = (
        extractors
        if extractors is not None
        else [GeminiProfileExtractor(), OpenAIProfileExtractor()]
    )
    active_extractor = next(
        (extractor for extractor in configured_extractors if extractor.is_configured()),
        None,
    )

    if active_extractor is None:
        return ProfileOutput(
            status="success",
            extracted_text=extracted_text,
            profile=heuristic_profile,
            meta=ProfileMeta(
                extraction_method="heuristic",
                page_count=page_count,
                char_count=len(extracted_text),
                warnings=warnings,
            ),
        )

    timeout = httpx.Timeout(20.0, connect=5.0)
    try:
        async with httpx.AsyncClient(timeout=timeout, transport=transport) as client:
            llm_profile = await active_extractor.extract(client, extracted_text)
        merged = _merge_with_heuristic(llm_profile, heuristic_profile)
        return ProfileOutput(
            status="success",
            extracted_text=extracted_text,
            profile=merged,
            meta=ProfileMeta(
                extraction_method=active_extractor.provider_name,
                page_count=page_count,
                char_count=len(extracted_text),
                warnings=warnings,
            ),
        )
    except (httpx.HTTPError, LLMExtractionError, ValueError) as exc:
        logger.warning(
            "Profile LLM extractor %s failed (%s); falling back to heuristic parser.",
            active_extractor.provider_name,
            type(exc).__name__,
        )
        warnings.append(
            f"LLM extraction unavailable ({type(exc).__name__}); used built-in parser."
        )
        return ProfileOutput(
            status="partial_success",
            extracted_text=extracted_text,
            profile=heuristic_profile,
            meta=ProfileMeta(
                extraction_method="heuristic",
                page_count=page_count,
                char_count=len(extracted_text),
                warnings=warnings,
            ),
        )


async def profile_node(state: dict) -> dict:
    """Run candidate profile extraction as a LangGraph-compatible node."""
    request = ProfileInput.model_validate(state)
    result = await run_profile_extraction(request)
    return {
        "candidate_profile": result.profile.model_dump(mode="json"),
        "extracted_resume_text": result.extracted_text,
        "profile_meta": result.meta.model_dump(mode="json"),
        "profile_status": result.status,
    }
