"""Build sample briefs from manually reviewed, previously crawled public evidence.

Run as python -m demo.review_demo. This script only uses demo/signal_stack.sqlite3.
"""

import argparse
import csv

from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session

from app.crawler.company import collect_pages
from app.db import sqlite_engine
from app.models.discovery import Company, Competitor, Document, Source
from app.models.intelligence import AnalysisRecord, DocumentObservation, JobRun, Signal
from app.services.analysis import Candidate, _make_signal
from app.services.briefs import build_brief
from app.services.discovery import _name_words
from demo.run_demo import COMPANIES, DemoAPI, HERE


def rows(name: str) -> list[dict[str, str]]:
    with (HERE / f"{name}.csv").open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def review_profiles(api: DemoAPI) -> None:
    facts = rows("profile_facts")
    for name, (website, _) in COMPANIES.items():
        path = f"{api.company(name)}/profile"
        pages, _ = collect_pages(website)
        profile = api.get(path)
        current = {row["fact"]: {k: v for k, v in row.items() if k != "manually_edited"}
                   for row in profile["facts"]}
        for row in facts:
            if row["company"] != name:
                continue
            label, quote = row["fact"], row["quote"]
            page = next((page for page in pages if quote in page.text), None)
            if page is None:
                raise ValueError(f"{name}: official site no longer contains the reviewed excerpt for {label}")
            current[label] = {"id": current.get(label, {}).get("id"), "fact": label, "value": quote,
                              "status": "VERIFIED", "source_url": page.url, "evidence_snippet": quote,
                              "use_for_discovery": True}
        api.request("PUT", path, json={"version": profile["version"], "facts": list(current.values())})
        print(f"{name}: saved verified public profile excerpts through FastAPI")


def crawled_rows(session: Session, company_id: int) -> list[tuple]:
    return list(session.execute(select(Document, DocumentObservation, Source).join(
        DocumentObservation, DocumentObservation.document_id == Document.id,
    ).join(Source, Source.id == DocumentObservation.source_id).where(
        Document.company_id == company_id, Source.status == "approved", DocumentObservation.kind == "html",
        DocumentObservation.observed_hash == Document.content_hash,
    ).order_by(DocumentObservation.id.desc())))


def save_reviews(engine) -> dict[str, tuple[int, set[int]]]:
    result = {}
    decisions = rows("reviews")
    competitors = rows("competitors")
    with Session(engine) as session, session.begin():
        session.connection().exec_driver_sql("BEGIN IMMEDIATE")
        if session.scalar(select(JobRun.id).where(JobRun.status == "running",
                                                  JobRun.job.in_(("analysis", "monitor", "brief"))).limit(1)):
            raise RuntimeError("Wait for active analysis or brief jobs before applying evidence review.")
        for name, (website, _) in COMPANIES.items():
            company_id = session.scalar(select(Company.id).where(Company.website == website))
            signal_ids: set[int] = set()
            result[name] = (company_id, signal_ids)
            crawled = crawled_rows(session, company_id)
            if name == "MeetUniversity":
                comparison = next((row for row in crawled if row[1].url ==
                                   "https://yocket.com/blog/best-study-abroad-consultants-in-india"), None)
                if comparison is None:
                    raise ValueError("A fetched, approved copy of the Yocket comparison is required.")
                doc, observation, source = comparison
                for row in competitors:
                    if row["quote"] not in doc.text:
                        raise ValueError(f"Competitor evidence changed: {row['name']}")
                    data = dict(source_id=source.id, name=row["name"], url=observation.url, type=row["type"],
                                reason=f"Reviewed public listing: {row['reason']}", evidence_snippet=row["quote"],
                                published_at=observation.published_at)
                    session.execute(insert(Competitor).values(company_id=company_id, name_key=_name_words(row["name"]),
                                    **data).on_conflict_do_update(index_elements=[Competitor.company_id,
                                                                                Competitor.name_key], set_=data))
            names = list(session.scalars(select(Competitor.name).where(Competitor.company_id == company_id)))
            reviewed_ids = set()
            for row in decisions:
                if row["company"] != name:
                    continue
                match = next((item for item in crawled
                              if item[1].url == row["url"] and row["quote"] in item[0].text), None)
                if match is None:
                    raise ValueError(f"{name}: reviewed quote not found in approved crawl of {row['url']}")
                document = match[0]
                if document.id in reviewed_ids:
                    raise ValueError(f"{name}: multiple decisions about document {document.id}")
                reviewed_ids.add(document.id)
                candidate = Candidate(document_id=document.id, significant=True, evidence_quote=row["quote"], event_date="",
                                      why_it_matters=row["interpretation"], business_area=row["area"], type=row["type"],
                                      urgency=int(row["urgency"]), relevance=int(row["relevance"]), impact=int(row["impact"]),
                                      suggested_action=row["action"], suggested_owner=row["owner"])
                signal = _make_signal(candidate, match, names)
                signal.title = row["title"]
                signal.rank_explanation = f"Manually reviewed demo evidence. {signal.rank_explanation}"
                data = {col.key: getattr(signal, col.key) for col in Signal.__table__.columns if col.key != "id"}
                signal_id = session.execute(insert(Signal).values(**data).on_conflict_do_update(
                    index_elements=[Signal.document_id], set_=data).returning(Signal.id)).scalar_one()
                signal_ids.add(signal_id)
                session.execute(insert(AnalysisRecord).values(document_id=document.id, status="significant")
                                .on_conflict_do_update(index_elements=[AnalysisRecord.document_id],
                                                       set_={"status": "significant"}))
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profiles", action="store_true", help="Refresh manually verified profile excerpts over FastAPI.")
    parser.add_argument("--api", default="http://127.0.0.1:8001")
    args = parser.parse_args()
    if args.profiles:
        review_profiles(DemoAPI(args.api))
        return
    path = HERE / "signal_stack.sqlite3"
    if not path.is_file():
        parser.error(f"Run the demo crawl first to populate {path}.")
    engine = sqlite_engine(path)
    for name, (company_id, signal_ids) in save_reviews(engine).items():
        note = ("Sample uses manually reviewed public evidence and includes standing guidance relevant to current decisions. "
                "No internal records or founder interview were available. Check Settings for crawl and analysis failures.")
        brief_id = build_brief(engine, company_id, "UTC", note, reviewed_signal_ids=signal_ids)
        print(f"{name}: generated reviewed sample brief {brief_id}")


if __name__ == "__main__":
    main()
