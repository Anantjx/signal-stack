"""FastAPI application and local scheduler lifecycle for Signal Stack."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
import logging
import os
from pathlib import Path

from fastapi import FastAPI

from app.api import companies, intelligence, interview, profile, sources
from app.config import ROOT
from app.crawler.discovery import SearchProviders
from app.db import sqlite_engine
from app.migrations import initialize_schema
from app.services.discovery import recover_discovery_runs
from app.services.jobs import JobRunner, recover_jobs
from app.services.research import recover_research_runs


def create_app(db_path: Path | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(instance: FastAPI) -> AsyncIterator[None]:
        logging.basicConfig(level=logging.INFO)
        path = db_path if db_path is not None else ROOT / os.getenv("SQLITE_PATH", "signal_stack.sqlite3")
        path.parent.mkdir(parents=True, exist_ok=True)
        engine = sqlite_engine(path)
        jobs = JobRunner(engine, SearchProviders())
        try:
            initialize_schema(engine)
            recover_research_runs(engine)
            recover_discovery_runs(engine)
            recover_jobs(engine)
            instance.state.engine = engine
            instance.state.search = jobs.search
            instance.state.jobs = jobs
            default = "1" if db_path is None else "0"
            if os.getenv("SCHEDULER_ENABLED", default).lower() in {"1", "true", "yes"}:
                jobs.start()
            yield
        finally:
            jobs.close()
            engine.dispose()

    instance = FastAPI(title="Signal Stack", version="1.0.0", lifespan=lifespan)
    instance.include_router(companies.router)
    instance.include_router(profile.router)
    instance.include_router(interview.router)
    instance.include_router(sources.router)
    instance.include_router(intelligence.router)
    instance.include_router(intelligence.schedule)

    @instance.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    return instance


app = create_app()
