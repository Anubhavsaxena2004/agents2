import asyncio
import json

import httpx
from django.test import SimpleTestCase

from ai_engine.agents.research_agent import research_node, run_research
from ai_engine.schemas.discovery import CandidateProfile
from ai_engine.schemas.research import CompanyResearchInput
from ai_engine.services.research.analyzer import (
    analyze_company_research,
    extract_skills_from_text,
)
from ai_engine.services.research.cache import ResearchCache
from ai_engine.services.research.scraper import (
    ScrapedPage,
    fetch_company_pages,
    parse_html_page,
    validate_public_url,
)
from ai_engine.services.research.search import (
    BaseSearchProvider,
    BraveSearchProvider,
    SearchSnippet,
    TavilySearchProvider,
    search_with_fallback,
)
from ai_engine.services.research.synthesizer import GeminiSynthesizer

HOME_HTML = """
<html>
  <head>
    <title>ABC Technologies | Full-Stack Platforms</title>
    <meta name="description" content="ABC Technologies builds cloud analytics and workflow automation platforms." />
  </head>
  <body>
    <script>window.secret = "ignore-me";</script>
    <style>.hidden { display: none; }</style>
    <nav><a href="/products">Products</a><a href="/careers">Careers</a><a href="https://other.example/about">External</a></nav>
    <h1>ABC Technologies</h1>
    <h2>Workflow Engine</h2>
    <p>Automated API pipeline platform powered by Python, Django, React, and Postgres.</p>
    <h2>Analytics Suite</h2>
    <p>Real-time dashboard service for enterprise operations.</p>
    <p>Our engineering team builds reliable cloud software and developer APIs at scale.</p>
  </body>
</html>
"""

PRODUCTS_HTML = """
<html>
  <head><title>Products - ABC Technologies</title></head>
  <body>
    <h2>Data Sync API</h2>
    <p>Scalable microservice architecture using Python, Django REST Framework, and Redis.</p>
  </body>
</html>
"""

CAREERS_HTML = """
<html>
  <head><title>Careers - ABC Technologies</title></head>
  <body>
    <h1>Join Our Engineering Team</h1>
    <p>We hire full-stack developers experienced with Python, Django, React, and Docker.</p>
  </body>
</html>
"""


class StubSearchProvider(BaseSearchProvider):
    def __init__(self, name: str, snippets=None, error=None, configured=True):
        self.name = name
        self.snippets = snippets or []
        self.error = error
        self._configured = configured
        self.calls = 0

    def is_configured(self) -> bool:
        return self._configured

    async def search(self, client, query, limit=5):
        self.calls += 1
        if self.error:
            raise self.error
        return self.snippets


