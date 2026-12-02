"""Persist manual and scheduled work; reuse the same pipeline for every trigger."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from datetime import UTC, datetime, time, timedelta
import logging
from typing import Literal
from zoneinfo import ZoneInfo

from apscheduler.schedulers.background import BackgroundScheduler
from sqlalchemy import Engine, select, update
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session

from app.api.companies import public_context
from app.crawler.discovery import SearchProviders
from app.models.discovery import Company, DiscoveryRun, utc_now
from app.models.intelligence import CrawlRun, JobRun, Settings
from app.services.analysis import analyze_pending
from app.services.audit import source_audit
from app.services.briefs import build_brief
from app.services.crawling import claim_crawl, execute_crawl
from app.services.discovery import run_discovery

Job = Literal["crawl", "analysis", "monitor", "brief", "audit", "source-refresh"]
logger = logging.getLogger(__name__)


def claim_job(session: Session, company_id: int, job: Job, trigger: str, slot: str | None = None) -> int | None:
    return session.execute(insert(JobRun).values(company_id=company_id, job=job, trigger=trigger, slot=slot)
                           .on_conflict_do_nothing().returning(JobRun.id)).scalar_one_or_none()


def recover_jobs(engine: Engine) -> None:
    with Session(engine) as session, session.begin():
        for model in (JobRun, CrawlRun):
            session.execute(update(model).where(model.status == "running").values(
                status="failed", finished=utc_now(), error="The backend stopped before this run finished.",
            ))


def _crawl(engine: Engine, company_id: int, trigger: str, details: dict, notes: list[str]) -> str:
    with Session(engine) as session, session.begin():
        run_id = claim_crawl(session, company_id, trigger)
    if run_id is None:
        notes.append("A crawl is already running; no new crawl was started.")
        return "failed"
    status = execute_crawl(engine, run_id)
    with Session(engine) as session:
        row = session.get(CrawlRun, run_id)
        details["crawl"] = {"id": run_id, "status": status, "counts": row.counts}
        if row.error:
            notes.append(row.error)
        if row.counts.get("sources_deferred"):
            notes.append("The crawl budget left some approved sources for a later run.")
    return status


def _refresh(engine: Engine, company_id: int, search: SearchProviders, details: dict, notes: list[str]) -> str:
    with Session(engine) as session, session.begin():
        context = public_context(session.get(Company, company_id), session)
        if not context["profile_facts"] and not context["interview_answers"]:
            details["discovery"] = {"status": "skipped"}
            notes.append("Source discovery needs profile facts or interview answers selected for public discovery.")
            return "skipped"
        run_id = session.execute(insert(DiscoveryRun).values(company_id=company_id)
                                 .on_conflict_do_nothing().returning(DiscoveryRun.id)).scalar_one_or_none()
    if run_id is None:
        notes.append("Source discovery is already running.")
        return "skipped"
    run_discovery(engine, search, run_id, context)
    with Session(engine) as session:
        row = session.get(DiscoveryRun, run_id)
        details["discovery"] = {"id": run_id, "status": row.status, "source_count": row.source_count,
                                "failures": row.failures}
        if row.failures:
            notes.append("Source discovery did not complete every search. See discovery failures.")
        return row.status


def execute_job(engine: Engine, search: SearchProviders, run_id: int) -> None:
    notes: list[str] = []
    details: dict = {}
    failed = False
    try:
        with Session(engine) as session:
            run = session.get(JobRun, run_id)
            company_id, job, trigger = run.company_id, run.job, run.trigger
            settings = session.get(Settings, company_id)
            timezone = settings.timezone if settings else "UTC"
        if job in {"crawl", "monitor", "brief", "audit"}:
            crawl_status = _crawl(engine, company_id, trigger, details, notes)
            failed = job == "crawl" and crawl_status == "failed"
        if job in {"analysis", "monitor", "brief"}:
            analysis = analyze_pending(engine, company_id)
            details["analysis"] = asdict(analysis)
            notes.extend(analysis.errors)
            if analysis.deferred:
                notes.append(f"{analysis.deferred} document(s) remain outside this run's analysis budget.")
            if analysis.private_skipped:
                notes.append(f"{analysis.private_skipped} internal document(s) need a local Ollama model.")
            failed = job == "analysis" and bool(analysis.errors) and not (analysis.significant or analysis.ignored)
        if job == "brief":
            details["brief_id"] = build_brief(engine, company_id, timezone, " ".join(notes) or None)
        if job in {"audit", "source-refresh"}:
            refresh_status = _refresh(engine, company_id, search, details, notes)
            failed = job == "source-refresh" and refresh_status == "failed"
        if job == "audit":
            details["report"] = source_audit(engine, company_id)
    except Exception:
        logger.exception("Job %s failed", run_id)
        notes.append("Unexpected job failure. See the backend log.")
        failed = True
    status = "failed" if failed else "partial" if notes else "completed"
    with Session(engine) as session, session.begin():
        session.execute(update(JobRun).where(JobRun.id == run_id).values(
            status=status, error=" ".join(notes) or None, finished=utc_now(), details=details,
        ))


def due_slots(settings: Settings | None, now: datetime) -> list[tuple[Job, str]]:
    zone = ZoneInfo(settings.timezone if settings else "UTC")
    local = now.astimezone(zone)
    today = local.date()
    monday = today - timedelta(days=today.weekday())
    briefing_time = time.fromisoformat(settings.briefing_time if settings else "09:00")
    due: list[tuple[Job, str]] = []
    if local >= datetime.combine(monday, briefing_time, zone):
        due.append(("brief", monday.isoformat()))
    audit_day = settings.audit_day if settings else 1
    months = settings.audit_every_months if settings else 1
    if today.day >= audit_day and (today.year * 12 + today.month - 1) % months == 0:
        due.append(("audit", today.strftime("%Y-%m")))
    interval = settings.monitoring_hours if settings else 0
    if interval:
        due.append(("monitor", f"{interval}h/{int(now.timestamp()) // (interval * 3600)}"))
    refresh_days = settings.source_refresh_days if settings else 0
    if refresh_days:
        due.append(("source-refresh", f"{refresh_days}d/{today.toordinal() // refresh_days}"))
    return due


class JobRunner:
    def __init__(self, engine: Engine, search: SearchProviders) -> None:
        self.engine = engine
        self.search = search
        self.pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="signal-stack-job")
        self.scheduler: BackgroundScheduler | None = None

    def submit(self, run_id: int) -> None:
        self.pool.submit(execute_job, self.engine, self.search, run_id)

    def dispatch(self, trigger: str, now: datetime | None = None) -> list[int]:
        now = now or datetime.now(UTC)
        queued = []
        with Session(self.engine) as session, session.begin():
            # A new, empty company shouldn't be interrupted by its first automatic run.
            targets = session.execute(select(Company.id, Settings).join(Settings, Settings.company_id == Company.id)).all()
            for company_id, settings in targets:
                for job, slot in due_slots(settings, now):
                    run_id = claim_job(session, company_id, job, trigger, slot)
                    if run_id is not None:
                        queued.append(run_id)
                        break  # At most one pending/running job per company.
        for run_id in queued:
            self.submit(run_id)
        return queued

    def start(self) -> None:
        scheduler = BackgroundScheduler(timezone="UTC")
        scheduler.add_job(self.dispatch, "cron", minute="*", args=["scheduler"],
                          id="signal-stack-dispatch", coalesce=True, max_instances=1)
        scheduler.start()
        self.scheduler = scheduler

    def close(self) -> None:
        if self.scheduler:
            self.scheduler.shutdown(wait=True)
        self.pool.shutdown(wait=True)
