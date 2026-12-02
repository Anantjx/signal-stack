from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
import io
import json
from pathlib import Path
import sqlite3

from fastapi.testclient import TestClient
import requests

from app.crawler import robots
from app.crawler.discovery import Hit
from app.crawler.monitor import collect_source
from app.crawler.robots import PublicHTTP
from app.llm.llm import LLM
from app.main import create_app
from app.models.intelligence import Settings
from app.services import analysis, crawling, discovery
from app.services.jobs import due_slots, execute_job
from app.services.ranking import rank

ROOT = "https://trade.test"
TODAY = datetime.now(UTC).date().isoformat()
QUOTE = f"Starting {TODAY}, eligible buyers can apply for a new installation subsidy."


def test_approved_crawl_feed_brief_and_action_tracking(tmp_path, monkeypatch):
    calls = []
    model_calls = []
    article = {"text": QUOTE}
    rss = b"""<rss version="2.0"><channel><title>Trade updates</title>
      <item><title>Trade group publishes an installation subsidy</title>
        <link>https://trade.test/report?utm_source=rss</link><description>An installation update.</description></item>
      <item><title>Restricted follow-up</title><link>https://trade.test/private</link>
        <description>A restricted bulletin has been published by the trade group.</description></item>
      <item><title>Partner note</title><link>https://other.test/partner</link>
        <description>A separate update is available at the partner organization.</description></item>
      </channel></rss>"""
    monkeypatch.setattr(robots, "sleep", lambda _: None)

    @contextmanager
    def transport(method, url, **kwargs):
        calls.append(url)
        assert kwargs["headers"]["User-Agent"].startswith("SignalStack/")
        response = requests.Response()
        path = url.removeprefix(ROOT)
        if path == "/robots.txt":
            status, content, mime = 200, b"User-agent: *\nDisallow: /private\n", "text/plain"
        elif path == "/feed":
            status, content, mime = 200, rss, "application/rss+xml"
        elif path in {"/report", "/mirror"}:
            title = "Trade group publishes an installation subsidy" + (" today" if path == "/mirror" else "")
            words = article["text"] if path == "/report" else f"{QUOTE} Apply."
            content = (f'<html><head><meta property="article:published_time" content="{TODAY}"></head>'
                       '<body><div hidden><span style="display:none">Private draft</span></div>'
                       f"<article><h1>{title}</h1><p>{words}</p></article></body></html>").encode()
            status, mime = 200, "text/html"
        elif path == "/gone":
            status, content, mime = 410, b"", "text/plain"
        else:
            raise AssertionError(f"Unexpected fetch: {url}")
        response.status_code = status
        response.raw = io.BytesIO(content)
        response.headers["Content-Type"] = mime
        with response:
            yield response

    http = PublicHTTP(transport, {"trade.test"})
    monkeypatch.setattr(crawling, "collect_source", lambda *args, **kwargs: collect_source(*args, http=http, **kwargs))
    monkeypatch.setenv("LLM_PROVIDER", "ollama")
    monkeypatch.setenv("OLLAMA_URL", "http://127.0.0.1:11434")

    def model(_, payload, *_args):
        documents = json.loads(payload)["documents"]
        assert all("Private draft" not in " ".join(row["excerpts"].values()) for row in documents)
        for row in documents:
            row["quote"] = next((key for key, excerpt in row["excerpts"].items() if QUOTE in excerpt), "")
        model_calls.append([row["document_id"] for row in documents])
        return json.dumps({"reviews": [dict(document_id=row["document_id"], significant=bool(row["quote"]),
            evidence_quote=row["quote"], event_date=TODAY, why_it_matters="May lower buyer cost.",
            business_area="Sales", type="opportunity", urgency=78, relevance=95, impact=80,
            suggested_action="Check eligibility with buyers.", suggested_owner="Fixture Solar") for row in documents]})

    monkeypatch.setattr(analysis, "from_env", lambda: LLM(model))
    instance = create_app(tmp_path / "monitor.sqlite3")
    with TestClient(instance) as client:
        jobs = instance.state.jobs
        monkeypatch.setattr(jobs, "submit", lambda run_id: execute_job(jobs.engine, jobs.search, run_id))
        assert client.post("/companies", json={"name": "Fixture Solar", "website": ROOT}).status_code == 201
        base = "/companies/1"

        def source(path, approved):
            row = client.post(f"{base}/sources", json={"url": ROOT + path, "title": path, "category": "Market",
                                                       "reason": "Track subsidy announcements"}).json()
            if approved:
                assert client.patch(f"{base}/sources/{row['id']}", json={"status": "approved"}).status_code == 200
            return row["id"]

        feed_id = source("/feed", True)
        source("/mirror", True)
        source("/unapproved", False)
        source("/gone", True)

        def run(job):
            response = client.post(f"{base}/job-runs/{job}")
            assert response.status_code == 202
            row = client.get(f"{base}/job-runs").json()[0]
            assert row["id"] == response.json()["id"]
            return row

        first = run("monitor")
        assert first["status"] == "partial", first
        assert first["details"]["analysis"]["significant"] == 1
        assert first["details"]["crawl"]["counts"]["duplicate"] == 1
        assert first["details"]["analysis"]["ignored"] == 2
        assert all(url not in calls for url in (f"{ROOT}/private", f"{ROOT}/unapproved", "https://other.test/partner"))
        assert f"{ROOT}/report" in calls and f"{ROOT}/report?utm_source=rss" not in calls
        failures = client.get(f"{base}/crawl-runs/1/sources").json()
        assert next(row for row in failures if row["source_id"] == feed_id)["failures"][0]["error"].startswith("robots.txt")
        assert any(item["health"] == "dead" for item in failures)
        market = client.get(f"{base}/signals?category=Market&type=opportunity&verified=true").json()["items"]
        signal = market[0]
        assert QUOTE in signal["what_happened"] and signal["why_it_matters"] == "May lower buyer cost."
        assert signal["suggested_owner"] == "Strategy Lead"
        assert signal["rank_score"] == rank({part: signal[part] for part in (
            "relevance", "impact", "urgency", "credibility", "recency", "novelty")})[0]
        assert client.get(f"{base}/signals?verified=false").json()["items"] == []
        assert client.get(f"{base}/signals?min_relevance=96").json()["items"] == []
        assert client.get(f"{base}/signals?min_impact=81").json()["items"] == []
        assert client.get(f"{base}/signals?min_relevance=95&min_impact=80").json()["items"]

        brief_id = run("brief")["details"]["brief_id"]
        endpoint = f"{base}/briefs/{brief_id}"
        brief = client.get(endpoint).json()
        assert "## Source Appendix" in brief["markdown"] and "## Opportunities Identified" in brief["markdown"]
        assert "## What We Should Watch" in brief["markdown"] and "**Next step:**" in brief["markdown"]
        assert "No meaningful development identified" in brief["markdown"]
        assert f"{ROOT}/report" in brief["markdown"] and "**INTERPRETATION:**" in brief["markdown"]
        assert client.get(f"{endpoint}/export/pdf").content.startswith(b"%PDF-")
        assert client.get(f"{endpoint}/export/md").text == brief["markdown"]
        action_id = brief["actions"][0]["id"]
        assert client.patch(f"{endpoint}/actions/{action_id}", json={"status": "done", "owner": "Pat"}).status_code == 200
        assert run("brief")["details"]["brief_id"] == brief_id
        assert client.get(endpoint).json()["actions"][0]["owner"] == "Pat"
        assert client.get(endpoint).json()["actions"][0]["status"] == "done"
        assert len(model_calls) == 1

        article["text"] = f"{QUOTE} The subsidy application remains open until further notice."
        assert run("monitor")["details"]["crawl"]["counts"]["changed"] == 1
        versions = client.get(f"{base}/document-history", params={"source_id": feed_id}).json()["items"]
        reports = [version for version in versions if version["url"] == f"{ROOT}/report"]
        assert [report["change"] for report in reports] == ["changed", "new"]
        assert reports[0]["document_id"] != reports[1]["document_id"]
        assert len(model_calls) == 2 and len(model_calls[1]) == 1
        audit = run("audit")["details"]["report"]
        assert audit["dead"] and audit["duplicate_groups"] and audit["declining"]
        assert client.patch(f"{base}/sources/{feed_id}", json={"status": "removed"}).status_code == 200
        assert client.get(f"{base}/signals").json()["items"] == []
        assert client.get(endpoint).json()["actions"][0]["status"] == "done"


