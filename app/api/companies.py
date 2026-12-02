"""Company setup and editable inputs used by source discovery."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session

from app.api.schemas import CompanyIn, CompanyOut
from app.db import get_db
from app.models.discovery import Company, InterviewTurn, ProfileFact

router = APIRouter(prefix="/companies", tags=["company context"])
DB = Annotated[Session, Depends(get_db)]


def require_company(company_id: int, db: DB) -> Company:
    company = db.get(Company, company_id)
    if company is None:
        raise HTTPException(404, "Company not found.")
    return company


CurrentCompany = Annotated[Company, Depends(require_company)]


@router.get("")
def list_companies(db: DB) -> list[CompanyOut]:
    return [CompanyOut.model_validate(company) for company in db.scalars(select(Company).order_by(Company.name))]


@router.post("", response_model=CompanyOut, status_code=201)
def create_company(data: CompanyIn, db: DB, response: Response, reuse_existing: bool = False) -> Company:
    statement = insert(Company).values(**data.model_dump()).on_conflict_do_nothing(index_elements=[Company.website])
    if db.execute(statement).rowcount == 0:
        if not reuse_existing:
            raise HTTPException(409, "A company with that website already exists.")
        response.status_code = 200
    company = db.scalars(select(Company).where(Company.website == data.website)).one()
    db.commit()
    return company


def public_context(company: Company, db: Session) -> dict:
    """Snapshot only opted-in data; uploads and private answers never enter search prompts."""
    fact_query = select(ProfileFact).where(ProfileFact.company_id == company.id, ProfileFact.use_for_discovery.is_(True))
    turn_query = select(InterviewTurn).where(
        InterviewTurn.company_id == company.id, InterviewTurn.use_for_discovery.is_(True),
        InterviewTurn.skipped.is_(False), InterviewTurn.answer.is_not(None),
    ).order_by(InterviewTurn.order)
    facts = [{"fact": row.fact, "value": row.value, "status": row.status} for row in db.scalars(fact_query)]
    turns = [{"area": row.area, "question": row.question, "answer": row.answer} for row in db.scalars(turn_query)]
    focus = next((fact["value"] for fact in facts if fact["fact"].casefold() == "monitoring focus"), "")
    return {"name": company.name, "website": company.website, "profile_facts": facts,
            "interview_answers": turns, "monitoring_focus": focus}
