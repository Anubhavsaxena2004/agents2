import re

from ai_engine.schemas.discovery import CandidateProfile
from ai_engine.schemas.research import (
    CompanyResearchSummary,
    PageEvidence,
    ProductOrService,
    ProjectAlignment,
    SkillMatchBreakdown,
)
from ai_engine.services.discovery.filter import COMMON_TECH_SKILLS
from ai_engine.services.research.scraper import ScrapedPage
from ai_engine.services.research.search import SearchSnippet

CANONICAL_SKILL_NAMES: dict[str, str] = {
    "python": "Python",
    "django": "Django",
    "django rest framework": "Django REST Framework",
    "fastapi": "FastAPI",
    "flask": "Flask",
    "java": "Java",
    "spring boot": "Spring Boot",
    "c++": "C++",
    "javascript": "JavaScript",
    "typescript": "TypeScript",
    "react": "React",
    "next.js": "Next.js",
    "node.js": "Node.js",
    "sql": "SQL",
    "postgresql": "PostgreSQL",
    "mysql": "MySQL",
    "mongodb": "MongoDB",
    "redis": "Redis",
    "celery": "Celery",
    "docker": "Docker",
    "kubernetes": "Kubernetes",
    "aws": "AWS",
    "gcp": "GCP",
    "azure": "Azure",
    "linux": "Linux",
    "git": "Git",
    "graphql": "GraphQL",
    "rest": "REST",
    "tailwind": "Tailwind CSS",
    "pytorch": "PyTorch",
    "tensorflow": "TensorFlow",
    "scikit-learn": "scikit-learn",
    "pandas": "Pandas",
    "numpy": "NumPy",
    "langchain": "LangChain",
    "langgraph": "LangGraph",
    "pyspark": "PySpark",
    "kafka": "Kafka",
    "terraform": "Terraform",
    "elasticsearch": "Elasticsearch",
    "html": "HTML",
    "css": "CSS",
    "playwright": "Playwright",
    "beautifulsoup": "BeautifulSoup",
    "machine learning": "Machine Learning",
    "ci/cd": "CI/CD",
}

SKILL_ALIASES: dict[str, str] = {
    "drf": "django rest framework",
    "postgres": "postgresql",
    "reactjs": "react",
    "react.js": "react",
    "nextjs": "next.js",
    "nodejs": "node.js",
    "tailwind css": "tailwind",
    "tailwindcss": "tailwind",
    "k8s": "kubernetes",
    "rest api": "rest",
    "restful": "rest",
    "sklearn": "scikit-learn",
    "google cloud": "gcp",
    "amazon web services": "aws",
    "microsoft azure": "azure",
    "bs4": "beautifulsoup",
    "cicd": "ci/cd",
}

STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "has", "have",
    "in", "is", "it", "of", "on", "or", "that", "the", "this", "to", "with", "we",
    "our", "your", "their", "using", "build", "built", "based", "into", "more",
}

ENTRY_LEVEL_ROLE_TERMS = re.compile(
    r"\b(intern|internship|trainee|graduate|fresher|junior|jr|entry)\b",
    re.IGNORECASE,
)


def _display_skill(skill: str) -> str:
    cleaned = " ".join(skill.strip().split())
    if not cleaned:
        return ""
    lower = cleaned.casefold()
    canonical = SKILL_ALIASES.get(lower, lower)
    if canonical in CANONICAL_SKILL_NAMES:
        return CANONICAL_SKILL_NAMES[canonical]
    return cleaned


def _skill_key(skill: str) -> str:
    cleaned = " ".join(skill.strip().split()).casefold()
    return SKILL_ALIASES.get(cleaned, cleaned)


def _build_vocabulary(extra_skills: list[str]) -> dict[str, str]:
    vocab: dict[str, str] = {}
    for skill in COMMON_TECH_SKILLS:
        key = _skill_key(skill)
        vocab[key] = _display_skill(key)
    for key, display in CANONICAL_SKILL_NAMES.items():
        vocab[key] = display
    for alias, target in SKILL_ALIASES.items():
        vocab[alias] = CANONICAL_SKILL_NAMES.get(target, _display_skill(target))
    for skill in extra_skills:
        cleaned = skill.strip()
        if cleaned:
            vocab[cleaned.casefold()] = _display_skill(cleaned)
    return vocab