def test_discovery_keeps_grounded_competitors_and_search_failures(tmp_path, monkeypatch):
    evidence = "Rival Solar installs rooftop arrays."
    snippet = evidence
    rival_url = "https://rival.test/solar"

    class Search:
        def duckduckgo(self, query):
            return [Hit(rival_url, "Rival Solar installations", snippet, "DuckDuckGo")]

        def google_news(self, query):
            raise robots.SearchError("robots.txt disallows search", blocked=True)

    def model(_, payload, schema, _schema_json):
        if schema == "SearchPlan":
            assert "rooftop" in payload and "never share" not in payload
            return json.dumps({"Customers": ["rooftop buyer reviews", "solar owner forums"],
                "Competitors": ["rooftop solar installations", "solar installation substitutes"],
                "Market": ["solar energy market", "solar sector policy"], "Internal": ["solar buyer surveys"]})
        listings = json.loads(payload.split("\nListings: ", 1)[1])
        listing = next(row for row in listings if snippet in row["excerpts"].values())
        key = next(key for key, quote in listing["excerpts"].items() if quote == snippet)
        return json.dumps({"candidates": [
            {"name": "Rival Solar", "type": "competitor", "result_id": listing["result_id"],
             "quote": key, "reason": "Comparable residential installations"},
            {"name": "Invented", "type": "competitor", "result_id": 1,
             "quote": "Invented sells rooftop arrays.", "reason": "In the same residential market"},
        ]})

    monkeypatch.setattr(discovery, "from_env", lambda: LLM(model))
    instance = create_app(tmp_path / "discovery.sqlite3")
    with TestClient(instance) as client:
        instance.state.search = Search()
        client.post("/companies", json={"name": "Fixture", "website": ROOT}).raise_for_status()
        path = "/companies/1"
        client.put(f"{path}/profile", json={"version": 0, "facts": [
            {"fact": "Offering", "value": "rooftop installations", "use_for_discovery": True},
            {"fact": "Private", "value": "never share"},
        ]}).raise_for_status()
        assert client.post(f"{path}/discovery-runs").status_code == 202
        run = client.get(f"{path}/discovery-runs").json()[0]
        assert run["status"] == "partial" and run["failures"][0]["provider"] == "Google News RSS"
        candidate, = client.get(f"{path}/competitors").json()
        assert candidate["name"] == "Rival Solar"
        assert candidate["reason"].startswith("Unverified search listing.")
        assert all(row["status"] == "discovered" for row in client.get(f"{path}/sources").json())

        client.patch(f"{path}/sources/{candidate['source_id']}", json={"status": "approved"}).raise_for_status()
        article = "Background. " * 700 + evidence
        monkeypatch.setattr(crawling, "collect_source", lambda *_args, **_kwargs: (
            [crawling.Collected(rival_url, "Rival Solar installations", article, "html")], [],
        ))
        jobs = instance.state.jobs
        monkeypatch.setattr(jobs, "submit", lambda run_id: execute_job(jobs.engine, jobs.search, run_id))
        client.post(f"{path}/job-runs/crawl").raise_for_status()
        client.post(f"{path}/discovery-runs").raise_for_status()
        fetched, = client.get(f"{path}/competitors").json()
        assert fetched["id"] == candidate["id"] and fetched["reason"].startswith("Approved page excerpt.")
        assert fetched["evidence_snippet"] == evidence

        snippet = "Rival Solar offers rooftop installations at a lower price."
        monkeypatch.setattr(discovery, "_crawled_competitor_sources", lambda *_: [])
        client.post(f"{path}/discovery-runs").raise_for_status()
        assert client.get(f"{path}/competitors").json() == [fetched]


