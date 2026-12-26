from typing import Literal

from pydantic import BaseModel, Field, field_validator

from ai_engine.schemas.discovery import CandidateProfile


class CompanyResearchInput(BaseModel):
    company_name: str = Field(min_length=1)
    company_website: str | None = None
    candidate_profile: CandidateProfile
    job_title: str = ""
    job_description: str = ""
    required_skills: list[str] = Field(default_factory=list)
    max_pages: int = Field(default=4, ge=1, le=8)

    @field_validator("company_name")
    @classmethod
    def _strip_company_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("company_name must not be empty.")
        return cleaned

    @field_validator("company_website")
    @classmethod
    def _normalize_website(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class ProductOrService(BaseModel):
    name: str
    description: str = ""
    source_url: str = ""


class PageEvidence(BaseModel):
    url: str
    page_type: Literal[
        "home",
        "about",
        "products",
        "careers",
        "engineering",
        "search_result",
        "job_description",
    ]
    title: str = ""
    snippet: str = ""


class ProjectAlignment(BaseModel):
    project: str
    matched_skills: list[str] = Field(default_factory=list)
    relevance_score: float = Field(default=0.0, ge=0.0, le=1.0)


class SkillMatchBreakdown(BaseModel):
    skill_overlap_score: float = Field(default=0.0, ge=0.0, le=100.0)
    project_alignment_score: float = Field(default=0.0, ge=0.0, le=100.0)
    experience_alignment_score: float = Field(default=0.0, ge=0.0, le=100.0)
    evidence_confidence: Literal["high", "medium", "low"] = "low"
    formula_note: str = (
        "65% required-skill overlap + 25% project alignment + 10% experience/role alignment."
    )


class SourceError(BaseModel):
    source: str
    target: str
    error: str


class ResearchMeta(BaseModel):
    sources_used: list[str] = Field(default_factory=list)
    pages_fetched: int = 0
    search_queries: list[str] = Field(default_factory=list)
    cache_hits: int = 0
    llm_synthesis_used: bool = False
    errors: list[SourceError] = Field(default_factory=list)


class CompanyResearchSummary(BaseModel):
    company: str
    required_skills: list[str] = Field(default_factory=list)
    candidate_match: int = Field(default=0, ge=0, le=100)
    matching_skills: list[str] = Field(default_factory=list)
    missing_skills: list[str] = Field(default_factory=list)
    reason: str = ""

    website: str = ""
    overview: str = ""
    products_and_services: list[ProductOrService] = Field(default_factory=list)
    tech_stack: list[str] = Field(default_factory=list)
    relevant_work: list[str] = Field(default_factory=list)
    project_alignments: list[ProjectAlignment] = Field(default_factory=list)
    score_breakdown: SkillMatchBreakdown = Field(default_factory=SkillMatchBreakdown)
    evidence: list[PageEvidence] = Field(default_factory=list)

    def to_compact_summary(self) -> dict:
        """Return the minimal 6-field CareerPilot research contract."""
        return {
            "company": self.company,
            "required_skills": self.required_skills,
            "candidate_match": self.candidate_match,
            "matching_skills": self.matching_skills,
            "missing_skills": self.missing_skills,
            "reason": self.reason,
        }


class CompanyResearchOutput(BaseModel):
    agent_name: str = "company_research"
    status: Literal["success", "partial_success", "failed"] = "success"
    meta: ResearchMeta
    research: CompanyResearchSummary
