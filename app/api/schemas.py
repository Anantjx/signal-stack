"""HTTP contracts for company context and the source review workflow."""

from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.crawler.urls import normalize_url
from app.models.discovery import Category, FactStatus, InterviewArea, PublicCategory, SourceStatus

ShortText = Annotated[str, Field(min_length=1, max_length=250)]
ContextText = Annotated[str, Field(min_length=1, max_length=600)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class CompanyIn(Input):
    name: ShortText
    website: str

    _website = field_validator("website")(normalize_url)


class CompanyOut(CompanyIn):
    id: int
    model_config = ConfigDict(from_attributes=True)


class FactIn(Input):
    id: int | None = None
    fact: ShortText
    value: ContextText
    status: FactStatus = "USER_PROVIDED"
    source_url: str | None = None
    evidence_snippet: ContextText | None = None
    use_for_discovery: bool = False
    model_config = ConfigDict(from_attributes=True)

    @model_validator(mode="after")
    def check_evidence(self) -> "FactIn":
        if self.source_url:
            self.source_url = normalize_url(self.source_url)
        else:
            self.source_url = None
        if self.status == "VERIFIED" and not self.source_url:
            raise ValueError("Verified profile facts require a source URL.")
        return self


class FactOut(FactIn):
    id: int
    manually_edited: bool


class ProfileIn(Input):
    version: int = Field(ge=0)
    facts: list[FactIn] = Field(max_length=40)


class ProfileOut(BaseModel):
    version: int
    facts: list[FactOut]


class ResearchRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    started: str
    status: Literal["running", "completed", "partial", "failed"]
    finished: str | None
    pages: list[dict[str, str]]
    error: str | None
    fact_count: int


class TurnAnswer(Input):
    answer: Annotated[str, Field(min_length=1, max_length=1200)] | None = None
    skipped: bool = False
    use_for_discovery: bool | None = None


    @model_validator(mode="after")
    def check_answer(self) -> "TurnAnswer":
        if self.skipped and self.answer is not None:
            raise ValueError("A skipped turn cannot contain an answer.")
        if not self.skipped and self.answer is None:
            raise ValueError("Enter an answer or mark the turn as skipped.")
        return self


class TurnOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    question: str
    area: InterviewArea
    follow_up_to: int | None
    order: int
    answer: str | None
    skipped: bool
    use_for_discovery: bool


class InterviewOut(BaseModel):
    turns: list[TurnOut]
    answered_or_skipped: int
    total: int
    complete: bool


class ManualSource(Input):
    category: PublicCategory
    url: str
    title: ShortText
    reason: ContextText

    _url = field_validator("url")(normalize_url)


class SourceDecision(Input):
    status: Literal["approved", "removed"]


class SourceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    category: Category
    url: str
    title: str
    reason: str
    specific_score: int
    recent_score: int
    credible_score: int
    status: SourceStatus
    health: str
    last_checked: str | None
    origin: str
    publisher: str | None
    publisher_url: str | None
    evidence_snippet: str | None
    published_at: date | None
    discovered_at: str


class SourceEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    status: SourceStatus
    changed_at: str


class CompetitorOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    source_id: int
    name: str
    url: str
    type: Literal["competitor", "substitute"]
    reason: str
    evidence_snippet: str
    published_at: date | None
    discovered_at: str


class DiscoveryRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    status: Literal["running", "completed", "partial", "failed"]
    started: str
    finished: str | None
    plan: dict
    failures: list[dict]
    source_count: int
    competitor_count: int
