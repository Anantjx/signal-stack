"""Summarize durable crawl and discovery history for source review."""

from collections import Counter
from datetime import UTC, datetime, timedelta

from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from app.models.discovery import DiscoveryRun, Source
from app.models.intelligence import CrawlSourceResult, DocumentObservation, Signal


def source_audit(engine: Engine, company_id: int) -> dict:
    cutoff = (datetime.now(UTC) - timedelta(days=30)).isoformat(timespec="seconds")
    with Session(engine) as session:
        sources = list(session.scalars(select(Source).where(Source.company_id == company_id,
                       Source.status.in_(("approved", "dead")), Source.category != "Internal").order_by(Source.id)))
        by_id = {source.id: source for source in sources}
        latest = dict(session.execute(select(DocumentObservation.source_id, func.max(DocumentObservation.first_seen))
                      .where(DocumentObservation.source_id.in_(by_id), DocumentObservation.change != "duplicate")
                      .group_by(DocumentObservation.source_id)).all())
        mirrors = session.execute(select(DocumentObservation.document_id, DocumentObservation.source_id).where(
            DocumentObservation.source_id.in_(by_id)).distinct()).all()
        evidence_sources: dict[int, set[int]] = {}
        for document_id, source_id in mirrors:
            evidence_sources.setdefault(document_id, set()).add(source_id)
        duplicate_groups = {tuple(sorted(ids)) for ids in evidence_sources.values() if len(ids) > 1}
        same_url: dict[str, list[int]] = {}
        for source in sources:
            same_url.setdefault(source.url, []).append(source.id)
        duplicate_groups.update(tuple(ids) for ids in same_url.values() if len(ids) > 1)

        def summary(source: Source) -> dict:
            return {"id": source.id, "title": source.title, "url": source.url, "health": source.health,
                    "last_checked": source.last_checked, "last_new_or_changed": latest.get(source.id)}

        declining = []
        declining_relevance = []
        for source in sources:
            recent = list(session.scalars(select(CrawlSourceResult.health).where(
                CrawlSourceResult.source_id == source.id).order_by(CrawlSourceResult.id.desc()).limit(4)))
            if len(recent) >= 2 and all(health != "healthy" for health in recent[:2]):
                declining.append({**summary(source), "recent_checks": recent})
            relevance = list(session.scalars(select(Signal.strategic_relevance).where(Signal.source_id == source.id)
                             .order_by(Signal.discovered_at.desc(), Signal.id.desc()).limit(4)))
            if len(relevance) == 4 and sum(relevance[2:]) - sum(relevance[:2]) >= 40:
                declining_relevance.append({**summary(source), "previous_mean": sum(relevance[2:]) / 2,
                                            "latest_mean": sum(relevance[:2]) / 2})
        discovery = session.scalar(select(DiscoveryRun).where(DiscoveryRun.company_id == company_id,
                                   DiscoveryRun.status.in_(("completed", "partial")))
                                   .order_by(DiscoveryRun.id.desc()).limit(1))
        scope_review = discovery.plan.get("scope_review", {}) if discovery else {}
        dead = [summary(source) for source in sources if source.health == "dead" or source.status == "dead"]
        duplicate_losers = {source_id for group in duplicate_groups for source_id in group[1:]}
        removals = [{**row, "reason": "The last check reported HTTP 404 or 410."} for row in dead]
        removals.extend({**summary(by_id[source_id]), "reason": "Shares content or URL with another approved source."}
                        for source_id in sorted(duplicate_losers) if by_id[source_id].health != "dead")
        suggestions = session.scalars(select(Source).where(Source.company_id == company_id,
            Source.status == "discovered", Source.category != "Internal", Source.specific_score > 0,
        ).order_by(Source.discovered_at.desc(), Source.specific_score.desc(), Source.credible_score.desc()).limit(10))
        return {
            "health_counts": dict(Counter(source.health for source in sources)),
            "dead": dead,
            "duplicate_groups": [[summary(by_id[source_id]) for source_id in group]
                                 for group in sorted(duplicate_groups)],
            "inactive": [summary(source) for source in sources
                         if (latest.get(source.id) or source.discovered_at) < cutoff],
            "declining": declining,
            "declining_relevance": declining_relevance,
            "scope_review": scope_review.get("review", []),
            "removal_recommendations": removals,
            "recommendations": [{**summary(source), "category": source.category, "reason": source.reason,
                                 "evidence": source.evidence_snippet} for source in suggestions],
        }
