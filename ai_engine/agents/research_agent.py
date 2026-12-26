import logging
from dataclasses import asdict

import httpx

from ai_engine.schemas.research import (
    CompanyResearchInput,
    CompanyResearchOutput,
    ResearchMeta,
    SourceError,
)
from ai_engine.services.research.analyzer import analyze_company_research
from ai_engine.services.research.cache import ResearchCache
from ai_engine.services.research.scraper import (
    ScrapedPage,
    fetch_company_pages,
    normalize_website_url,
)
from ai_engine.services.research.search import (
    BaseSearchProvider,
    BraveSearchProvider,
    SearchSnippet,
    TavilySearchProvider,
    search_with_fallback,
)
from ai_engine.services.research.synthesizer import GeminiSynthesizer

logger = logging.getLogger(__name__)


def _build_search_query(request: CompanyResearchInput) -> str:
    parts = [request.company_name, "products technology stack engineering"]
    if request.job_title.strip():
        parts.append(request.job_title.strip())
    return " ".join(parts)


async def run_research(
    request: CompanyResearchInput,
    *,
    search_providers: list[BaseSearchProvider] | None = None,
    synthesizer: GeminiSynthesizer | None = None,
    client: httpx.AsyncClient | None = None,
    enforce_public_dns: bool = True,
) -> CompanyResearchOutput:
    """Research a company and generate an evidence-based candidate match summary."""
    providers = (
        search_providers
        if search_providers is not None
        else [BraveSearchProvider(), TavilySearchProvider()]
    )
    active_synthesizer = synthesizer if synthesizer is not None else GeminiSynthesizer()
    cache = ResearchCache()
    errors: list[SourceError] = []
    sources_used: list[str] = []
    search_queries: list[str] = []
    cache_hits = 0

    normalized_website = ""
    if request.company_website:
        try:
            normalized_website = normalize_website_url(request.company_website)
        except ValueError:
            errors.append(
                SourceError(
                    source="website",
                    target=request.company_website,
                    error="Invalid website URL. Provide an http or https address.",
                )
            )

    pages: list[ScrapedPage] = []
    snippets: list[SearchSnippet] = []

    async def execute(http_client: httpx.AsyncClient) -> None:
        nonlocal cache_hits, normalized_website

        if normalized_website:
            page_cache_key = cache.make_key(
                "website",
                request.company_name,
                normalized_website,
                f"max_pages={request.max_pages}",
            )
            cached_pages = await cache.get(page_cache_key)
            if cached_pages is not None:
                cache_hits += 1
                pages.extend(ScrapedPage.from_cache_dict(item) for item in cached_pages)
                sources_used.append("website")
            else:
                try:
                    fetched_pages = await fetch_company_pages(
                        http_client,
                        normalized_website,
                        max_pages=request.max_pages,
                        enforce_public_dns=enforce_public_dns,
                    )
                except (httpx.HTTPError, ValueError) as exc:
                    logger.warning(
                        "Website research failed for %s (%s).",
                        request.company_name,
                        type(exc).__name__,
                    )
                    errors.append(
                        SourceError(
                            source="website",
                            target=normalized_website,
                            error=f"Website fetch failed ({type(exc).__name__}).",
                        )
                    )
                else:
                    pages.extend(fetched_pages)
                    sources_used.append("website")
                    await cache.set(
                        page_cache_key,
                        [page.to_cache_dict() for page in fetched_pages],
                    )

        active_providers = [provider for provider in providers if provider.is_configured()]
        if active_providers:
            query = _build_search_query(request)
            search_queries.append(query)
            search_cache_key = cache.make_key(
                "search",
                request.company_name,
                normalized_website,
                query,
            )
            cached_search = await cache.get(search_cache_key)
            if cached_search is not None:
                cache_hits += 1
                cached_items = cached_search.get("snippets", [])
                used_provider = cached_search.get("provider")
                snippets.extend(SearchSnippet(**item) for item in cached_items)
                if isinstance(used_provider, str) and used_provider:
                    sources_used.append(used_provider)
            else:
                found_snippets, used_provider, search_failures = await search_with_fallback(
                    http_client,
                    active_providers,
                    query=query,
                    limit=5,
                )
                for provider_name, message in search_failures:
                    errors.append(
                        SourceError(
                            source=provider_name,
                            target=query,
                            error=message,
                        )
                    )
                if found_snippets and used_provider:
                    snippets.extend(found_snippets)
                    sources_used.append(used_provider)
                    await cache.set(
                        search_cache_key,
                        {
                            "provider": used_provider,
                            "snippets": [asdict(item) for item in found_snippets],
                        },
                    )

            if not normalized_website and snippets:
                normalized_website = snippets[0].url

    if client is not None:
        await execute(client)
    else:
        timeout = httpx.Timeout(12.0, connect=5.0)
        limits = httpx.Limits(max_connections=8, max_keepalive_connections=4)
        async with httpx.AsyncClient(
            follow_redirects=False,
            timeout=timeout,
            limits=limits,
        ) as owned_client:
            await execute(owned_client)

    summary = analyze_company_research(
        company_name=request.company_name,
        website=normalized_website,
        candidate_profile=request.candidate_profile,
        pages=pages,
        snippets=snippets,
        job_title=request.job_title,
        job_description=request.job_description,
        explicit_required_skills=request.required_skills,
    )

    llm_synthesis_used = False
    if active_synthesizer.is_configured() and (pages or snippets or request.job_description.strip()):
        try:
            if client is not None:
                refined_overview, refined_reason = await active_synthesizer.refine(client, summary)
            else:
                async with httpx.AsyncClient(timeout=httpx.Timeout(15.0, connect=5.0)) as synth_client:
                    refined_overview, refined_reason = await active_synthesizer.refine(synth_client, summary)
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
            logger.warning(
                "Optional Gemini synthesis failed for %s (%s).",
                request.company_name,
                type(exc).__name__,
            )
            errors.append(
                SourceError(
                    source="gemini",
                    target=request.company_name,
                    error=f"Summary refinement failed ({type(exc).__name__}).",
                )
            )
        else:
            if refined_overview:
                summary.overview = refined_overview
            if refined_reason:
                summary.reason = refined_reason
            llm_synthesis_used = bool(refined_overview or refined_reason)

    has_any_evidence = bool(
        pages
        or snippets
        or request.job_description.strip()
        or request.required_skills
    )
    if not has_any_evidence and errors:
        status = "failed"
    elif errors:
        status = "partial_success"
    else:
        status = "success"

    return CompanyResearchOutput(
        status=status,
        meta=ResearchMeta(
            sources_used=list(dict.fromkeys(sources_used)),
            pages_fetched=len(pages),
            search_queries=search_queries,
            cache_hits=cache_hits,
            llm_synthesis_used=llm_synthesis_used,
            errors=errors,
        ),
        research=summary,
    )


async def research_node(state: dict) -> dict:
    """Run company research as a LangGraph-compatible node."""
    request = CompanyResearchInput.model_validate(state)
    result = await run_research(request)
    return {
        "company_research": result.research.model_dump(mode="json"),
        "research_meta": result.meta.model_dump(mode="json"),
        "research_status": result.status,
    }
