"""Exercise Streamlit navigation through the real FastAPI handlers and SQLite."""

import json

from fastapi.testclient import TestClient
from streamlit.testing.v1 import AppTest

from app.api import interview
from app.config import ROOT
from app.crawler.company import Page
from app.llm.llm import LLM
from app.main import create_app
from app.services import research
from app.services.jobs import execute_job


def test_setup_profile_and_interview_pages(tmp_path, monkeypatch):
    page = Page("Homepage", "https://demo.test/", "We sell solar controllers.")
    monkeypatch.setattr(research, "collect_pages", lambda _: (
        [page], [{"page": page.label, "url": page.url, "status": "fetched"}],
    ))
    monkeypatch.setattr(research, "from_env", lambda: LLM(lambda *_: json.dumps({"facts": [{
        "fact": "Offering", "value": "solar controllers", "status": "VERIFIED", "page_id": 1, "quote": page.text,
    }]})))
    monkeypatch.setattr(interview, "from_env", lambda: LLM(lambda *_: json.dumps({
        "question": "Which projects typically use your solar controllers?", "area": "business", "follow_up_to": 0,
    })))

    app = create_app(tmp_path / "streamlit.sqlite3")
    with TestClient(app) as client:
        jobs = app.state.jobs
        monkeypatch.setattr(jobs, "submit", lambda run_id: execute_job(jobs.engine, jobs.search, run_id))

        def request(method, path, payload=None, *, binary=False):
            response = client.request(method, path, json=payload)
            response.raise_for_status()
            return response.content if binary else response.json()

        monkeypatch.setattr("ui.api_client.request", request)
        ui = AppTest.from_file(str(ROOT / "ui" / "app.py"), default_timeout=15).run()
        assert ui.title[0].value == "Company Setup" and not ui.exception
        ui.text_input[0].set_value("UI demo")
        ui.text_input[1].set_value("demo.test")
        ui.button[0].click().run()
        assert not ui.exception
        assert client.get("/companies").json()[0]["name"] == "UI demo"

        ui.switch_page("views/profile.py").run()
        assert ui.title[0].value == "Company Profile" and not ui.exception
        next(button for button in ui.button if button.label == "Save profile").click().run()
        assert not ui.exception
        assert client.get("/companies/1/profile").json()["facts"][0]["status"] == "VERIFIED"

        ui.switch_page("views/interview.py").run()
        assert ui.title[0].value == "AI Interview" and not ui.exception
        next(button for button in ui.button if button.label == "Start interview").click().run()
        assert not ui.exception
        next(button for button in ui.button if button.label == "Skip question").click().run()
        assert not ui.exception
        assert client.get("/companies/1/interview").json()["turns"][0]["skipped"]

        for page, title in [("signal_stack", "Signal Stack"), ("source_manager", "Source Manager"),
                            ("feed", "Intelligence Feed"), ("settings", "Settings")]:
            ui.switch_page(f"views/{page}.py").run()
            assert ui.title[0].value == title and not ui.exception and not ui.error
        next(button for button in ui.button if button.label == "Save schedule").click().run()
        assert not ui.exception and not ui.error
        ui.switch_page("views/briefs.py").run()
        assert ui.title[0].value == "Monday Morning Brief" and not ui.exception
        next(button for button in ui.button if button.label == "Run Monday brief").click().run()
        assert not ui.exception and not ui.error
        assert client.get("/companies/1/briefs").json()
