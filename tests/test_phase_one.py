from pathlib import Path
import json
import sqlite3

from fastapi.testclient import TestClient
import pytest
from sqlalchemy.orm import Session

from app.api import interview as interview_api
from app.crawler.company import Page
from app.db import Base
from app.llm.llm import LLM
from app.main import create_app
from app.models.discovery import ResearchRun
from app.services import research
from app.services.interview import AREAS, TOTAL_TURNS


def create_company(client, name="Acme Solar", url="https://sample.test"):
    response = client.post("/companies", json={"name": name, "website": url})
    assert response.status_code == 201
    return f"/companies/{response.json()['id']}"


def test_company_setup_stores_one_row_per_normalized_website(tmp_path):
    with TestClient(create_app(tmp_path / "company.sqlite3")) as client:
        path = create_company(client, url="https://SAMPLE.test:443/?utm_source=example#nav")
        repeat = client.post("/companies", json={"name": "Duplicate", "website": "https://sample.test/"})
        bad = client.post("/companies", json={"name": "Bad", "website": "file:///etc/hosts"})
        assert repeat.status_code == 409 and bad.status_code == 422
        assert client.get("/companies").json() == [{"id": 1, "name": "Acme Solar", "website": "https://sample.test/"}]
        assert client.get(f"{path}/profile").json() == {"version": 0, "facts": []}


def test_partial_research_profile_edit_and_rerun_preserves_the_edit(tmp_path, monkeypatch):
    page = Page("Homepage", "https://sample.test/", "We sell solar controllers.")
    pages = [{"page": "Homepage", "url": page.url, "status": "fetched"},
             {"page": "Pricing", "url": f"{page.url}pricing", "status": "blocked", "message": "robots.txt disallows /pricing"}]
    monkeypatch.setattr(research, "collect_pages", lambda _: ([page], pages))
    monkeypatch.setattr(research, "from_env", lambda: LLM(lambda *_: json.dumps({"facts": [{
        "fact": "Offering", "value": "solar controllers", "status": "VERIFIED", "page_id": 1,
        "quote": "We sell solar controllers.",
    }]})))

    with TestClient(create_app(tmp_path / "profile.sqlite3")) as client:
        path = create_company(client)
        runs, profile = f"{path}/research-runs", f"{path}/profile"
        assert client.post(runs).status_code == 202
        latest = client.get(runs).json()[0]
        saved = client.get(profile).json()
        assert latest["status"] == "partial" and latest["pages"][-1]["status"] == "blocked"
        assert latest["fact_count"] == 1
        fact = saved["facts"][0]
        assert fact["status"] == "VERIFIED" and fact["source_url"] == page.url
        assert not fact.pop("manually_edited")
        fact["value"] = "Commercial solar controllers"
        edit = {"version": saved["version"], "facts": [fact]}
        assert client.put(profile, json=edit).status_code == 422  # Can't inherit the same evidence for an edited claim.
        fact.update(status="USER_PROVIDED", source_url=None, evidence_snippet=None)
        assert client.put(profile, json=edit).status_code == 200
        assert client.put(profile, json=edit).status_code == 409
        assert client.post(runs).status_code == 202
        updated = client.get(profile).json()["facts"][0]
        assert updated["value"] == "Commercial solar controllers" and updated["manually_edited"]


def test_adaptive_interview_uses_context_retries_repeats_and_persists_ten_turns(tmp_path, monkeypatch):
    questions = [
        "Which solar installations are most important to the business today?",
        "What's the typical procurement timeline for those installations?",
        "Where does the engineering team see margins under the greatest pressure?",
        "How do you decide when to build or outsource a component?",
        "Who is usually responsible for evaluating your product?",
        "Where do buyers look when comparing suppliers?",
        "What policy change would alter your launch timeline?",
        "How do you decide which geography to enter?",
        "Which records could reveal a delivery problem?",
        "What upcoming decision would a weekly brief inform?",
    ]
    attempts = []

    def generate(instructions, data, name, schema):
        context = json.loads(data)
        order = context["next_order"]
        assert context["profile"][0]["value"] == "Solar components"
        assert context["company"]["name"] == "Acme Solar"
        if order >= 2:
            assert context["previous_turns"][0]["answer"] == "Hospitals and clinics use our controls."
        if order >= 3:
            assert context["previous_turns"][1]["skipped"]
        repeat = order == 2 and order not in attempts
        attempts.append(order)
        area = "business" if order < 5 else context["allowed_areas"][0]
        return json.dumps({"question": questions[0] if repeat else questions[order - 1], "area": area,
                           "follow_up_to": 1 if order == 2 else 0})

    monkeypatch.setattr(interview_api, "from_env", lambda: LLM(generate))
    path_to_db = tmp_path / "interview.sqlite3"
    with TestClient(create_app(path_to_db)) as client:
        base = create_company(client)
        assert client.put(f"{base}/profile", json={"version": 0, "facts": [
            {"fact": "Offering", "value": "Solar components"},
        ]}).status_code == 200
        path = f"{base}/interview"
        for order in range(1, TOTAL_TURNS + 1):
            state = client.post(f"{path}/next").json()
            turn = state["turns"][-1]
            assert len(state["turns"]) == order and state["answered_or_skipped"] == order - 1
            assert client.post(f"{path}/next").json() == state  # Resume the same unanswered question.
            assert turn["question"] == questions[order - 1]
            answer = {"answer": "An answer"}
            if order == 1:
                answer = {"answer": "Hospitals and clinics use our controls."}
            elif order == 2:
                assert turn["follow_up_to"] == 1
                answer = {"skipped": True}
            assert client.put(f"{path}/{order}/answer", json=answer).status_code == 200
        state = client.post(f"{path}/next").json()
        assert state["complete"] and len(state["turns"]) == TOTAL_TURNS
        assert {turn["area"] for turn in state["turns"]} == set(AREAS)
        assert attempts.count(2) == 2 and len(attempts) == TOTAL_TURNS + 1
        assert client.put(f"{path}/2/answer", json={"answer": "Four weeks"}).status_code == 200

    with TestClient(create_app(path_to_db)) as client:
        state = client.get(path).json()
        assert state["complete"] and state["turns"][1]["answer"] == "Four weeks"