def extract_skills_from_text(
    text: str,
    extra_skills: list[str] | None = None,
) -> list[str]:
    if not text.strip():
        return []
    lower_text = text.casefold()
    vocab = _build_vocabulary(extra_skills or [])
    found: dict[str, str] = {}

    for term, display in vocab.items():
        pattern = rf"(?<![a-z0-9]){re.escape(term)}(?![a-z0-9])"
        if re.search(pattern, lower_text):
            canonical_key = _skill_key(display)
            found.setdefault(canonical_key, display)

    return sorted(found.values(), key=str.casefold)


def _tokenize_domain_terms(text: str) -> set[str]:
    tokens = re.findall(r"[a-z0-9]{4,}", text.casefold())
    return {token for token in tokens if token not in STOPWORDS}


def _dedupe_skills(skills: list[str]) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for skill in skills:
        display = _display_skill(skill)
        if not display:
            continue
        key = _skill_key(display)
        if key not in seen:
            seen.add(key)
            result.append(display)
    return result


def _merge_products(pages: list[ScrapedPage]) -> list[ProductOrService]:
    products: list[ProductOrService] = []
    seen: set[str] = set()
    for page in pages:
        for product in page.products:
            key = product.name.casefold()
            if key not in seen:
                seen.add(key)
                products.append(product)
            if len(products) >= 8:
                return products
    return products


def _merge_relevant_work(
    pages: list[ScrapedPage],
    snippets: list[SearchSnippet],
) -> list[str]:
    items: list[str] = []
    seen: set[str] = set()
    for page in pages:
        for sentence in page.relevant_work:
            key = sentence.casefold()
            if key not in seen:
                seen.add(key)
                items.append(sentence)
            if len(items) >= 6:
                return items
    for snippet in snippets:
        text = snippet.snippet.strip()
        if text and text.casefold() not in seen:
            seen.add(text.casefold())
            items.append(text[:220])
        if len(items) >= 6:
            return items
    return items


def _build_overview(
    company_name: str,
    pages: list[ScrapedPage],
    snippets: list[SearchSnippet],
    products: list[ProductOrService],
    tech_stack: list[str],
) -> str:
    for page in pages:
        if page.page_type == "home" and page.meta_description:
            return page.meta_description[:400]
    for page in pages:
        if page.page_type == "about" and page.meta_description:
            return page.meta_description[:400]
    if snippets:
        return snippets[0].snippet[:400]
    if products:
        names = ", ".join(product.name for product in products[:3])
        return f"{company_name} offers {names}."
    if tech_stack:
        return f"{company_name} references technologies including {', '.join(tech_stack[:5])}."
    return f"Limited public information was retrieved for {company_name}."


def _evaluate_projects(
    projects: list[str],
    required_skills: list[str],
    tech_stack: list[str],
    domain_terms: set[str],
) -> tuple[list[ProjectAlignment], float]:
    clean_projects = [project.strip() for project in projects if project.strip()]
    if not clean_projects:
        return [], 0.0

    target_skills = _dedupe_skills(required_skills or tech_stack)
    alignments: list[ProjectAlignment] = []
    total_relevance = 0.0

    for project in clean_projects:
        project_skills = extract_skills_from_text(project, extra_skills=target_skills)
        target_keys = {_skill_key(skill): skill for skill in target_skills}
        matched_skills = [
            target_keys[_skill_key(skill)]
            for skill in project_skills
            if _skill_key(skill) in target_keys
        ]
        project_terms = _tokenize_domain_terms(project)
        domain_overlap = len(project_terms.intersection(domain_terms))

        skill_ratio = (
            len(matched_skills) / max(len(target_skills), 1)
            if target_skills
            else 0.0
        )
        domain_ratio = min(domain_overlap / 3.0, 1.0) if domain_terms else 0.0
        relevance = round(min((0.75 * skill_ratio) + (0.25 * domain_ratio), 1.0), 2)
        total_relevance += relevance
        alignments.append(
            ProjectAlignment(
                project=project,
                matched_skills=matched_skills,
                relevance_score=relevance,
            )
        )

    alignments.sort(key=lambda item: item.relevance_score, reverse=True)
    # Use average of top 2 projects so one unrelated hobby project does not drag down relevant work.
    top_scores = [item.relevance_score for item in alignments[:2]]
    score = round((sum(top_scores) / len(top_scores)) * 100, 1)
    return alignments, score