class ResearchScraperTests(SimpleTestCase):
    def test_validate_public_url_blocks_local_and_private_targets(self):
        unsafe_urls = [
            "http://localhost:8000/",
            "http://127.0.0.1/admin",
            "http://169.254.169.254/latest/meta-data/",
            "http://10.0.0.5/",
            "ftp://example.com/file",
            "http://service.internal/",
        ]
        for target in unsafe_urls:
            with self.subTest(url=target):
                with self.assertRaises(ValueError):
                    asyncio.run(validate_public_url(target, enforce_public_dns=False))

    def test_parse_html_strips_noise_and_selects_same_domain_links(self):
        page, links = parse_html_page(HOME_HTML, "https://abc-tech.example/", page_type="home")

        self.assertEqual(page.title, "ABC Technologies | Full-Stack Platforms")
        self.assertNotIn("ignore-me", page.text)
        self.assertNotIn(".hidden", page.text)
        self.assertTrue(any(p.name == "Workflow Engine" for p in page.products))
        link_urls = [url for _, _, url in links]
        self.assertIn("https://abc-tech.example/products", link_urls)
        self.assertIn("https://abc-tech.example/careers", link_urls)
        self.assertNotIn("https://other.example/about", link_urls)

    def test_fetch_company_pages_blocks_redirect_to_private_ip(self):
        def handler(request):
            return httpx.Response(302, headers={"Location": "http://127.0.0.1/secret"})

        async def run():
            transport = httpx.MockTransport(handler)
            async with httpx.AsyncClient(transport=transport) as client:
                with self.assertRaises(ValueError):
                    await fetch_company_pages(
                        client,
                        "https://abc-tech.example",
                        max_pages=2,
                        enforce_public_dns=False,
                    )

        asyncio.run(run())

    def test_fetch_company_pages_reads_home_and_subpages(self):
        routes = {
            "https://abc-tech.example/": HOME_HTML,
            "https://abc-tech.example/products": PRODUCTS_HTML,
            "https://abc-tech.example/careers": CAREERS_HTML,
        }

        def handler(request):
            body = routes.get(str(request.url))
            if body is None:
                return httpx.Response(404)
            return httpx.Response(
                200,
                headers={"content-type": "text/html; charset=utf-8"},
                text=body,
            )

        async def run():
            transport = httpx.MockTransport(handler)
            async with httpx.AsyncClient(transport=transport) as client:
                return await fetch_company_pages(
                    client,
                    "https://abc-tech.example",
                    max_pages=3,
                    enforce_public_dns=False,
                )

        pages = asyncio.run(run())
        self.assertEqual([page.page_type for page in pages], ["home", "products", "careers"])


class ResearchAnalyzerTests(SimpleTestCase):
    def test_extract_skills_normalizes_aliases_and_casing(self):
        skills = extract_skills_from_text(
            "Built services with python, drf, postgres, reactjs, and k8s."
        )
        self.assertEqual(
            skills,
            ["Django REST Framework", "Kubernetes", "PostgreSQL", "Python", "React"],
        )

    def test_evidence_based_score_reflects_matching_and_missing_skills(self):
        profile = CandidateProfile(
            name="Hardik",
            skills=["Python", "Django", "React", "SQL"],
            education="BBA",
            projects=["CareerPilot - Python Django React automation platform"],
            experience=[],
        )
        pages = [
            ScrapedPage(
                url="https://abc-tech.example/careers",
                page_type="careers",
                title="Careers",
                text="We need Python, Django, React, and Docker developers.",
            )
        ]

        summary = analyze_company_research(
            company_name="ABC Technologies",
            website="https://abc-tech.example",
            candidate_profile=profile,
            pages=pages,
            snippets=[],
            job_title="Full Stack Intern",
            job_description="Looking for Python, Django, React, and Docker.",
        )

        self.assertEqual(summary.company, "ABC Technologies")
        self.assertEqual(
            set(summary.required_skills),
            {"Python", "Django", "React", "Docker"},
        )
        self.assertEqual(
            set(summary.matching_skills),
            {"Python", "Django", "React"},
        )
        self.assertEqual(summary.missing_skills, ["Docker"])
        self.assertGreater(summary.candidate_match, 60)
        self.assertLess(summary.candidate_match, 100)
        self.assertEqual(summary.score_breakdown.evidence_confidence, "medium")

        compact = summary.to_compact_summary()
        self.assertEqual(
            set(compact.keys()),
            {
                "company",
                "required_skills",
                "candidate_match",
                "matching_skills",
                "missing_skills",
                "reason",
            },
        )

    def test_low_evidence_does_not_inflate_score(self):
        profile = CandidateProfile(skills=["Python", "Django"])
        summary = analyze_company_research(
            company_name="Mystery Corp",
            website="",
            candidate_profile=profile,
            pages=[],
            snippets=[],
        )
        self.assertEqual(summary.candidate_match, 0)
        self.assertEqual(summary.required_skills, [])
        self.assertEqual(summary.score_breakdown.evidence_confidence, "low")


