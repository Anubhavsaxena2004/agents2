import asyncio
import ipaddress
import logging
import socket
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlparse, urlunparse

import httpx
from bs4 import BeautifulSoup

from ai_engine.schemas.research import PageEvidence, ProductOrService
from ai_engine.services.discovery.sources.base import is_http_url

logger = logging.getLogger(__name__)

MAX_HTML_BYTES = 512_000
MAX_PAGE_TEXT_CHARS = 4_000
MAX_REDIRECTS = 5
MAX_SNIPPET_CHARS = 320

BLOCKED_HOSTNAMES = {"localhost", "localhost.localdomain"}
BLOCKED_HOST_SUFFIXES = (".localhost", ".local", ".internal")

PAGE_TYPE_KEYWORDS: list[tuple[str, tuple[str, ...]]] = [
    ("careers", ("career", "careers", "jobs", "join-us", "joinus", "openings", "hiring")),
    ("engineering", ("engineering", "tech-blog", "developers", "developer", "docs", "open-source", "opensource")),
    ("products", ("product", "products", "platform", "solution", "solutions", "service", "services", "features")),
    ("about", ("about", "company", "mission", "who-we-are", "story")),
]

RELEVANT_WORK_KEYWORDS = (
    "platform",
    "product",
    "service",
    "solution",
    "api",
    "cloud",
    "analytics",
    "automation",
    "workflow",
    "infrastructure",
    "data",
    "pipeline",
    "security",
    "developer",
    "machine learning",
    "artificial intelligence",
    "software",
    "application",
    "architecture",
    "open source",
    "open-source",
)

IGNORED_LINK_EXTENSIONS = (
    ".pdf", ".zip", ".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp",
    ".css", ".js", ".xml", ".json", ".ico", ".mp4", ".mp3", ".woff", ".woff2",
)


@dataclass
class ScrapedPage:
    url: str
    page_type: str
    title: str = ""
    meta_description: str = ""
    text: str = ""
    products: list[ProductOrService] = field(default_factory=list)
    relevant_work: list[str] = field(default_factory=list)

    def to_evidence(self) -> PageEvidence:
        snippet_source = self.meta_description or self.text
        snippet = snippet_source[:MAX_SNIPPET_CHARS].strip()
        return PageEvidence(
            url=self.url,
            page_type=self.page_type,
            title=self.title[:160],
            snippet=snippet,
        )

    def to_cache_dict(self) -> dict:
        return {
            "url": self.url,
            "page_type": self.page_type,
            "title": self.title,
            "meta_description": self.meta_description,
            "text": self.text,
            "products": [product.model_dump(mode="json") for product in self.products],
            "relevant_work": list(self.relevant_work),
        }

    @classmethod
    def from_cache_dict(cls, data: dict) -> "ScrapedPage":
        return cls(
            url=data.get("url", ""),
            page_type=data.get("page_type", "home"),
            title=data.get("title", ""),
            meta_description=data.get("meta_description", ""),
            text=data.get("text", ""),
            products=[
                ProductOrService.model_validate(item)
                for item in data.get("products", [])
            ],
            relevant_work=list(data.get("relevant_work", [])),
        )


