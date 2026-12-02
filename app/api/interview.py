"""Persist an adaptive interview one question at a time."""

from fastapi import APIRouter, HTTPException
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.api.companies import CurrentCompany, DB
from app.api.profile import profile_rows
from app.api.schemas import InterviewOut, TurnAnswer, TurnOut
from app.llm.llm import LLMError, from_env
from app.models.discovery import Company, InterviewTurn
from app.services.interview import TOTAL_TURNS, next_question

router = APIRouter(prefix="/companies/{company_id}/interview", tags=["interview"])


def snapshot(db: Session, company_id: int) -> InterviewOut:
    rows = db.scalars(select(InterviewTurn).where(InterviewTurn.company_id == company_id).order_by(InterviewTurn.order))
    turns = [TurnOut.model_validate(row) for row in rows]
    answered = sum(turn.answer is not None or turn.skipped for turn in turns)
    return InterviewOut(turns=turns, answered_or_skipped=answered, total=TOTAL_TURNS, complete=answered == TOTAL_TURNS)


@router.get("")
def get_interview(company: CurrentCompany, db: DB) -> InterviewOut:
    return snapshot(db, company.id)


@router.post("/next")
def generate_next(company: CurrentCompany, db: DB) -> InterviewOut:
    company_id = company.id
    version = company.context_version
    state = snapshot(db, company_id)
    if state.complete or len(state.turns) != state.answered_or_skipped:
        return state

    info = {"name": company.name, "website": company.website}
    profile = [{"fact": row.fact, "value": row.value, "status": row.status} for row in profile_rows(db, company_id)]
    history = [turn.model_dump(exclude={"id", "use_for_discovery"}) for turn in state.turns]
    db.rollback()  # Release the read connection while waiting for the model.
    try:
        question = next_question(from_env(), info, profile, history)
    except LLMError as error:
        raise HTTPException(502, str(error)) from error

    changed = db.execute(update(Company).where(Company.id == company_id, Company.context_version == version)
                         .values(context_version=Company.context_version + 1)).rowcount
    if changed == 0:
        db.rollback()
        current = snapshot(db, company_id)
        if current.complete or len(current.turns) != current.answered_or_skipped:
            return current
        raise HTTPException(409, "Company context changed during generation. Generate the next question again.")

    db.add(InterviewTurn(company_id=company_id, order=len(history) + 1, question=question.question,
                         area=question.area, follow_up_to=question.follow_up_to or None, skipped=False,
                         use_for_discovery=False))
    db.commit()
    return snapshot(db, company_id)


@router.put("/{order}/answer")
def save_answer(order: int, data: TurnAnswer, company: CurrentCompany, db: DB) -> InterviewOut:
    company_id = company.id
    statement = update(InterviewTurn).where(InterviewTurn.company_id == company_id, InterviewTurn.order == order)
    values = data.model_dump()
    if data.skipped:
        values["use_for_discovery"] = False
    elif data.use_for_discovery is None:
        values.pop("use_for_discovery")
    if db.execute(statement.values(**values)).rowcount != 1:
        raise HTTPException(404, "Interview question not found.")
    db.execute(update(Company).where(Company.id == company_id).values(context_version=Company.context_version + 1))
    db.commit()
    return snapshot(db, company_id)