class ResearchSearchTests(SimpleTestCase):
    def test_fallback_does_not_call_secondary_when_primary_succeeds(self):
        brave = StubSearchProvider(
            "brave",
            snippets=[
                SearchSnippet(
                    source="brave",
                    title="ABC Tech",
                    url="https://abc-tech.example",
                    snippet="Uses Python and React.",
                )
            ],
        )
        tavily = StubSearchProvider("tavily", snippets=[])

        async def run():
            transport = httpx.MockTransport(lambda req: httpx.Response(200))
            async with httpx.AsyncClient(transport=transport) as client:
                return await search_with_fallback(client, [brave, tavily], "ABC Tech")

        snippets, used, failures = asyncio.run(run())
        self.assertEqual(used, "brave")
        self.assertEqual(len(snippets), 1)
        self.assertEqual(failures, [])
        self.assertEqual(brave.calls, 1)
        self.assertEqual(tavily.calls, 0)

    def test_fallback_calls_tavily_when_brave_fails(self):
        brave = StubSearchProvider("brave", error=httpx.ConnectError("boom"))
        tavily = StubSearchProvider(
            "tavily",
            snippets=[
                SearchSnippet(
                    source="tavily",
                    title="ABC Tech Blog",
                    url="https://abc-tech.example/blog",
                    snippet="Built with Django and PostgreSQL.",
                )
            ],
        )

        async def run():
            transport = httpx.MockTransport(lambda req: httpx.Response(200))
            async with httpx.AsyncClient(transport=transport) as client:
                return await search_with_fallback(client, [brave, tavily], "ABC Tech")

        snippets, used, failures = asyncio.run(run())
        self.assertEqual(used, "tavily")
        self.assertEqual(len(snippets), 1)
        self.assertEqual(len(failures), 1)
        self.assertEqual(failures[0][0], "brave")
        self.assertEqual(tavily.calls, 1)

    def test_brave_and_tavily_adapters_parse_responses(self):
        def handler(request):
            if "api.search.brave.com" in str(request.url):
                return httpx.Response(
                    200,
                    json={
                        "web": {
                            "results": [
                                {
                                    "title": "<b>ABC</b> Engineering",
                                    "url": "https://abc-tech.example/eng",
                                    "description": "Python and React stack.",
                                }
                            ]
                        }
                    },
                )
            return httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "title": "ABC Platform",
                            "url": "https://abc-tech.example/platform",
                            "content": "Django microservices.",
                        }
                    ]
                },
            )

        async def run():
            transport = httpx.MockTransport(handler)
            async with httpx.AsyncClient(transport=transport) as client:
                brave_items = await BraveSearchProvider(api_key="test-key").search(client, "ABC")
                tavily_items = await TavilySearchProvider(api_key="test-key").search(client, "ABC")
                return brave_items, tavily_items

        brave_items, tavily_items = asyncio.run(run())
        self.assertEqual(brave_items[0].title, "ABC Engineering")
        self.assertEqual(tavily_items[0].snippet, "Django microservices.")


