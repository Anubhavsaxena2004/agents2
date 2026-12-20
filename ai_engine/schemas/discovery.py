from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class CandidateProfile(BaseModel):
    name: str = ""
    skills: list[str] = Field(default_factory=list)
    education: str = ""
    projects: list[str] = Field(default_factory=list)
    experience: list[str] = Field(default_factory=list)


class DiscoveryInput(BaseModel):
    candidate_profile: CandidateProfile
    preferred_roles: list[str] = Field(default_factory=list)
    location: str = "India"
    remote_ok: bool = True
    max_results: int = Field(default=25, ge=1, le=100)


class NormalizedOpportunity(BaseModel):
    fingerprint: str = ""
    source: Literal["adzuna", "jooble", "greenhouse", "lever"]
    external_id: str
    company_name: str
    company_website: str | None = None
    role_title: str
    location: str
    job_type: str = "unknown"
    description: str = ""
    requirements: list[str] = Field(default_factory=list)
    apply_url: str
    ats_platform: Literal["greenhouse", "lever", "external"] = "external"
    posted_at: datetime | None = None
    pre_filter_score: float = 0.0


class SourceError(BaseModel):
    source: str
    query: str
    error: str


class DiscoveryMeta(BaseModel):
    queries_executed: list[str] = Field(default_factory=list)
    sources_used: list[str] = Field(default_factory=list)
    raw_count: int = 0
    deduped_count: int = 0
    filtered_count: int = 0
    cache_hits: int = 0
    errors: list[SourceError] = Field(default_factory=list)


class DiscoveryOutput(BaseModel):
    agent_name: str = "opportunity_discovery"
    status: Literal["success", "partial_success", "failed"] = "success"
    meta: DiscoveryMeta
    opportunities: list[NormalizedOpportunity] = Field(default_factory=list)