def _evaluate_experience(
    experience: list[str],
    job_title: str,
    target_skills: list[str],
    domain_terms: set[str],
) -> float:
    clean_exp = [item.strip() for item in experience if item.strip()]
    if not clean_exp:
        if not job_title or ENTRY_LEVEL_ROLE_TERMS.search(job_title):
            return 50.0
        return 25.0

    combined = " ".join(clean_exp)
    exp_skills = {_skill_key(skill) for skill in extract_skills_from_text(combined, extra_skills=target_skills)}
    target_keys = {_skill_key(skill) for skill in target_skills}
    skill_ratio = len(exp_skills.intersection(target_keys)) / len(target_keys) if target_keys else 0.5
    domain_overlap = len(_tokenize_domain_terms(combined).intersection(domain_terms))
    domain_ratio = min(domain_overlap / 3.0, 1.0) if domain_terms else 0.5
    return round(min(((0.7 * skill_ratio) + (0.3 * domain_ratio)) * 100, 100.0), 1)


def _determine_confidence(
    pages: list[ScrapedPage],
    snippets: list[SearchSnippet],
    has_explicit_requirements: bool,
    required_skills: list[str],
) -> str:
    evidence_count = len(pages) + len(snippets)
    if evidence_count >= 2 and has_explicit_requirements and required_skills:
        return "high"
    if (evidence_count >= 1 or has_explicit_requirements) and required_skills:
        return "medium"
    return "low"


def _build_reason(
    company_name: str,
    matching_skills: list[str],
    missing_skills: list[str],
    required_skills: list[str],
    project_alignments: list[ProjectAlignment],
    confidence: str,
) -> str:
    if not required_skills:
        return (
            f"Insufficient skill evidence was found for {company_name}. "
            "Provide a job description or website URL with technical details for an accurate match."
        )

    parts: list[str] = []
    parts.append(
        f"Matched {len(matching_skills)} of {len(required_skills)} identified required skills"
        + (f" ({', '.join(matching_skills[:6])})." if matching_skills else ".")
    )
    if missing_skills:
        parts.append(f"Missing skills: {', '.join(missing_skills[:5])}.")
    relevant_projects = [item for item in project_alignments if item.matched_skills]
    if relevant_projects:
        top = relevant_projects[0]
        parts.append(
            f"Project evidence: '{top.project}' references {', '.join(top.matched_skills[:4])}."
        )
    elif project_alignments:
        parts.append(
            "Candidate projects did not include explicit skill keywords matching the company stack."
        )
    if confidence == "low":
        parts.append("Evidence confidence is low due to limited retrieved source text.")
    return " ".join(parts)