def _is_public_ip(raw_ip: str) -> bool:
    ip = ipaddress.ip_address(raw_ip)
    return not (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def normalize_website_url(raw_url: str) -> str:
    candidate = raw_url.strip()
    if not candidate:
        raise ValueError("Website URL must not be empty.")
    if "://" not in candidate:
        candidate = f"https://{candidate}"
    if not is_http_url(candidate):
        raise ValueError("Website URL must use http or https.")
    parsed = urlparse(candidate)
    return urlunparse(
        (
            parsed.scheme.lower(),
            parsed.netloc.lower(),
            parsed.path or "/",
            "",
            parsed.query,
            "",
        )
    )


async def validate_public_url(url: str, *, enforce_public_dns: bool = True) -> str:
    normalized = normalize_website_url(url)
    parsed = urlparse(normalized)
    hostname = (parsed.hostname or "").strip().lower()
    if not hostname:
        raise ValueError("Website URL must include a hostname.")
    if hostname in BLOCKED_HOSTNAMES or hostname.endswith(BLOCKED_HOST_SUFFIXES):
        raise ValueError("Local or internal hostnames are not permitted.")

    try:
        ipaddress.ip_address(hostname)
    except ValueError:
        pass
    else:
        if not _is_public_ip(hostname):
            raise ValueError("Non-public IP addresses are not permitted.")
        return normalized

    if enforce_public_dns:
        loop = asyncio.get_running_loop()
        try:
            addr_info = await loop.run_in_executor(
                None,
                socket.getaddrinfo,
                hostname,
                parsed.port or (443 if parsed.scheme == "https" else 80),
                0,
                socket.SOCK_STREAM,
            )
        except OSError as exc:
            raise ValueError("Website hostname could not be resolved.") from exc
        if not addr_info:
            raise ValueError("Website hostname did not resolve to any address.")
        for entry in addr_info:
            resolved_ip = entry[4][0]
            if not _is_public_ip(resolved_ip):
                raise ValueError("Website hostname resolved to a non-public IP.")

    return normalized


def _normalize_domain(hostname: str) -> str:
    host = hostname.strip().lower()
    return host[4:] if host.startswith("www.") else host


def _classify_page(url: str, anchor_text: str = "") -> str:
    parsed = urlparse(url)
    path = parsed.path.lower().strip("/")
    if not path and not anchor_text:
        return "home"
    combined = f"{path} {anchor_text.lower()}"
    for page_type, keywords in PAGE_TYPE_KEYWORDS:
        if any(keyword in combined for keyword in keywords):
            return page_type
    return "home" if not path else "about"


def _extract_products_and_work(
    soup: BeautifulSoup,
    url: str,
    page_type: str,
    clean_text: str,
) -> tuple[list[ProductOrService], list[str]]:
    products: list[ProductOrService] = []
    seen_names: set[str] = set()

    if page_type in {"home", "products", "about"}:
        for heading in soup.find_all(["h2", "h3"]):
            name = " ".join(heading.get_text(" ", strip=True).split())
            if not (3 <= len(name) <= 72):
                continue
            low = name.casefold()
            if low in seen_names or low in {"menu", "navigation", "footer", "contact", "faq"}:
                continue
            sibling = heading.find_next_sibling(["p", "div", "ul"])
            desc = ""
            if sibling is not None:
                desc = " ".join(sibling.get_text(" ", strip=True).split())[:220]
            if desc and (
                page_type == "products"
                or any(term in f"{low} {desc.casefold()}" for term in RELEVANT_WORK_KEYWORDS)
            ):
                seen_names.add(low)
                products.append(ProductOrService(name=name, description=desc, source_url=url))
            if len(products) >= 6:
                break

    relevant_work: list[str] = []
    seen_sentences: set[str] = set()
    for raw_sentence in clean_text.split(". "):
        sentence = raw_sentence.strip(" \t\r\n-•|")
        if not (35 <= len(sentence) <= 220):
            continue
        low = sentence.casefold()
        if any(keyword in low for keyword in RELEVANT_WORK_KEYWORDS):
            if low not in seen_sentences:
                seen_sentences.add(low)
                relevant_work.append(sentence.rstrip(".") + ".")
        if len(relevant_work) >= 5:
            break

    return products, relevant_work


def parse_html_page(html_text: str, url: str, page_type: str = "home") -> tuple[ScrapedPage, list[tuple[int, str, str]]]:
    soup = BeautifulSoup(html_text, "html.parser")
    title = ""
    if soup.title and soup.title.string:
        title = " ".join(soup.title.string.split())

    meta_description = ""
    meta_tag = soup.find("meta", attrs={"name": "description"}) or soup.find(
        "meta", attrs={"property": "og:description"}
    )
    if meta_tag and meta_tag.get("content"):
        meta_description = " ".join(str(meta_tag["content"]).split())

    base_domain = _normalize_domain(urlparse(url).hostname or "")
    candidate_links: list[tuple[int, str, str]] = []
    seen_urls: set[str] = {url.rstrip("/")}
    priority_map = {"products": 4, "careers": 4, "engineering": 3, "about": 2}

    for anchor in soup.find_all("a", href=True):
        href = str(anchor["href"]).strip()
        if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")):
            continue
        absolute = urljoin(url, href)
        if not is_http_url(absolute):
            continue
        parsed = urlparse(absolute)
        if _normalize_domain(parsed.hostname or "") != base_domain:
            continue
        path_lower = parsed.path.lower()
        if path_lower.endswith(IGNORED_LINK_EXTENSIONS):
            continue
        clean_link = urlunparse(
            (parsed.scheme.lower(), parsed.netloc.lower(), parsed.path or "/", "", "", "")
        )
        norm_key = clean_link.rstrip("/")
        if norm_key in seen_urls:
            continue
        anchor_text = " ".join(anchor.get_text(" ", strip=True).split())
        combined = f"{path_lower} {anchor_text.casefold()}"
        for link_type, keywords in PAGE_TYPE_KEYWORDS:
            if any(keyword in combined for keyword in keywords):
                seen_urls.add(norm_key)
                candidate_links.append((priority_map[link_type], link_type, clean_link))
                break

    for noisy_tag in soup.find_all(["script", "style", "noscript", "svg", "nav", "footer"]):
        noisy_tag.decompose()

    clean_text = " ".join(soup.get_text(" ", strip=True).split())[:MAX_PAGE_TEXT_CHARS]
    products, relevant_work = _extract_products_and_work(soup, url, page_type, clean_text)

    page = ScrapedPage(
        url=url,
        page_type=page_type,
        title=title,
        meta_description=meta_description,
        text=clean_text,
        products=products,
        relevant_work=relevant_work,
    )
    candidate_links.sort(key=lambda item: item[0], reverse=True)
    return page, candidate_links


async def _safe_get_html(
    client: httpx.AsyncClient,
    url: str,
    *,
    enforce_public_dns: bool = True,
) -> tuple[str, str]:
    current_url = await validate_public_url(url, enforce_public_dns=enforce_public_dns)
    headers = {
        "User-Agent": "CareerPilot-ResearchAgent/1.0 (+https://careerpilot.local)",
        "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.1",
    }

    for _ in range(MAX_REDIRECTS + 1):
        response = await client.get(
            current_url,
            headers=headers,
            follow_redirects=False,
        )
        if response.is_redirect:
            location = response.headers.get("location", "")
            if not location:
                raise ValueError("Redirect response lacked a Location header.")
            next_url = urljoin(current_url, location)
            current_url = await validate_public_url(
                next_url,
                enforce_public_dns=enforce_public_dns,
            )
            continue

        response.raise_for_status()
        content_type = response.headers.get("content-type", "").lower()
        if content_type and "html" not in content_type and "xml" not in content_type:
            raise ValueError("Target URL did not return HTML content.")
        raw_bytes = response.content[:MAX_HTML_BYTES]
        encoding = response.encoding or "utf-8"
        return current_url, raw_bytes.decode(encoding, errors="replace")

    raise ValueError("Exceeded maximum redirect limit.")


async def fetch_company_pages(
    client: httpx.AsyncClient,
    website_url: str,
    *,
    max_pages: int = 4,
    enforce_public_dns: bool = True,
) -> list[ScrapedPage]:
    home_url, home_html = await _safe_get_html(
        client,
        website_url,
        enforce_public_dns=enforce_public_dns,
    )
    home_page, candidate_links = parse_html_page(home_html, home_url, page_type="home")
    pages = [home_page]

    remaining = max(max_pages - 1, 0)
    if not remaining or not candidate_links:
        return pages

    selected_links: list[tuple[str, str]] = []
    used_types: set[str] = set()
    for _, link_type, link_url in candidate_links:
        if link_type not in used_types:
            selected_links.append((link_type, link_url))
            used_types.add(link_type)
        if len(selected_links) >= remaining:
            break
    if len(selected_links) < remaining:
        picked = {link for _, link in selected_links}
        for _, link_type, link_url in candidate_links:
            if link_url not in picked:
                selected_links.append((link_type, link_url))
                picked.add(link_url)
            if len(selected_links) >= remaining:
                break

    async def fetch_subpage(link_type: str, link_url: str) -> ScrapedPage | None:
        try:
            final_url, html_text = await _safe_get_html(
                client,
                link_url,
                enforce_public_dns=enforce_public_dns,
            )
        except (httpx.HTTPError, ValueError) as exc:
            logger.debug(
                "Skipping subpage %s during company research (%s).",
                link_url,
                type(exc).__name__,
            )
            return None
        parsed_page, _ = parse_html_page(html_text, final_url, page_type=link_type)
        return parsed_page

    fetched = await asyncio.gather(
        *(fetch_subpage(link_type, link_url) for link_type, link_url in selected_links)
    )
    for page in fetched:
        if page is not None:
            pages.append(page)
    return pages