def test_discovery_extracts_named_comparisons_when_model_cannot_plan():
    evidence = "Compare rooftop solar providers, comparing North Solar, Able Energy, Rapid Panels, City Array and EcoSun for homes."

    class Search:
        def duckduckgo(self, query):
            if query != "Fixture Solar alternatives comparison":
                return []
            return [Hit("https://trade.test/comparison", "Fixture Solar alternatives", evidence, "DuckDuckGo"),
                    Hit("https://fixture.test/comparison", "Fixture Solar alternatives", evidence, "DuckDuckGo")]

        def google_news(self, query):
            return []

    context = {"name": "Fixture Solar", "website": "https://fixture.test/", "profile_facts": [
        {"fact": "Offering", "value": "Rooftop solar installations"},
    ], "monitoring_focus": "grid interconnection deadlines"}
    comparison = "For rooftop installations, North Solar is the closest match to Fixture Solar."
    page = discovery.SourceDraft("Competitors", "https://trade.test/review", "Rooftop provider review",
                                 "Compare residential installations", "Approved public crawl",
                                 evidence_snippet=f"{comparison} Is Able Energy similar to Fixture Solar?")
    result = discovery.discover(context, Search(), LLM(lambda *_: "invalid JSON"), [page])

    assert result.plan["Competitors"][0] == "Fixture Solar alternatives comparison"
    assert "interconnection" not in " ".join(result.plan["Competitors"])
    assert {item.name for item, _ in result.competitors} == {
        "North Solar", "Able Energy", "Rapid Panels", "City Array", "EcoSun",
    }
    for item, draft in result.competitors:
        if item.name == "North Solar":
            assert draft is page and item.quote == comparison
        else:
            assert item.quote in evidence and draft.url == "https://trade.test/comparison"

    class ProductSearch(Search):
        def duckduckgo(self, query):
            if query == "fixture.test alternatives comparison":
                snippet = "The best Fixture.test alternatives in November 2026: North Solar, Able Energy, and City Array."
                return [Hit("https://trade.test/products", "Provider comparison", snippet, "DuckDuckGo")]
            return []

    def product_plan(_, _payload, schema, _schema_json):
        if schema == "SearchPlan":
            return json.dumps({"Customers": ["solar buyer reviews", "solar owner forums"],
                "Competitors": ["top rooftop providers", "rooftop installer substitutes"],
                "Market": ["solar energy market", "solar sector policy"], "Internal": []})
        return '{"candidates": []}'

    product_context = {**context, "name": "Parent Solar Company"}
    product_result = discovery.discover(product_context, ProductSearch(), LLM(product_plan))
    assert "fixture.test alternatives comparison" in product_result.plan["Competitors"]
    assert {item.name for item, _ in product_result.competitors} == {"North Solar", "Able Energy", "City Array"}


