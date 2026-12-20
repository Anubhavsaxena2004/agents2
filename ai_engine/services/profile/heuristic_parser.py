import re

from ai_engine.schemas.profile import ExtractedCandidateProfile
from ai_engine.services.discovery.filter import COMMON_TECH_SKILLS

EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
PHONE_RE = re.compile(r"(?:\+?\d[\d\s().-]{7,}\d)")
URL_RE = re.compile(r"https?://\S+|www\.\S+", re.IGNORECASE)

EXTRA_SKILL_CANONICAL = {
    "c#": "C#",
    "c++": "C++",
    "fastapi": "FastAPI",
    "graphql": "GraphQL",
    "html": "HTML",
    "css": "CSS",
    "tailwind": "Tailwind CSS",
    "tailwind css": "Tailwind CSS",
    "next.js": "Next.js",
    "node.js": "Node.js",
    "postgresql": "PostgreSQL",
    "mysql": "MySQL",
    "mongodb": "MongoDB",
    "pyspark": "PySpark",
    "pytorch": "PyTorch",
    "tensorflow": "TensorFlow",
    "langchain": "LangChain",
    "langgraph": "LangGraph",
    "rest": "REST",
    "sql": "SQL",
    "aws": "AWS",
    "gcp": "GCP",
    "git": "Git",
    "github": "GitHub",
    "pandas": "Pandas",
    "numpy": "NumPy",
    "scikit-learn": "Scikit-learn",
    "machine learning": "Machine Learning",
    "deep learning": "Deep Learning",
    "data structures": "Data Structures",
    "algorithms": "Algorithms",
}

SECTION_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("education", re.compile(r"^(?:education|academic background|academics)\b[:\-]*$", re.I)),
    ("skills", re.compile(r"^(?:technical\s+)?skills(?:\s*&\s*tools)?\b[:\-]*$", re.I)),
    ("projects", re.compile(r"^(?:key\s+|personal\s+|academic\s+)?projects?\b[:\-]*$", re.I)),
    (
        "experience",
        re.compile(
            r"^(?:work\s+experience|professional\s+experience|experience|internships?)\b[:\-]*$",
            re.I,
        ),
    ),
    (
        "summary",
        re.compile(r"^(?:summary|profile|objective|career objective|about me)\b[:\-]*$", re.I),
    ),
]

ROLE_HINTS = [
    "Backend Engineer",
    "Full Stack Developer",
    "Frontend Developer",
    "Software Engineer",
    "Data Scientist",
    "Machine Learning Engineer",
    "AI/ML Engineer",
    "Python Developer",
    "Django Developer",
    "Product Designer",
    "UX Designer",
    "DevOps Engineer",
]


def _display_skill(skill: str) -> str:
    lowered = skill.casefold()
    if lowered in EXTRA_SKILL_CANONICAL:
        return EXTRA_SKILL_CANONICAL[lowered]
    return skill.title() if skill.islower() else skill


def _split_sections(text: str) -> dict[str, list[str]]:
    sections: dict[str, list[str]] = {"header": []}
    current = "header"
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        matched_section = None
        for name, pattern in SECTION_PATTERNS:
            if pattern.match(line):
                matched_section = name
                break
        if matched_section:
            current = matched_section
            sections.setdefault(current, [])
            continue
        sections.setdefault(current, []).append(line)
    return sections


def _extract_name(header_lines: list[str], email: str) -> str:
    for line in header_lines[:4]:
        cleaned = URL_RE.sub("", EMAIL_RE.sub("", PHONE_RE.sub("", line))).strip(" |•·,-")
        if not cleaned or "@" in cleaned:
            continue
        words = cleaned.split()
        if 1 <= len(words) <= 4 and all(any(ch.isalpha() for ch in w) for w in words):
            return cleaned
    if email:
        local = email.split("@", 1)[0]
        return " ".join(part.capitalize() for part in re.split(r"[._-]+", local) if part)
    return ""


def _extract_skills(text: str, skill_lines: list[str]) -> list[str]:
    found: list[str] = []
    seen: set[str] = set()
    vocabulary = set(COMMON_TECH_SKILLS) | set(EXTRA_SKILL_CANONICAL.keys())
    searchable = text.casefold()

    for skill in sorted(vocabulary):
        if re.search(rf"(?<![a-z0-9]){re.escape(skill)}(?![a-z0-9])", searchable):
            display = _display_skill(skill)
            key = display.casefold()
            if key not in seen:
                seen.add(key)
                found.append(display)

    for line in skill_lines:
        stripped = re.sub(r"^[•\-*]\s*", "", line)
        if ":" in stripped:
            _, stripped = stripped.split(":", 1)
        for token in re.split(r"[,|;/]+", stripped):
            item = token.strip()
            if 1 < len(item) <= 32 and item.casefold() not in seen:
                seen.add(item.casefold())
                found.append(_display_skill(item) if item.islower() else item)

    return found[:25]


def _extract_bullets_or_lines(lines: list[str], limit: int = 8) -> list[str]:
    items: list[str] = []
    for line in lines:
        cleaned = re.sub(r"^[•\-*▪]+\s*", "", line).strip()
        if len(cleaned) >= 3:
            items.append(cleaned)
        if len(items) >= limit:
            break
    return items


def _infer_roles(text: str, skills: list[str]) -> list[str]:
    lowered = text.casefold()
    roles = [role for role in ROLE_HINTS if role.casefold() in lowered]
    if roles:
        return roles[:3]
    skill_set = {s.casefold() for s in skills}
    inferred: list[str] = []
    if {"python", "django"} & skill_set:
        inferred.append("Backend Engineer")
    if {"react", "typescript", "javascript"} & skill_set:
        inferred.append("Frontend Developer")
    if {"pytorch", "tensorflow", "langchain", "langgraph"} & skill_set:
        inferred.append("AI/ML Engineer")
    if not inferred and skills:
        inferred.append("Software Engineer")
    return inferred[:3]


def heuristic_extract_profile(text: str) -> ExtractedCandidateProfile:
    """Deterministically extract structured candidate profile fields from resume text."""
    sections = _split_sections(text)
    email_match = EMAIL_RE.search(text)
    phone_match = PHONE_RE.search(text)
    email = email_match.group(0) if email_match else ""
    phone = phone_match.group(0).strip() if phone_match else ""

    name = _extract_name(sections.get("header", []), email)
    skills = _extract_skills(text, sections.get("skills", []))
    education_lines = _extract_bullets_or_lines(sections.get("education", []), limit=4)
    projects = _extract_bullets_or_lines(sections.get("projects", []), limit=6)
    experience = _extract_bullets_or_lines(sections.get("experience", []), limit=6)
    summary_lines = sections.get("summary", [])
    preferred_roles = _infer_roles(text, skills)

    headline = ""
    if summary_lines:
        headline = summary_lines[0][:180]
    elif preferred_roles:
        headline = f"Aspiring {preferred_roles[0]}"

    return ExtractedCandidateProfile(
        name=name,
        email=email,
        phone=phone,
        headline=headline,
        preferred_roles=preferred_roles,
        skills=skills,
        education=" | ".join(education_lines),
        projects=projects,
        experience=experience,
    )