class ResearchAgentTests(SimpleTestCase):
    def setUp(self):
        ResearchCache.clear_memory()

    def test_pipeline_caches_website_and_preserves_compact_output(self):
        hits = {"count": 0}
        routes = {
            "https://abc-tech.example/": HOME_HTML,
            "https://abc-tech.example/products": PRODUCTS_HTML,
            "https://abc-tech.example/careers": CAREERS_HTML,
        }

        def handler(request):
            hits["count"] += 1
            body = routes.get(str(request.url))
            if body is None:
                return httpx.Response(404)
            return httpx.Response(
                200,
                headers={"content-type": "text/html; charset=utf-8"},
                text=body,
            )

        req = CompanyResearchInput(
            company_name="ABC Technologies",
            company_website="https://abc-tech.example",
            candidate_profile=CandidateProfile(
                name="Hardik",
                skills=["Python", "Django", "React"],
                projects=["CareerPilot - Python Django React automation platform"],
            ),
            max_pages=3,
        )

        async def run():
            transport = httpx.MockTransport(handler)
            async with httpx.AsyncClient(transport=transport) as client:
                first = await run_research(
                    req,
                    search_providers=[],
                    synthesizer=GeminiSynthesizer(api_key=""),
                    client=client,
                    enforce_public_dns=False,
                )
                first_hits = hits["count"]
                second = await run_research(
                    req,
                    search_providers=[],
                    synthesizer=GeminiSynthesizer(api_key=""),
                    client=client,
                    enforce_public_dns=False,
                )
                return first, first_hits, second, hits["count"]

        first, first_hits, second, second_hits = asyncio.run(run())

        self.assertEqual(first.status, "success")
        self.assertEqual(first.meta.pages_fetched, 3)
        self.assertEqual(second.meta.cache_hits, 1)
        self.assertEqual(first_hits, second_hits)
        self.assertTrue(len(second.research.products_and_services) > 0)
        self.assertIn("Python", first.research.tech_stack)
        self.assertIn("Django", first.research.tech_stack)
        self.assertIn("React", first.research.tech_stack)
        self.assertGreater(first.research.candidate_match, 0)

    def test_optional_gemini_refines_text_without_changing_score(self):
        def handler(request):
            if "generativelanguage.googleapis.com" in str(request.url):
                return httpx.Response(
                    200,
                    json={
                        "candidates": [
                            {
                                "content": {
                                    "parts": [
                                        {
                                            "text": json.dumps(
                                                {
                                                    "overview": "ABC builds workflow automation APIs.",
                                                    "reason": "Strong Python, Django, and React overlap.",
                                                }
                                            )
                                        }
                                    ]
                                }
                            }
                        ]
                    },
                )
            return httpx.Response(
                200,
                headers={"content-type": "text/html"},
                text=CAREERS_HTML,
            )

        req = CompanyResearchInput(
            company_name="ABC Technologies",
            company_website="https://abc-tech.example",
            candidate_profile=CandidateProfile(skills=["Python", "Django", "React"]),
            max_pages=1,
        )

        async def run():
            transport = httpx.MockTransport(handler)
            async with httpx.AsyncClient(transport=transport) as client:
                return await run_research(
                    req,
                    search_providers=[],
                    synthesizer=GeminiSynthesizer(api_key="fake-key"),
                    client=client,
                    enforce_public_dns=False,
                )

        result = asyncio.run(run())
        self.assertTrue(result.meta.llm_synthesis_used)
        self.assertEqual(result.research.overview, "ABC builds workflow automation APIs.")
        self.assertEqual(result.research.reason, "Strong Python, Django, and React overlap.")
        self.assertEqual(result.research.missing_skills, ["Docker"])

    def test_website_failure_reports_sanitized_error(self):
        def handler(request):
            raise httpx.ConnectError("secret internal stack trace")

        req = CompanyResearchInput(
            company_name="Broken Co",
            company_website="https://broken.example",
            candidate_profile=CandidateProfile(skills=["Python"]),
        )

        async def run():
            transport = httpx.MockTransport(handler)
            async with httpx.AsyncClient(transport=transport) as client:
                return await run_research(
                    req,
                    search_providers=[],
                    synthesizer=GeminiSynthesizer(api_key=""),
                    client=client,
                    enforce_public_dns=False,
                )

        result = asyncio.run(run())
        self.assertEqual(result.status, "failed")
        self.assertEqual(
            result.meta.errors[0].error,
            "Website fetch failed (ConnectError).",
        )
        self.assertNotIn("secret internal", result.meta.errors[0].error)

    def test_research_node_returns_langgraph_state_keys(self):
        state = {
            "company_name": "ABC Technologies",
            "candidate_profile": {"skills": ["Python", "Django"]},
            "required_skills": ["Python", "Django"],
        }
        output = asyncio.run(research_node(state))
        self.assertIn("company_research", output)
        self.assertIn("research_meta", output)
        self.assertEqual(output["research_status"], "success")
        self.assertEqual(output["company_research"]["company"], "ABC Technologies")
