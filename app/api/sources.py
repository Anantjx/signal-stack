"""Discovery runs, candidate listings, source decisions and internal uploads."""

from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, File, Form, HTTPException, Request, UploadFile
from sqlalchemy import select, text, update
from sqlalchemy.dialects.sqlite import insert

from app.api.companies import CurrentCompany, DB, public_context
from app.api.schemas import CompetitorOut, DiscoveryRunOut, ManualSource, SourceDecision, SourceEventOut, SourceOut
from app.models.discovery import Competitor, DiscoveryRun, Source, SourceStatusEvent, utc_now
from app.services.discovery import run_discovery
from app.services.sources import SourceDraft, save_source
from app.services.uploads import MAX_UPLOAD_BYTES, UploadError, extract_upload, save_upload

router = APIRouter(prefix="/companies/{company_id}", tags=["discovery and sources"])


@router.post("/discovery-runs", response_model=DiscoveryRunOut, status_code=202)
def start_discovery(company: CurrentCompany, db: DB, tasks: BackgroundTasks, request: Request) -> DiscoveryRunOut:
    context = public_context(company, db)
    if not context["profile_facts"] and not context["interview_answers"]:
        raise HTTPException(422, "Mark relevant profile facts or interview answers for public discovery first.")
    statement = insert(DiscoveryRun).values(company_id=company.id).on_conflict_do_nothing(
        index_elements=[DiscoveryRun.company_id], index_where=text("status = 'running'"),
    ).returning(DiscoveryRun)
    run = db.scalars(statement).first()
    if run is None:
        raise HTTPException(409, "Discovery is already running for this company.")
    result = DiscoveryRunOut.model_validate(run)
    db.commit()
    tasks.add_task(run_discovery, request.app.state.engine, request.app.state.search, result.id, context)
    return result


@router.get("/discovery-runs", response_model=list[DiscoveryRunOut])
def list_discovery_runs(company: CurrentCompany, db: DB) -> list[DiscoveryRun]:
    return list(db.scalars(select(DiscoveryRun).where(DiscoveryRun.company_id == company.id)
                           .order_by(DiscoveryRun.id.desc()).limit(10)))


@router.get("/competitors", response_model=list[CompetitorOut])
def list_competitors(company: CurrentCompany, db: DB) -> list[Competitor]:
    return list(db.scalars(select(Competitor).join(Source, Source.id == Competitor.source_id)
                           .where(Competitor.company_id == company.id, Source.status.not_in(("removed", "dead")))
                           .order_by(Competitor.reason.startswith("Unverified search listing. "), Competitor.id.desc())
                           .limit(10)))


@router.get("/sources", response_model=list[SourceOut])
def list_sources(company: CurrentCompany, db: DB) -> list[Source]:
    return list(db.scalars(select(Source).where(Source.company_id == company.id).order_by(
        Source.category, Source.specific_score.desc(), Source.credible_score.desc(), Source.recent_score.desc(), Source.id,
    )))


@router.post("/sources", response_model=SourceOut)
def add_source(data: ManualSource, company: CurrentCompany, db: DB) -> Source:
    source = save_source(db, company.id, SourceDraft(
        data.category, data.url, data.title,
        f"User-supplied reason: {data.reason}. Specificity, publication date and credibility are unchecked.",
        "Manual entry",
    ))
    db.commit()
    return source


@router.post("/uploads", response_model=SourceOut)
def upload_internal(company: CurrentCompany, db: DB, file: Annotated[UploadFile, File()],
                    reason: Annotated[str, Form(max_length=600)] = "") -> Source:
    data = file.file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "Choose a file up to 5 MB.")
    try:
        extracted = extract_upload(file.filename or "", data)
    except UploadError as error:
        raise HTTPException(422, str(error)) from error
    source = save_upload(db, company.id, extracted, reason.strip())
    db.commit()
    return source


def company_source(source_id: int, company: CurrentCompany, db: DB) -> Source:
    source = db.scalars(select(Source).where(Source.id == source_id, Source.company_id == company.id)).first()
    if source is None:
        raise HTTPException(404, "Source not found.")
    return source


@router.patch("/sources/{source_id}", response_model=SourceOut)
def decide_source(source_id: int, decision: SourceDecision, company: CurrentCompany, db: DB) -> Source:
    changed = db.execute(update(Source).where(
        Source.id == source_id, Source.company_id == company.id, Source.status != decision.status,
    ).values(status=decision.status).returning(Source.id)).scalar_one_or_none()
    source = company_source(source_id, company, db)
    if changed is not None:
        db.add(SourceStatusEvent(source_id=source_id, status=decision.status, changed_at=utc_now()))
    db.commit()
    return source


@router.get("/sources/{source_id}/history", response_model=list[SourceEventOut])
def source_history(source_id: int, company: CurrentCompany, db: DB) -> list[SourceStatusEvent]:
    source = company_source(source_id, company, db)
    return list(db.scalars(select(SourceStatusEvent).where(SourceStatusEvent.source_id == source.id)
                           .order_by(SourceStatusEvent.id.desc())))
