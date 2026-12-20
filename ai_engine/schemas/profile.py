from typing import Literal

from pydantic import BaseModel, Field, model_validator


class ExtractedCandidateProfile(BaseModel):
    """Structured candidate profile fields extracted from a resume."""

    name: str = ""
    email: str = ""
    phone: str = ""
    headline: str = ""
    location: str = ""
    preferred_roles: list[str] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)
    education: str = ""
    projects: list[str] = Field(default_factory=list)
    experience: list[str] = Field(default_factory=list)


class ProfileInput(BaseModel):
    """Input payload for the Candidate Profile Agent."""

    pdf_bytes: bytes | None = None
    file_path: str = ""
    raw_text: str = ""
    filename: str = "resume.pdf"

    @model_validator(mode="after")
    def validate_source_present(self) -> "ProfileInput":
        if not self.pdf_bytes and not self.file_path.strip() and not self.raw_text.strip():
            raise ValueError("Provide pdf_bytes, file_path, or raw_text for profile extraction.")
        return self


class ProfileMeta(BaseModel):
    """Execution metadata returned alongside extracted profile data."""

    extraction_method: Literal["gemini", "openai", "heuristic"] = "heuristic"
    page_count: int = 0
    char_count: int = 0
    warnings: list[str] = Field(default_factory=list)


class ProfileOutput(BaseModel):
    """Standardized output contract from the Candidate Profile Agent."""

    agent_name: str = "candidate_profile"
    status: Literal["success", "partial_success", "failed"] = "success"
    extracted_text: str = ""
    profile: ExtractedCandidateProfile = Field(default_factory=ExtractedCandidateProfile)
    meta: ProfileMeta = Field(default_factory=ProfileMeta)
