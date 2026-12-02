"""Versioned observations, evidence-based intelligence and operational records."""

from datetime import date

from sqlalchemy import JSON, ForeignKey, Index, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.models.discovery import utc_now


class DocumentObservation(Base):
    __tablename__ = "document_observations"
    __table_args__ = (Index("ix_observation_source_url", "source_id", "url", "id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id", ondelete="CASCADE"))
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    url: Mapped[str]
    title: Mapped[str]
    observed_hash: Mapped[str]
    evidence_snippet: Mapped[str]
    kind: Mapped[str]  # html, rss, internal
    change: Mapped[str]  # new, changed, duplicate
    published_at: Mapped[date | None]
    first_seen: Mapped[str] = mapped_column(default=utc_now)
    last_seen: Mapped[str] = mapped_column(default=utc_now)


class CrawlRun(Base):
    __tablename__ = "crawl_runs"
    __table_args__ = (Index("uq_active_crawl", "company_id", unique=True, sqlite_where=text("status = 'running'")),)

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), index=True)
    trigger: Mapped[str]
    status: Mapped[str] = mapped_column(server_default="running")
    started: Mapped[str] = mapped_column(default=utc_now)
    finished: Mapped[str | None]
    error: Mapped[str | None]
    counts: Mapped[dict] = mapped_column(JSON, default=dict)


class CrawlSourceResult(Base):
    __tablename__ = "crawl_source_results"

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("crawl_runs.id", ondelete="CASCADE"), index=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id", ondelete="CASCADE"), index=True)
    health: Mapped[str]
    checked_at: Mapped[str] = mapped_column(default=utc_now)
    counts: Mapped[dict] = mapped_column(JSON, default=dict)
    failures: Mapped[list[dict]] = mapped_column(JSON, default=list)


class AnalysisRecord(Base):
    __tablename__ = "analysis_records"

    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), primary_key=True)
    status: Mapped[str]  # significant, not_meaningful
    created_at: Mapped[str] = mapped_column(default=utc_now)


class Signal(Base):
    __tablename__ = "signals"

    id: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), unique=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id", ondelete="CASCADE"), index=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), index=True)
    category: Mapped[str]
    competitor: Mapped[str | None]
    title: Mapped[str]
    what_happened: Mapped[str]
    event_date: Mapped[date | None]
    published_at: Mapped[date | None]
    discovered_at: Mapped[str]
    source_url: Mapped[str]
    evidence_snippet: Mapped[str]
    verified: Mapped[bool]
    verification_status: Mapped[str]
    why_it_matters: Mapped[str]
    business_area: Mapped[str]
    type: Mapped[str]
    suggested_action: Mapped[str]
    suggested_owner: Mapped[str]
    urgency: Mapped[int]
    relevance: Mapped[int]
    impact: Mapped[int]
    credibility: Mapped[int]
    recency: Mapped[int]
    novelty: Mapped[int]
    rank_score: Mapped[float]
    rank_explanation: Mapped[str]
    reliability: Mapped[int]
    evidence_strength: Mapped[int]
    strategic_relevance: Mapped[int]
    interpretation_flag: Mapped[bool]


class Brief(Base):
    __tablename__ = "briefs"
    __table_args__ = (UniqueConstraint("company_id", "week"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"))
    week: Mapped[date]
    markdown: Mapped[str]
    created_at: Mapped[str] = mapped_column(default=utc_now)
    updated_at: Mapped[str] = mapped_column(default=utc_now)


class Action(Base):
    __tablename__ = "actions"
    __table_args__ = (UniqueConstraint("brief_id", "signal_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    brief_id: Mapped[int] = mapped_column(ForeignKey("briefs.id", ondelete="CASCADE"))
    signal_id: Mapped[int] = mapped_column(ForeignKey("signals.id", ondelete="CASCADE"))
    action: Mapped[str]
    owner: Mapped[str]
    priority: Mapped[str]
    reason: Mapped[str]
    status: Mapped[str] = mapped_column(server_default="open")


class Settings(Base):
    __tablename__ = "settings"

    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), primary_key=True)
    timezone: Mapped[str] = mapped_column(server_default="UTC")
    briefing_time: Mapped[str] = mapped_column(server_default="09:00")
    monitoring_hours: Mapped[int] = mapped_column(server_default="0")
    source_refresh_days: Mapped[int] = mapped_column(server_default="0")
    audit_day: Mapped[int] = mapped_column(server_default="1")
    audit_every_months: Mapped[int] = mapped_column(server_default="1")


class JobRun(Base):
    __tablename__ = "job_runs"
    __table_args__ = (
        UniqueConstraint("company_id", "job", "slot"),
        Index("uq_active_job", "company_id", unique=True, sqlite_where=text("status = 'running'")),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), index=True)
    job: Mapped[str]
    trigger: Mapped[str]
    slot: Mapped[str | None]
    status: Mapped[str] = mapped_column(server_default="running")
    started: Mapped[str] = mapped_column(default=utc_now)
    finished: Mapped[str | None]
    error: Mapped[str | None]
    details: Mapped[dict] = mapped_column(JSON, default=dict)