@pytest.mark.parametrize(("model_reply", "expected_status"), [
    ("invalid JSON", "partial"),
    ('{"facts": []}', "completed"),
])
def test_research_saves_public_description_when_ai_has_no_facts(tmp_path, monkeypatch, model_reply, expected_status):
    page = Page("Homepage", "https://sample.test/", "Acme Solar", "Solar controllers for commercial rooftops.")
    pages = [{"page": "Homepage", "url": page.url, "status": "fetched"}]
    monkeypatch.setattr(research, "collect_pages", lambda _: ([page], pages))
    monkeypatch.setattr(research, "from_env", lambda: LLM(lambda *_: model_reply))

    with TestClient(create_app(tmp_path / "description.sqlite3")) as client:
        path = create_company(client)
        assert client.post(f"{path}/research-runs").status_code == 202
        assert client.get(f"{path}/research-runs").json()[0]["status"] == expected_status
        fact, = client.get(f"{path}/profile").json()["facts"]
        assert fact["status"] == "VERIFIED" and not fact["use_for_discovery"]
        assert fact["value"] == fact["evidence_snippet"] == page.description
        assert fact["source_url"] == page.url


def test_interrupted_research_is_reported_after_restart(tmp_path):
    path = tmp_path / "restart.sqlite3"
    app = create_app(path)
    with TestClient(app) as client:
        base = create_company(client)
        with Session(app.state.engine) as session, session.begin():
            session.add(ResearchRun(company_id=1))
    with TestClient(create_app(path)) as client:
        latest = client.get(f"{base}/research-runs").json()[0]
        assert latest["status"] == "failed" and "stopped" in latest["error"]


def test_interview_continues_with_guided_questions_when_model_output_is_invalid(tmp_path, monkeypatch):
    monkeypatch.setattr(interview_api, "from_env", lambda: LLM(lambda *_: "{}"))
    with TestClient(create_app(tmp_path / "guided.sqlite3")) as client:
        path = f"{create_company(client)}/interview"
        for order in range(1, TOTAL_TURNS + 1):
            response = client.post(f"{path}/next")
            assert response.status_code == 200, response.text
            question = response.json()["turns"][-1]
            assert question["order"] == order
            answer = {"skipped": True} if question["area"] == "internal" else {"answer": "Public example"}
            response = client.put(f"{path}/{order}/answer", json=answer)
            assert response.status_code == 200, response.text

        interview = response.json()
        assert interview["complete"]
        assert {turn["area"] for turn in interview["turns"]} == set(AREAS)
        assert len({turn["question"] for turn in interview["turns"]}) == TOTAL_TURNS
        follow_ups = [turn for turn in interview["turns"] if turn["follow_up_to"]]
        assert follow_ups and all(not interview["turns"][turn["follow_up_to"] - 1]["skipped"]
                                  for turn in follow_ups)


def test_schema_sql_matches_sqlalchemy_tables_and_columns():
    schema = Path(__file__).resolve().parents[1] / "schema.sql"
    with sqlite3.connect(":memory:") as conn:
        conn.executescript(schema.read_text(encoding="utf-8"))
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        assert tables == set(Base.metadata.tables)
        for name, table in Base.metadata.tables.items():
            assert [row[1] for row in conn.execute(f'PRAGMA table_info("{name}")')] == list(table.columns.keys())
