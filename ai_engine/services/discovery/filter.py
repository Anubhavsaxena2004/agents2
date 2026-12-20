import re

from ai_engine.schemas.discovery import CandidateProfile, NormalizedOpportunity

SENIOR_TERMS = re.compile(
    r"\b(staff|principal|director|vp|vice president|head of|lead|architect|manager)\b",
    re.IGNORECASE,
)
YEARS_EXP = re.compile(r"\b([5-9]|1\d)\+?\s*(years|yrs)\b", re.IGNORECASE)

COMMON_TECH_SKILLS = [
    "python", "django", "fastapi", "flask", "java", "spring boot", "c++",
    "javascript", "typescript", "react", "next.js", "node.js", "sql",
    "postgresql", "mysql", "mongodb", "redis", "docker", "kubernetes",
    "aws", "gcp", "azure", "linux", "git", "graphql", "rest", "tailwind",
    "pytorch", "tensorflow", "langchain", "langgraph", "pyspark",
]


def extract_requirements(text: str, extra_skills: list[str]) -> list[str]:
    vocabulary = set(COMMON_TECH_SKILLS)
    vocabulary.update(skill.strip().casefold() for skill in extra_skills if skill.strip())
    return [
        skill
        for skill in sorted(vocabulary)
        if re.search(rf"(?<![a-z0-9]){re.escape(skill)}(?![a-z0-9])", text.casefold())
    ]


def filter_and_rank(
    opportunities: list[NormalizedOpportunity],
    profile: CandidateProfile,
    preferred_roles: list[str],
    max_results: int,
    remote_ok: bool = True,
) -> list[NormalizedOpportunity]:
    is_entry_level = not profile.experience
    candidate_skills = {skill.strip().casefold() for skill in profile.skills if skill.strip()}
    role_tokens = {
        token.casefold()
        for role in preferred_roles
        for token in role.split()
        if len(token) > 2
    }

    ranked: list[NormalizedOpportunity] = []
    for opportunity in opportunities:
        title = opportunity.role_title
        description = opportunity.description
        if is_entry_level and (
            SENIOR_TERMS.search(title) or YEARS_EXP.search(description)
        ):
            continue
        if not remote_ok and "remote" in opportunity.location.casefold():
            continue

        requirements = extract_requirements(
            f"{title} {description}",
            profile.skills,
        )
        opportunity.requirements = requirements
        skill_hits = len(candidate_skills.intersection(requirements))
        skill_score = min(skill_hits / max(len(candidate_skills), 1), 1.0)
        title_lower = title.casefold()
        role_hits = sum(1 for token in role_tokens if token in title_lower)
        role_score = (
            min(role_hits / len(role_tokens), 1.0)
            if role_tokens
            else 0.5
        )
        ats_bonus = 0.1 if opportunity.ats_platform in {"greenhouse", "lever"} else 0.0
        opportunity.pre_filter_score = round(
            min((0.6 * skill_score) + (0.3 * role_score) + ats_bonus, 1.0),
            2,
        )
        ranked.append(opportunity)

    ranked.sort(key=lambda opportunity: opportunity.pre_filter_score, reverse=True)
    return ranked[:max_results]
