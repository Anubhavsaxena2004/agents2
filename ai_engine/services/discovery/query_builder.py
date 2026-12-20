from ai_engine.schemas.discovery import DiscoveryInput


def build_search_queries(request: DiscoveryInput, max_queries: int = 3) -> list[str]:
    if max_queries < 1:
        raise ValueError("max_queries must be at least one.")

    queries: list[str] = []
    seen: set[str] = set()
    skills = [skill.strip() for skill in request.candidate_profile.skills if skill.strip()]
    top_skill = skills[0] if skills else ""

    for role in request.preferred_roles:
        clean_role = role.strip()
        if not clean_role:
            continue
        role_key = clean_role.casefold()
        if role_key not in seen:
            seen.add(role_key)
            queries.append(clean_role)

        if top_skill and top_skill.casefold() not in role_key and len(queries) < max_queries:
            combined = f"{top_skill} {clean_role}"
            combined_key = combined.casefold()
            if combined_key not in seen:
                seen.add(combined_key)
                queries.append(combined)
        if len(queries) >= max_queries:
            break

    if not queries and skills:
        suffix = "Intern" if not request.candidate_profile.experience else "Developer"
        queries = [f"{skill} {suffix}" for skill in skills[:max_queries]]

    return queries[:max_queries] or ["Software Engineer Intern"]
