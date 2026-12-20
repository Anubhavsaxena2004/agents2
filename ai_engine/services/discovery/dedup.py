import hashlib
import re
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from ai_engine.schemas.discovery import NormalizedOpportunity

TRACKING_PARAMS = {
    "utm_source",
    "utm_medium",
    "utm_campaign",
    "utm_term",
    "utm_content",
    "ref",
    "gh_src",
}
LEGAL_SUFFIXES = re.compile(
    r"\b(inc|llc|ltd|pvt|private|limited|corp|corporation|technologies|tech)\b",
    re.IGNORECASE,
)
SOURCE_PRIORITY = {"greenhouse": 3, "lever": 3, "adzuna": 2, "jooble": 1}


def canonicalize_url(url: str) -> str:
    if not url:
        return ""
    parsed = urlparse(url.strip())
    clean_params = [
        (key, value)
        for key, value in parse_qsl(parsed.query)
        if key.casefold() not in TRACKING_PARAMS
    ]
    return urlunparse(
        (
            parsed.scheme.lower(),
            parsed.netloc.lower(),
            parsed.path.rstrip("/"),
            "",
            urlencode(clean_params),
            "",
        )
    )


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.casefold()).strip()


def build_fingerprint(opportunity: NormalizedOpportunity) -> str:
    company = _norm(LEGAL_SUFFIXES.sub("", opportunity.company_name))
    title = _norm(opportunity.role_title)
    city = _norm(opportunity.location.split(",")[0])
    raw = f"{company}|{title}|{city}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def deduplicate_opportunities(
    items: list[NormalizedOpportunity],
) -> list[NormalizedOpportunity]:
    selected: list[NormalizedOpportunity] = []
    by_url: dict[str, int] = {}
    by_fingerprint: dict[str, int] = {}

    for item in items:
        item.apply_url = canonicalize_url(item.apply_url)
        item.fingerprint = build_fingerprint(item)
        existing_index = (
            by_url.get(item.apply_url) if item.apply_url else None
        ) or by_fingerprint.get(item.fingerprint)

        if existing_index is None:
            existing_index = len(selected)
            selected.append(item)
        elif SOURCE_PRIORITY.get(item.source, 0) > SOURCE_PRIORITY.get(
            selected[existing_index].source, 0
        ):
            selected[existing_index] = item

        if item.apply_url:
            by_url[item.apply_url] = existing_index
        by_fingerprint[item.fingerprint] = existing_index

    return selected