def test_schedule_uses_local_time_and_backup_does_not_reclaim_slot(tmp_path, monkeypatch):
    settings = Settings(timezone="Asia/Kolkata", briefing_time="09:00", monitoring_hours=0,
                        source_refresh_days=0, audit_day=28, audit_every_months=1)
    before = datetime(2026, 12, 7, 3, 29, tzinfo=UTC)
    assert due_slots(settings, before) == []
    assert due_slots(settings, before + timedelta(minutes=1)) == [("brief", "2026-12-07")]
    monkeypatch.setenv("SIGNAL_STACK_SCHEDULER_TOKEN", "scheduler-fixture-token")
    instance = create_app(tmp_path / "jobs.sqlite3")
    with TestClient(instance) as client:
        jobs = instance.state.jobs
        dispatch = jobs.dispatch
        monkeypatch.setattr(jobs, "dispatch", lambda trigger: dispatch(trigger, before + timedelta(minutes=1)))
        monkeypatch.setattr(jobs, "submit", lambda run_id: execute_job(jobs.engine, jobs.search, run_id))
        client.post("/companies", json={"name": "Fixture", "website": ROOT}).raise_for_status()
        assert client.put("/companies/1/settings", json={"timezone": "not/a-zone"}).status_code == 422
        client.put("/companies/1/settings", json={"timezone": settings.timezone, "audit_day": 28}).raise_for_status()
        assert client.post("/scheduled/dispatch").status_code == 401
        headers = {"Authorization": "Bearer scheduler-fixture-token"}
        assert client.post("/scheduled/dispatch", headers=headers).json()["queued"] == [1]
        assert client.post("/scheduled/dispatch", headers=headers).json()["queued"] == []


