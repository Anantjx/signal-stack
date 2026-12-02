"""Source scoring and metadata persistence shared by discovery and uploads."""

from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime
import re

from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session

from app.crawler.discovery import Hit, hostname
from app.models.discovery import Category, Source

GENERIC_TERMS = {
    "and", "are", "best", "business", "companies", "company", "customer", "customers", "discussion",
    "discussions", "feedback", "for", "forum", "forums", "from", "industry", "market", "news", "official",
    "regulation", "regulations", "regulator", "regulatory", "review", "reviews", "the", "trends", "with",
    "competitors", "alternatives", "substitutes", "site",
}


def keywords(text: str) -> set[str]:
    return set(re.findall(r"[^\W_]{3,}", text.casefold())) - GENERIC_TERMS


@dataclass(frozen=True)
class SourceDraft:
    category: Category
    url: str
    title: str
    reason: str
    origin: str
    specific_score: int = 0
    recent_score: int = 0
    credible_score: int = 0
    publisher: str | None = None
    publisher_url: str | None = None
    evidence_snippet: str | None = None
    published_at: date | None = None
    health: str = "unchecked"


def score_hit(category: Category, hit: Hit, query: str) -> SourceDraft:
    """Score search metadata only. These scores cannot verify factual claims."""
    matches = keywords(query) & keywords(f"{hit.title} {hit.snippet}")
    specific = min(5, len(matches))
    specificity = "Matched search terms: " + ", ".join(sorted(matches)[:5]) if matches else "No search terms matched"

    age = (datetime.now(UTC).date() - hit.published_at).days if hit.published_at else None
    recent = 0
    recency = "Publish date unknown"
    if age is not None:
        if age >= 0:
            recent = sum(age <= days for days in (7, 30, 90, 180, 365))
            recency = f"Search result reports publication on {hit.published_at}"
        else:
            recency = "Search result reports a future date; recency unscored"

    host = hostname(hit.publisher_url or hit.url)
    if host.endswith((".gov", ".gov.uk", ".gov.au", ".gc.ca")) or host == "europa.eu" or host.endswith(".europa.eu"):
        credible, provenance = 4, f"Government or institutional domain ({host}); content unchecked"
    elif hit.publisher and hit.publisher_url:
        credible, provenance = 3, f"Feed identifies publisher {hit.publisher} ({host}); content unchecked"
    elif hit.publisher:
        credible, provenance = 2, f"Feed names {hit.publisher}; publisher URL unavailable"
    else:
        credible, provenance = 1, f"Search listing points to {host}; publisher and content unchecked"
    return SourceDraft(
        category, hit.url, hit.title, f"{specificity}. {recency}. {provenance}.", hit.origin,
        specific, recent, credible, hit.publisher, hit.publisher_url, hit.snippet, hit.published_at,
    )


def save_source(session: Session, company_id: int, draft: SourceDraft) -> Source:
    """Create a discovered source; repeat submissions never reset review decisions."""
    keys = (Source.company_id, Source.category, Source.url)
    values = insert(Source).values(company_id=company_id, **asdict(draft))
    session.execute(values.on_conflict_do_nothing(index_elements=keys))
    return session.scalars(select(Source).where(
        Source.company_id == company_id, Source.category == draft.category, Source.url == draft.url,
    )).one()