def analyze_company_research(
    *,
    company_name: str,
    website: str,
    candidate_profile: CandidateProfile,
    pages: list[ScrapedPage],
    snippets: list[SearchSnippet],
    job_title: str = "",
    job_description: str = "",
    explicit_required_skills: list[str] | None = None,
) -> CompanyResearchSummary:
    extra_vocab = list(candidate_profile.skills) + list(explicit_required_skills or [])

    website_text = " ".join(f"{page.title} {page.meta_description} {page.text}" for page in pages)
    search_text = " ".join(f"{item.title} {item.snippet}" for item in snippets)
    requirement_page_text = " ".join(
        f"{page.title} {page.text}"
        for page in pages
        if page.page_type in {"careers", "engineering"}
    )

    tech_stack = _dedupe_skills(
        extract_skills_from_text(
            " ".join((website_text, search_text, job_description)),
            extra_skills=extra_vocab,
        )
        + (explicit_required_skills or [])
    )

    jd_skills = extract_skills_from_text(
        f"{job_title} {job_description}",
        extra_skills=extra_vocab,
    )
    careers_skills = extract_skills_from_text(requirement_page_text, extra_skills=extra_vocab)
    explicit_clean = _dedupe_skills(explicit_required_skills or [])
    has_explicit_requirements = bool(explicit_clean or jd_skills or careers_skills)

    required_skills = _dedupe_skills(
        explicit_clean + jd_skills + careers_skills
        if has_explicit_requirements
        else tech_stack
    )

    candidate_skill_keys = {_skill_key(skill) for skill in candidate_profile.skills if skill.strip()}
    matching_skills = [
        skill for skill in required_skills if _skill_key(skill) in candidate_skill_keys
    ]
    missing_skills = [
        skill for skill in required_skills if _skill_key(skill) not in candidate_skill_keys
    ]

    products = _merge_products(pages)
    relevant_work = _merge_relevant_work(pages, snippets)
    overview = _build_overview(company_name, pages, snippets, products, tech_stack)

    domain_terms = _tokenize_domain_terms(
        " ".join(
            [
                overview,
                " ".join(product.name + " " + product.description for product in products),
                " ".join(relevant_work),
                job_title,
            ]
        )
    )

    project_alignments, project_score = _evaluate_projects(
        candidate_profile.projects,
        required_skills=required_skills,
        tech_stack=tech_stack,
        domain_terms=domain_terms,
    )
    experience_score = _evaluate_experience(
        candidate_profile.experience,
        job_title=job_title,
        target_skills=required_skills or tech_stack,
        domain_terms=domain_terms,
    )

    if required_skills:
        skill_overlap_score = round((len(matching_skills) / len(required_skills)) * 100, 1)
        raw_match = (
            (0.65 * skill_overlap_score)
            + (0.25 * project_score)
            + (0.10 * experience_score)
        )
        candidate_match = int(round(min(max(raw_match, 0.0), 100.0)))
    else:
        skill_overlap_score = 0.0
        candidate_match = 0

    confidence = _determine_confidence(
        pages=pages,
        snippets=snippets,
        has_explicit_requirements=has_explicit_requirements,
        required_skills=required_skills,
    )
    if confidence == "low" and required_skills:
        candidate_match = min(candidate_match, 65)

    evidence: list[PageEvidence] = [page.to_evidence() for page in pages]
    if job_description.strip():
        evidence.append(
            PageEvidence(
                url=website or "",
                page_type="job_description",
                title=job_title or "Provided job description",
                snippet=job_description.strip()[:320],
            )
        )
    for snippet in snippets:
        evidence.append(
            PageEvidence(
                url=snippet.url,
                page_type="search_result",
                title=snippet.title,
                snippet=snippet.snippet[:320],
            )
        )

    reason = _build_reason(
        company_name=company_name,
        matching_skills=matching_skills,
        missing_skills=missing_skills,
        required_skills=required_skills,
        project_alignments=project_alignments,
        confidence=confidence,
    )

    return CompanyResearchSummary(
        company=company_name,
        required_skills=required_skills,
        candidate_match=candidate_match,
        matching_skills=matching_skills,
        missing_skills=missing_skills,
        reason=reason,
        website=website,
        overview=overview,
        products_and_services=products,
        tech_stack=tech_stack,
        relevant_work=relevant_work,
        project_alignments=project_alignments,
        score_breakdown=SkillMatchBreakdown(
            skill_overlap_score=skill_overlap_score,
            project_alignment_score=project_score,
            experience_alignment_score=experience_score,
            evidence_confidence=confidence,
        ),
        evidence=evidence,
    )