def test_legacy_upload_migrates_and_is_not_sent_to_cloud(tmp_path, monkeypatch):
    path = tmp_path / "legacy.sqlite3"
    schema = (Path(__file__).resolve().parents[1] / "schema.sql").read_text(encoding="utf-8")
    legacy = schema.split("CREATE TABLE document_observations", 1)[0]
    legacy = legacy.replace("    title VARCHAR DEFAULT '' NOT NULL,\n    evidence_snippet VARCHAR DEFAULT '' NOT NULL,\n", "")
    legacy = legacy.replace("CREATE INDEX ix_documents_source_id ON documents (source_id);", ""
                            "CREATE UNIQUE INDEX ix_legacy_document_source ON documents (source_id);")
    with sqlite3.connect(path) as connection:
        connection.executescript(legacy)
        connection.execute("INSERT INTO companies (id, name, website) VALUES (1, 'Test', ?)", (ROOT,))
        connection.execute("""INSERT INTO sources (id, company_id, category, url, title, reason, specific_score,
                              recent_score, credible_score, status, origin, discovered_at)
                              VALUES (4, 1, 'Internal', 'upload://hash', 'legacy.txt', 'Legacy upload', 3, 0, 2,
                                      'approved', 'Internal upload', '2026-12-01T00:00:00+00:00')""")
        connection.execute("""INSERT INTO documents (id, source_id, company_id, url, content_hash, text, first_seen, last_seen)
                              VALUES (9, 4, 1, 'upload://hash', 'hash', 'Private legacy evidence',
                                      '2026-12-01T00:00:00+00:00', '2026-12-01T00:00:00+00:00')""")

    def must_not_generate():
        raise AssertionError("An internal upload must not reach a cloud provider")

    monkeypatch.setenv("LLM_PROVIDER", "groq")
    monkeypatch.setattr(analysis, "from_env", must_not_generate)
    instance = create_app(path)
    with TestClient(instance) as client:
        jobs = instance.state.jobs
        monkeypatch.setattr(jobs, "submit", lambda run_id: execute_job(jobs.engine, jobs.search, run_id))
        client.post("/companies/1/job-runs/monitor").raise_for_status()
        row = client.get("/companies/1/job-runs").json()[0]
        assert row["details"]["analysis"]["private_skipped"] == 1 and row["status"] == "partial"
        saved = client.get("/companies/1/documents/9").json()
        assert saved["title"] == "legacy.txt" and saved["text"] == "Private legacy evidence"
        observation = client.get("/companies/1/document-history").json()["items"][0]
        assert observation["document_id"] == 9 and observation["kind"] == "internal"
