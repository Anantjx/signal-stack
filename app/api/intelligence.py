"""Query the feed and audit trail, export briefs, and manage operations."""

from datetime import date
from hmac import compare_digest
import os
from typing import Annotated, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Header, HTTPException, Query, Request, Response
from pydantic import Field, field_validator
from sqlalchemy import select, update
from sqlalchemy.dialects.sqlite import insert

from app.api.companies import CurrentCompany, DB
from app.api.schemas import Input
from app.models.discovery import Category, Document, Source
from app.models.intelligence import Action, Brief, CrawlRun, CrawlSourceResult, DocumentObservation, JobRun, Settings, Signal
from app.services.briefs import brief_pdf
from app.services.jobs import Job, claim_job

router = APIRouter(prefix="/companies/{company_id}", tags=["intelligence and operations"])
schedule = APIRouter(tags=["scheduler"])


def public_fields(record, *exclude: str) -> dict:
    return {column.key: getattr(record, column.key) for column in record.__table__.columns if column.key not in exclude}


class SettingsIn(Input):
    timezone: str = Field(default="UTC", max_length=80)
    briefing_time: str = Field(default="09:00", pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")
    monitoring_hours: int = Field(default=0, ge=0, le=168)
    source_refresh_days: int = Field(default=0, ge=0, le=90)
    audit_day: int = Field(default=1, ge=1, le=28)
    audit_every_months: int = Field(default=1, ge=1, le=12)

    @field_validator("timezone")
    @classmethod
    def valid_zone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as error:
            raise ValueError("Use an IANA timezone such as Asia/Kolkata or America/New_York.") from error
        return value


class ActionEdit(Input):
    status: Literal["open", "in_progress", "done", "dismissed"]
    owner: str = Field(min_length=1, max_length=160)


@router.get("/signals")
def feed(company: CurrentCompany, db: DB, category: Category | None = None,
         type: Literal["opportunity", "threat", "neutral"] | None = None, verified: bool | None = None,
         competitor: Annotated[str | None, Query(max_length=120)] = None,
         since: date | None = None, until: date | None = None,
         q: Annotated[str | None, Query(max_length=100)] = None,
         min_rank: Annotated[int, Query(ge=0, le=100)] = 0,
         min_relevance: Annotated[int, Query(ge=0, le=100)] = 0,
         min_impact: Annotated[int, Query(ge=0, le=100)] = 0,
         sort: Literal["rank", "newest"] = "rank",
         offset: Annotated[int, Query(ge=0)] = 0, limit: Annotated[int, Query(ge=1, le=100)] = 30) -> dict:
    if since and until and since > until:
        raise HTTPException(422, "The end date must be on or after the start date.")
    statement = select(Signal, Source.url).join(Source, Source.id == Signal.source_id).where(
        Signal.company_id == company.id, Signal.rank_score >= min_rank, Source.status == "approved",
        Signal.relevance >= min_relevance, Signal.impact >= min_impact,
    )
    filters = {Signal.category: category, Signal.type: type, Signal.verified: verified, Signal.competitor: competitor}
    for column, value in filters.items():
        if value is not None:
            statement = statement.where(column == value)
    if since:
        statement = statement.where(Signal.discovered_at >= since.isoformat())
    if until:
        statement = statement.where(Signal.discovered_at <= f"{until.isoformat()}T23:59:59+00:00")
    if q:
        statement = statement.where(Signal.title.icontains(q, autoescape=True) |
                                    Signal.what_happened.icontains(q, autoescape=True) |
                                    Signal.why_it_matters.icontains(q, autoescape=True))
    order = Signal.rank_score.desc() if sort == "rank" else Signal.discovered_at.desc()
    rows = db.execute(statement.order_by(order, Signal.id.desc()).offset(offset).limit(limit + 1)).all()
    return {"items": [{**public_fields(signal, "company_id"), "approved_source_url": url}
                      for signal, url in rows[:limit]], "has_more": len(rows) > limit}


@router.get("/document-history")
def document_history(company: CurrentCompany, db: DB, source_id: int | None = None,
                     offset: Annotated[int, Query(ge=0)] = 0,
                     limit: Annotated[int, Query(ge=1, le=100)] = 50) -> dict:
    query = select(DocumentObservation, Source.status).join(Source, Source.id == DocumentObservation.source_id).where(
        Source.company_id == company.id,
    )
    if source_id is not None:
        query = query.where(Source.id == source_id)
    rows = db.execute(query.order_by(DocumentObservation.id.desc()).offset(offset).limit(limit + 1)).all()
    return {"items": [{**public_fields(obs), "source_status": status} for obs, status in rows[:limit]],
            "has_more": len(rows) > limit}


@router.get("/documents/{document_id}")
def document_version(document_id: int, company: CurrentCompany, db: DB) -> dict:
    row = db.scalar(select(Document).where(Document.company_id == company.id, Document.id == document_id))
    if row is None:
        raise HTTPException(404, "Document version not found.")
    return public_fields(row, "company_id")


@router.get("/crawl-runs")
def crawl_history(company: CurrentCompany, db: DB) -> list[dict]:
    return [public_fields(run, "company_id") for run in db.scalars(select(CrawlRun).where(
        CrawlRun.company_id == company.id,
    ).order_by(CrawlRun.id.desc()).limit(30))]


@router.get("/crawl-runs/{run_id}/sources")
def crawl_sources(run_id: int, company: CurrentCompany, db: DB) -> list[dict]:
    run = db.scalar(select(CrawlRun).where(CrawlRun.company_id == company.id, CrawlRun.id == run_id))
    if run is None:
        raise HTTPException(404, "Crawl run not found.")
    results = db.execute(select(CrawlSourceResult, Source.title, Source.url).join(Source).where(
        CrawlSourceResult.run_id == run_id,
    ).order_by(CrawlSourceResult.id))
    return [{**public_fields(result), "title": title, "url": url} for result, title, url in results]


@router.get("/briefs")
def list_briefs(company: CurrentCompany, db: DB) -> list[dict]:
    rows = db.scalars(select(Brief).where(Brief.company_id == company.id).order_by(Brief.week.desc()).limit(52))
    return [public_fields(row, "company_id", "markdown") for row in rows]


def _brief(brief_id: int, company_id: int, db: DB) -> Brief:
    row = db.scalar(select(Brief).where(Brief.company_id == company_id, Brief.id == brief_id))
    if row is None:
        raise HTTPException(404, "Brief not found.")
    return row


@router.get("/briefs/{brief_id}")
def get_brief(brief_id: int, company: CurrentCompany, db: DB) -> dict:
    brief = _brief(brief_id, company.id, db)
    actions = db.scalars(select(Action).where(Action.brief_id == brief.id).order_by(Action.id))
    return {**public_fields(brief, "company_id"), "actions": [public_fields(action) for action in actions]}


@router.get("/briefs/{brief_id}/export/{file_type}")
def export_brief(brief_id: int, file_type: Literal["md", "pdf"], company: CurrentCompany, db: DB) -> Response:
    brief = _brief(brief_id, company.id, db)
    content = brief_pdf(brief.markdown) if file_type == "pdf" else brief.markdown
    return Response(content, media_type="application/pdf" if file_type == "pdf" else "text/markdown",
                    headers={"Content-Disposition": f'attachment; filename="monday-brief-{brief.week}.{file_type}"'})


@router.patch("/briefs/{brief_id}/actions/{action_id}")
def update_action(brief_id: int, action_id: int, edit: ActionEdit, company: CurrentCompany, db: DB) -> dict:
    _brief(brief_id, company.id, db)
    row = db.scalar(update(Action).where(Action.brief_id == brief_id, Action.id == action_id)
                    .values(**edit.model_dump()).returning(Action))
    if row is None:
        raise HTTPException(404, "Action not found in this brief.")
    db.commit()
    return public_fields(row)


@router.get("/settings", response_model=SettingsIn)
def get_settings(company: CurrentCompany, db: DB) -> dict:
    row = db.get(Settings, company.id)
    return public_fields(row, "company_id") if row else SettingsIn().model_dump()


@router.put("/settings", response_model=SettingsIn)
def save_settings(settings: SettingsIn, company: CurrentCompany, db: DB) -> SettingsIn:
    data = settings.model_dump()
    db.execute(insert(Settings).values(company_id=company.id, **data)
               .on_conflict_do_update(index_elements=[Settings.company_id], set_=data))
    db.commit()
    return settings


@router.get("/job-runs")
def job_history(company: CurrentCompany, db: DB, job: Job | None = None) -> list[dict]:
    statement = select(JobRun).where(JobRun.company_id == company.id)
    if job is not None:
        statement = statement.where(JobRun.job == job)
    return [public_fields(run, "company_id") for run in db.scalars(statement.order_by(JobRun.id.desc()).limit(30))]


@router.post("/job-runs/{job}", status_code=202)
def run_job(job: Job, company: CurrentCompany, db: DB, request: Request) -> dict:
    run_id = claim_job(db, company.id, job, "manual")
    if run_id is None:
        raise HTTPException(409, "Another job is already queued or running for this company.")
    db.commit()
    request.app.state.jobs.submit(run_id)
    return {"id": run_id, "status": "running"}


@schedule.post("/scheduled/dispatch", status_code=202, include_in_schema=False)
def backup_dispatch(request: Request, authorization: Annotated[str, Header()] = "") -> dict:
    token = os.getenv("SIGNAL_STACK_SCHEDULER_TOKEN", "")
    if not token:
        raise HTTPException(404, "Backup scheduler is disabled.")
    if not compare_digest(authorization.encode(), f"Bearer {token}".encode()):
        raise HTTPException(401, "Invalid scheduler token.")
    return {"queued": request.app.state.jobs.dispatch("github-actions")}
