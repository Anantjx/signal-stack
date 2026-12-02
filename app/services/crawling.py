"""Approved-only crawl orchestration, version history and conservative deduplication."""

from collections import Counter
from difflib import SequenceMatcher
from hashlib import sha256
import logging
import os
import re

from sqlalchemy import Engine, select, update
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session

from app.crawler.monitor import Collected, clean_text, collect_source
from app.crawler.robots import SearchError
from app.crawler.urls import normalize_url
from app.models.discovery import Document, Source, utc_now
from app.models.intelligence import CrawlRun, CrawlSourceResult, DocumentObservation

logger = logging.getLogger(__name__)


def _words(value: str) -> list[str]:
    return re.findall(r"[^\W_]+", value.casefold())


def similar_copy(title: str, body: str, other_title: str, other_body: str) -> bool:
    """Near-identical headlines alone are insufficient to collapse distinct updates."""
    left, right = _words(title), _words(other_title)
    if min(len(left), len(right)) < 4 or SequenceMatcher(None, left, right).ratio() < 0.82:
        return False
    a, b = set(_words(body)), set(_words(other_body))
    if not a or not b or {word for word in a if word.isdigit()} != {word for word in b if word.isdigit()}:
        return False
    return len(a & b) / len(a | b) >= 0.85


def remember(session: Session, source: Source, collected: Collected, known: Document | None = None) -> str:
    """Record distinct URL versions; exact duplicates share canonical document text."""
    url = collected.url if collected.kind == "internal" else normalize_url(collected.url)
    text = clean_text(collected.text)
    digest = known.content_hash if known is not None else sha256(text.encode()).hexdigest()
    latest = session.scalars(select(DocumentObservation).where(
        DocumentObservation.source_id == source.id, DocumentObservation.url == url,
    ).order_by(DocumentObservation.id.desc()).limit(1)).first()
    now = utc_now()
    if latest and latest.observed_hash == digest:
        latest.last_seen = now
        session.get(Document, latest.document_id).last_seen = now
        if collected.kind == "html":
            latest.kind = "html"
        if collected.published_at and latest.published_at is None:
            latest.published_at = collected.published_at
        return "unchanged"

    document = known or session.scalar(select(Document).where(
        Document.company_id == source.company_id, Document.content_hash == digest,
    ))
    if document is None and latest is None and collected.kind != "internal":
        candidates = session.scalars(select(Document).where(
            Document.company_id == source.company_id, Document.url != url, ~Document.url.startswith("upload://"),
        ).order_by(Document.id.desc()).limit(150))
        for candidate in candidates:
            if collected.published_at and candidate.published_at and abs((collected.published_at - candidate.published_at).days) > 3:
                continue
            if similar_copy(collected.title, text, candidate.title, candidate.text):
                document = candidate
                break

    change = "changed" if latest else ("duplicate" if document and known is None else "new")
    if document is None:
        document = Document(company_id=source.company_id, source_id=source.id, url=url, title=collected.title,
                            text=text, content_hash=digest, evidence_snippet=text[:480],
                            published_at=collected.published_at)
        session.add(document)
        session.flush()
    else:
        document.last_seen = now
    session.add(DocumentObservation(source_id=source.id, document_id=document.id, url=url,
                                    title=collected.title, observed_hash=digest, kind=collected.kind,
                                    evidence_snippet=text[:480], change=change, published_at=collected.published_at,
                                    first_seen=now, last_seen=now))
    return change


def claim_crawl(session: Session, company_id: int, trigger: str) -> int | None:
    return session.execute(insert(CrawlRun).values(company_id=company_id, trigger=trigger)
                           .on_conflict_do_nothing().returning(CrawlRun.id)).scalar_one_or_none()


def _approved(engine: Engine, source_id: int) -> bool:
    with Session(engine) as session:
        return session.scalar(select(Source.status).where(Source.id == source_id)) == "approved"


def _crawl_source(engine: Engine, run_id: int, source_id: int) -> tuple[str, Counter]:
    with Session(engine) as session:
        source = session.get(Source, source_id)
        if source is None or source.status != "approved":
            return "skipped", Counter()
        url, title = source.url, source.title
    results: list[Collected] = []
    failures: list[dict[str, str]] = []
    health = "healthy"
    if not url.startswith("upload://"):
        try:
            results, failures = collect_source(url, title, approved=lambda: _approved(engine, source_id))
            health = "partial" if failures and results else ("unavailable" if failures else "healthy")
        except (SearchError, ValueError) as error:
            if isinstance(error, SearchError) and error.blocked:
                health = "blocked"
            elif isinstance(error, SearchError) and error.status_code in {404, 410}:
                health = "dead"
            else:
                health = "unavailable"
            failures = [{"url": url, "error": str(error)}]

    counts: Counter = Counter()
    with Session(engine) as session, session.begin():
        applied = session.execute(update(Source).where(Source.id == source_id, Source.status == "approved")
                                  .values(health=health, last_checked=utc_now())).rowcount
        if not applied:
            return "skipped", counts
        source = session.get(Source, source_id)
        if url.startswith("upload://"):
            uploaded = session.scalar(select(Document).where(Document.company_id == source.company_id,
                                      Document.content_hash == url.removeprefix("upload://")))
            if uploaded:
                results = [Collected(url, title, uploaded.text, "internal", uploaded.published_at)]
            else:
                health = source.health = "unavailable"
                failures = [{"url": url, "error": "The uploaded document is missing."}]
        else:
            uploaded = None
        for item in results:
            counts[remember(session, source, item, uploaded)] += 1
        session.add(CrawlSourceResult(run_id=run_id, source_id=source_id, health=health,
                                      counts=dict(counts), failures=failures))
    return health, counts


def execute_crawl(engine: Engine, run_id: int) -> str:
    """Keep each completed source check durable even if a later source fails."""
    totals: Counter = Counter()
    error = None
    status = "completed"
    try:
        limit = max(1, min(100, int(os.getenv("CRAWL_SOURCE_LIMIT", "24"))))
        with Session(engine) as session:
            run = session.get(CrawlRun, run_id)
            sources = list(session.scalars(select(Source.id).where(Source.company_id == run.company_id,
                           Source.status == "approved").order_by(Source.last_checked.asc(), Source.id)))
        for source_id in sources[:limit]:
            try:
                health, counts = _crawl_source(engine, run_id, source_id)
            except Exception:
                logger.exception("Source %s failed during crawl %s", source_id, run_id)
                health, counts = "unavailable", Counter()
                with Session(engine) as session, session.begin():
                    session.execute(update(Source).where(Source.id == source_id, Source.status == "approved")
                                    .values(health=health, last_checked=utc_now()))
                    session.add(CrawlSourceResult(run_id=run_id, source_id=source_id, health=health,
                                                  failures=[{"error": "Unexpected source failure. See backend log."}]))
            totals.update(counts)
            totals["sources_checked"] += health != "skipped"
            totals["source_failures"] += health not in {"healthy", "skipped"}
        totals["sources_deferred"] = max(0, len(sources) - limit)
        if totals["source_failures"]:
            status = "partial"
            error = f"{totals['source_failures']} source check(s) had failures. See source results."
    except Exception:
        logger.exception("Crawl run %s failed", run_id)
        status, error = "failed", "The crawler failed. See backend log."
    with Session(engine) as session, session.begin():
        session.execute(update(CrawlRun).where(CrawlRun.id == run_id).values(
            status=status, finished=utc_now(), error=error, counts=dict(totals),
        ))
    return status
