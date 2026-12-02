"""Exercise Streamlit navigation through the real FastAPI handlers and SQLite."""

import json

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from streamlit.testing.v1 import AppTest

from app.api import interview, sources
from app.config import ROOT
from app.crawler.company import Page
from app.llm.llm import LLM
from app.main import create_app
from app.models.discovery import DiscoveryRun
from app.services import research


def test_setup_profile_and_interview_pages(tmp_path, monkeypatch):
    monkeypatch.setenv("SCHEDULER_ENABLED", "0")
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
    public_searches = []

    def record_discovery(engine, providers, run_id, context):
        public_searches.append(context)
        with Session(engine) as session, session.begin():
            session.get(DiscoveryRun, run_id).status = "completed"

    monkeypatch.setattr(sources, "run_discovery", record_discovery)

    app = create_app(tmp_path / "streamlit.sqlite3")
    with TestClient(app) as client:
        def request(method, path, payload=None, *, binary=False):
            response = client.request(method, path, json=payload)
            response.raise_for_status()
            return response.content if binary else response.json()

        monkeypatch.setattr("ui.api_client.request", request)
        ui = AppTest.from_file(str(ROOT / "ui" / "app.py"), default_timeout=15).run()
        assert ui.title[0].value == "Company Setup" and not ui.exception
        ui.text_input[0].set_value("UI demo")
        ui.text_input[1].set_value("demo.test")
        next(button for button in ui.button if button.label == "Open workspace").click().run()
        assert not ui.exception
        assert client.get("/companies").json()[0]["name"] == "UI demo"

        assert ui.title[0].value == "Company Profile" and not ui.exception
        next(button for button in ui.button if button.label == "Save profile").click().run()
        assert not ui.exception
        path = "/companies/1"
        profile = client.get(f"{path}/profile").json()
        assert profile["facts"][0]["status"] == "VERIFIED"
        for fact in profile["facts"]:
            fact.pop("manually_edited")
        profile["facts"].append({"fact": "Private plans", "value": "Do not share"})
        client.put(f"{path}/profile", json=profile).raise_for_status()

        ui.switch_page("views/setup.py").run()
        ui.text_input[0].set_value("A different name")
        ui.text_input[1].set_value("https://DEMO.test/?utm_source=duplicate")
        next(button for button in ui.button if button.label == "Open workspace").click().run()
        assert ui.title[0].value == "Company Profile" and not ui.error and not ui.exception
        assert len(client.get("/companies").json()) == len(client.get(f"{path}/research-runs").json()) == 1

        ui.switch_page("views/interview.py").run()
        assert ui.title[0].value == "AI Interview" and not ui.exception
        next(button for button in ui.button if button.label == "Start interview").click().run()
        assert not ui.exception
        next(button for button in ui.button if button.label == "Skip question").click().run()
        assert not ui.exception
        turns = client.get(f"{path}/interview").json()["turns"]
        assert len(turns) == 2 and turns[0]["skipped"] and turns[1]["answer"] is None
        ui.switch_page("views/profile.py").run()
        next(button for button in ui.button if button.label == "Save profile").click().run()
        assert not ui.error and not ui.exception

        for page, title in [("signal_stack", "Signal Stack"), ("source_manager", "Source Manager"),
                            ("feed", "Intelligence Feed"), ("settings", "Settings")]:
            ui.switch_page(f"views/{page}.py").run()
            assert ui.title[0].value == title and not ui.exception and not ui.error
        next(button for button in ui.button if button.label == "Save schedule").click().run()
        assert not ui.exception and not ui.error

        ui.switch_page("views/signal_stack.py").run()
        assert not public_searches
        next(button for button in ui.button if button.label == "Use these public facts and find sources").click().run()
        assert not ui.error and not ui.exception
        assert [fact["fact"] for fact in public_searches[0]["profile_facts"]] == ["Offering"]
        assert public_searches[0]["interview_answers"] == []

        ui.switch_page("views/briefs.py").run()
        assert ui.title[0].value == "Monday Morning Brief" and not ui.exception
        assert next(button for button in ui.button if button.label == "Run Monday brief").disabled
        for story in ("First", "Second"):
            client.post(f"{path}/sources", json={"title": story, "url": f"https://demo.test/{story.lower()}",
                                                "category": "Market", "reason": "Evidence for review"}).raise_for_status()
        ui.switch_page("views/source_manager.py").run()
        next(button for button in ui.button if button.label == "Approve source").click().run()
        assert not ui.exception and not ui.error
        assert next(widget for widget in ui.selectbox if widget.label == "Review source").value == 2
        ui.switch_page("views/briefs.py").run()
        assert not next(button for button in ui.button if button.label == "Run Monday brief").disabled
