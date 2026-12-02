"""Editable company profile and research runs."""

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request, Response
from sqlalchemy import literal, select, text, update
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session

from app.api.companies import CurrentCompany, DB
from app.api.schemas import FactOut, ProfileIn, ProfileOut, ResearchRunOut
from app.models.discovery import Company, ProfileFact, ResearchRun
from app.services.research import fact_key, start_research

router = APIRouter(prefix="/companies/{company_id}", tags=["profile and research"])


def profile_rows(db: Session, company_id: int) -> list[ProfileFact]:
    return list(db.scalars(select(ProfileFact).where(ProfileFact.company_id == company_id).order_by(ProfileFact.id)))


@router.get("/profile")
def get_profile(company: CurrentCompany, db: DB) -> ProfileOut:
    return ProfileOut(version=company.context_version,
                      facts=[FactOut.model_validate(row) for row in profile_rows(db, company.id)])


@router.put("/profile")
def edit_profile(data: ProfileIn, company: CurrentCompany, db: DB) -> ProfileOut:
    labels = {fact_key(fact.fact) for fact in data.facts}
    supplied_ids = [fact.id for fact in data.facts if fact.id is not None]
    if len(labels) != len(data.facts) or len(set(supplied_ids)) != len(supplied_ids):
        raise HTTPException(422, "Each profile fact must have a distinct label and ID.")
    version = db.execute(update(Company).where(Company.id == company.id, Company.context_version == data.version)
                         .values(context_version=Company.context_version + 1).returning(Company.context_version))
    current_version = version.scalar_one_or_none()
    if current_version is None:
        raise HTTPException(409, "Company context changed. Refresh the profile and reapply your edits.")

    existing = {row.id: row for row in profile_rows(db, company.id)}
    for fact in data.facts:
        values = fact.model_dump(exclude={"id"})
        if fact.id is None:
            db.add(ProfileFact(company_id=company.id, manually_edited=True, **values))
            continue
        row = existing.pop(fact.id, None)
        if row is None:
            raise HTTPException(422, "A profile fact does not belong to this company.")
        if (fact.status == row.status == "VERIFIED" and row.value != fact.value
                and row.source_url == fact.source_url and row.evidence_snippet == fact.evidence_snippet):
            raise HTTPException(422, "Update the citation or set the edited claim to User-provided or Assumption.")
        if any(getattr(row, key) != value for key, value in values.items() if key != "use_for_discovery"):
            row.manually_edited = True
        for key, value in values.items():
            setattr(row, key, value)
    for omitted in existing.values():
        db.delete(omitted)
    db.commit()
    return ProfileOut(version=current_version, facts=[FactOut.model_validate(row) for row in profile_rows(db, company.id)])


@router.post("/research-runs", response_model=ResearchRunOut, status_code=202)
def queue_research(company: CurrentCompany, db: DB, tasks: BackgroundTasks, request: Request,
                   response: Response, initial_only: bool = False) -> ResearchRunOut:
    previous = select(ResearchRun).where(ResearchRun.company_id == company.id)
    if initial_only:
        statement = insert(ResearchRun).from_select(
            [ResearchRun.company_id], select(literal(company.id)).where(~previous.exists()),
        )
    else:
        statement = insert(ResearchRun).values(company_id=company.id)
    statement = statement.on_conflict_do_nothing(
        index_elements=[ResearchRun.company_id], index_where=text("status = 'running'"),
    ).returning(ResearchRun)
    run = db.scalars(statement).first()
    if run is None:
        if initial_only:
            response.status_code = 200
            return ResearchRunOut.model_validate(db.scalars(previous.order_by(ResearchRun.id.desc()).limit(1)).one())
        raise HTTPException(409, "Research is already running for this company.")
    result = ResearchRunOut.model_validate(run)
    db.commit()
    tasks.add_task(start_research, request.app.state.engine, result.id, company.name, company.website)
    return result


@router.get("/research-runs", response_model=list[ResearchRunOut])
def research_history(company: CurrentCompany, db: DB) -> list[ResearchRun]:
    statement = select(ResearchRun).where(ResearchRun.company_id == company.id).order_by(ResearchRun.id.desc()).limit(10)
    return list(db.scalars(statement))
