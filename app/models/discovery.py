"""Persistent company context, discovery metadata and review decisions."""

from datetime import UTC, date, datetime
from typing import Literal

from sqlalchemy import JSON, CheckConstraint, ForeignKey, Index, String, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base

PublicCategory = Literal["Customers", "Competitors", "Market"]
Category = Literal["Customers", "Competitors", "Market", "Internal"]
FactStatus = Literal["VERIFIED", "ASSUMPTION", "USER_PROVIDED"]
SourceStatus = Literal["discovered", "approved", "removed", "dead"]
InterviewArea = Literal["business", "customers", "competitors", "market", "growth", "internal", "decisions"]


def utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class Company(Base):
    __tablename__ = "companies"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str]
    website: Mapped[str] = mapped_column(unique=True)
    context_version: Mapped[int] = mapped_column(server_default="0")


class ProfileFact(Base):
    __tablename__ = "profile_facts"
    __table_args__ = (
        CheckConstraint("status IN ('VERIFIED', 'ASSUMPTION', 'USER_PROVIDED')"),
        CheckConstraint("status != 'VERIFIED' OR source_url IS NOT NULL"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), index=True)
    fact: Mapped[str]
    value: Mapped[str]
    status: Mapped[str]
    source_url: Mapped[str | None]
    evidence_snippet: Mapped[str | None]
    manually_edited: Mapped[bool] = mapped_column(server_default=text("1"))
    use_for_discovery: Mapped[bool]


class InterviewTurn(Base):
    __tablename__ = "interview_turns"
    __table_args__ = (
        UniqueConstraint("company_id", "order"),
        CheckConstraint('"order" BETWEEN 1 AND 10'),
        CheckConstraint('follow_up_to IS NULL OR (follow_up_to >= 1 AND follow_up_to < "order")'),
        CheckConstraint("NOT skipped OR answer IS NULL"),
        CheckConstraint("area IN ('business', 'customers', 'competitors', 'market', 'growth', 'internal', 'decisions')"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"))
    question: Mapped[str]
    area: Mapped[str]
    follow_up_to: Mapped[int | None]
    answer: Mapped[str | None]
    skipped: Mapped[bool]
    order: Mapped[int]
    use_for_discovery: Mapped[bool]


class ResearchRun(Base):
    __tablename__ = "research_runs"
    __table_args__ = (
        Index("uq_active_research", "company_id", unique=True, sqlite_where=text("status = 'running'")),
        Index("ix_research_runs_company_id", "company_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"))
    status: Mapped[str] = mapped_column(server_default="running")
    started: Mapped[str] = mapped_column(default=utc_now)
    finished: Mapped[str | None]
    pages: Mapped[list[dict]] = mapped_column(JSON, default=list)
    error: Mapped[str | None]
    fact_count: Mapped[int] = mapped_column(server_default="0")


class Source(Base):
    __tablename__ = "sources"
    __table_args__ = (
        UniqueConstraint("company_id", "category", "url"),
        CheckConstraint("category IN ('Customers', 'Competitors', 'Market', 'Internal')"),
        CheckConstraint("status IN ('discovered', 'approved', 'removed', 'dead')"),
        CheckConstraint("specific_score BETWEEN 0 AND 5 AND recent_score BETWEEN 0 AND 5 "
                        "AND credible_score BETWEEN 0 AND 5"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"))
    category: Mapped[str]
    url: Mapped[str]
    title: Mapped[str]
    reason: Mapped[str]
    specific_score: Mapped[int]
    recent_score: Mapped[int]
    credible_score: Mapped[int]
    status: Mapped[str] = mapped_column(server_default="discovered")
    health: Mapped[str] = mapped_column(server_default="unchecked")
    last_checked: Mapped[str | None]
    origin: Mapped[str]
    publisher: Mapped[str | None]
    publisher_url: Mapped[str | None]
    evidence_snippet: Mapped[str | None]
    published_at: Mapped[date | None]
    discovered_at: Mapped[str] = mapped_column(default=utc_now)


class SourceStatusEvent(Base):
    __tablename__ = "source_status_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id", ondelete="CASCADE"), index=True)
    status: Mapped[str]
    changed_at: Mapped[str] = mapped_column(default=utc_now)


class Document(Base):
    __tablename__ = "documents"
    __table_args__ = (UniqueConstraint("company_id", "content_hash"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id", ondelete="CASCADE"), index=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"))
    url: Mapped[str]
    content_hash: Mapped[str] = mapped_column(String(64))
    text: Mapped[str]
    title: Mapped[str] = mapped_column(server_default="")
    evidence_snippet: Mapped[str] = mapped_column(server_default="")
    first_seen: Mapped[str] = mapped_column(default=utc_now)
    last_seen: Mapped[str] = mapped_column(default=utc_now)
    published_at: Mapped[date | None]


class Competitor(Base):
    __tablename__ = "competitors"
    __table_args__ = (UniqueConstraint("company_id", "name_key"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"))
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id", ondelete="CASCADE"))
    name: Mapped[str]
    name_key: Mapped[str]
    url: Mapped[str]
    type: Mapped[str]
    reason: Mapped[str]
    evidence_snippet: Mapped[str]
    published_at: Mapped[date | None]
    discovered_at: Mapped[str] = mapped_column(default=utc_now)


class DiscoveryRun(Base):
    __tablename__ = "discovery_runs"
    __table_args__ = (
        Index("uq_active_discovery", "company_id", unique=True, sqlite_where=text("status = 'running'")),
        Index("ix_discovery_runs_company_id", "company_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"))
    status: Mapped[str] = mapped_column(server_default="running")
    started: Mapped[str] = mapped_column(default=utc_now)
    finished: Mapped[str | None]
    plan: Mapped[dict] = mapped_column(JSON, default=dict)
    failures: Mapped[list[dict]] = mapped_column(JSON, default=list)
    source_count: Mapped[int] = mapped_column(server_default="0")
    competitor_count: Mapped[int] = mapped_column(server_default="0")
