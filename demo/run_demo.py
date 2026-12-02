"""Reproduce the three-company demonstration through the running FastAPI service."""

import argparse
import csv
import json
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from time import monotonic, sleep

import requests

HERE = Path(__file__).resolve().parent
COMPANIES = {
    "MeetUniversity": ("https://www.meetuniversity.com/", "Overseas education counselling for Indian students. "
                       "Focus on UK student and graduate visas, Australia student visa fees, university applications and scholarships."),
    "Automattic": ("https://wordpress.com/", "Focus on hosted website publishing, WordPress.com, WooCommerce merchants, "
                   "release readiness and substitutes for small businesses and creators."),
    "Starbucks": ("https://www.starbucks.com/", "Focus on coffeehouses, seasonal drinks, rewards and green coffee procurement. "
                  "Monitor competitors, commodity prices and impacts on store operations."),
}
DEMO_ANSWERS = {
    "MeetUniversity": {
        "business": "Use the public description of counselling, university selection, applications, scholarships and visa guidance. Revenue mix is unavailable.",
        "customers": "For this demo, focus on students in India comparing study costs, funding and graduate routes. Confirm recurring questions with public sources.",
        "competitors": "Compare other study-abroad counsellors and self-service university search platforms serving Indian students. Discover the providers from evidence.",
        "market": "Prioritize published visa, graduate work, admission and funding changes in the UK and Australia; watch official Canadian study-permit guidance.",
        "growth": "Use a UK and Australia admissions checklist as a scenario for this demo. Actual growth plans are unavailable.",
        "decisions": "Help a counsellor decide what guidance to update and which deadlines or eligibility changes to flag to students.",
    },
    "Automattic": {
        "business": "Use Automattic's public list of products. Focus on hosted publishing and online stores; do not assume revenue or market share.",
        "customers": "Focus on website owners and small merchants who need reliable publishing and checkout.",
        "competitors": "Compare hosted publishing, commerce and no-code website builders that serve creators and small businesses.",
        "market": "Look for WordPress core, editor and WooCommerce releases affecting compatibility and hosted stores.",
        "growth": "In this scenario, focus on upgrade readiness and merchant adoption. Actual plans are unavailable.",
        "decisions": "Identify releases that warrant testing, customer communications, or new migration guidance.",
    },
    "Starbucks": {
        "business": "Use public descriptions of the coffeehouse and beverage business. Internal margins and sourcing contracts are unknown.",
        "customers": "Focus on demand for seasonal beverages, value, dairy alternatives and store experience.",
        "competitors": "Discover competing coffee chains and drive-through beverage brands from public evidence.",
        "market": "Track green coffee input costs, supply conditions and regional coffeehouse trends.",
        "growth": "Compare menu and coffeehouse moves as a demo decision. Actual expansion plans beyond public announcements are unavailable.",
        "decisions": "Help the operator decide whether to check supplier exposure or review regional menu positioning.",
    },
}


class DemoAPI:
    def __init__(self, origin: str) -> None:
        self.origin = origin.rstrip("/")

    def request(self, method: str, path: str, **kwargs) -> requests.Response:
        with requests.Session() as http:
            http.trust_env = False
            response = http.request(method, self.origin + path, timeout=200, **kwargs)
            if not response.ok:
                raise RuntimeError(f"{method} {path}: {response.status_code} {response.text}")
            return response

    def get(self, path: str):
        return self.request("GET", path).json()

    def start(self, path: str) -> int:
        return self.request("POST", path).json()["id"]

    def wait(self, history: str, run_id: int) -> dict:
        deadline = monotonic() + 900
        while monotonic() < deadline:
            row = next((row for row in self.get(history) if row["id"] == run_id), None)
            if row and row["status"] != "running":
                return row
            sleep(2)
        raise TimeoutError(f"Run {run_id} still running at {history}")

    def company(self, name: str) -> str:
        website, _ = COMPANIES[name]
        existing = next((row for row in self.get("/companies") if row["website"] == website), None)
        row = existing or self.request("POST", "/companies", json={"name": name, "website": website}).json()
        return f"/companies/{row['id']}"


def set_focus(api: DemoAPI, path: str, focus: str) -> None:
    profile_path = f"{path}/profile"
    profile = api.get(profile_path)
    facts = []
    focus_id = None
    for row in profile["facts"]:
        if row["fact"].casefold() == "monitoring focus":
            focus_id = row["id"]
            continue
        fact = {key: value for key, value in row.items() if key != "manually_edited"}
        if not row["manually_edited"] and row["status"] == "VERIFIED":
            fact["use_for_discovery"] = True
        facts.append(fact)
    facts.append({"id": focus_id, "fact": "Monitoring focus", "value": focus,
                  "status": "ASSUMPTION", "use_for_discovery": True})
    api.request("PUT", profile_path, json={"version": profile["version"], "facts": facts})


def approve_sources(api: DemoAPI, path: str, name: str) -> int:
    with (HERE / "sources.csv").open(encoding="utf-8", newline="") as stream:
        rows = [{key: value for key, value in row.items() if key != "company"}
                for row in csv.DictReader(stream) if row["company"] == name]
    for row in rows:
        source = api.request("POST", f"{path}/sources", json=row).json()
        if source["status"] == "discovered":
            api.request("PATCH", f"{path}/sources/{source['id']}", json={"status": "approved"})
    return len(rows)


def run_interview(api: DemoAPI, path: str, name: str) -> dict:
    endpoint = f"{path}/interview"
    state = api.get(endpoint)
    while not state["complete"]:
        if len(state["turns"]) == state["answered_or_skipped"]:
            state = api.request("POST", f"{endpoint}/next").json()
        turn = state["turns"][-1]
        answer = DEMO_ANSWERS[name].get(turn["area"])
        body = {"skipped": answer is None, "use_for_discovery": answer is not None,
                "answer": f"Demo response based on public context / assumptions: {answer}" if answer else None}
        state = api.request("PUT", f"{endpoint}/{turn['order']}/answer", json=body).json()
        print(f"{name}: interview {turn['order']}/10 · {turn['area']} · {turn['question']}", flush=True)
    return state


def pages(api: DemoAPI, path: str) -> list[dict]:
    rows = []
    while True:
        page = api.get(f"{path}?limit=100&offset={len(rows)}")
        rows.extend(page["items"])
        if not page["has_more"]:
            return rows


def save_evidence(api: DemoAPI, paths: dict[str, str], output: Path = HERE / "evidence.json") -> None:
    websites = {f"/companies/{row['id']}": row["website"] for row in api.get("/companies")}
    evidence = {}
    for name, path in paths.items():
        sources = api.get(f"{path}/sources")
        observations = [row for row in pages(api, f"{path}/document-history")
                        if row["source_status"] == "approved" and row["kind"] in ("html", "rss")]
        approved = [row for row in sources if row["status"] == "approved"]
        hashes = {doc_id: api.get(f"{path}/documents/{doc_id}")["content_hash"]
                  for doc_id in {row["document_id"] for row in observations}}
        documents = {row["document_id"] for row in observations if hashes[row["document_id"]] == row["observed_hash"]}
        signals = pages(api, f"{path}/signals")
        interview = api.get(f"{path}/interview")
        competitors = api.get(f"{path}/competitors")
        crawl_runs = api.get(f"{path}/crawl-runs")
        evidence[name] = {
            "website": websites[path], "approved_by_category": dict(Counter(row["category"] for row in approved)),
            "approved_document_versions": len(documents), "observations": observations,
            "exact_document_hashes": {doc_id: hashes[doc_id] for doc_id in sorted(documents)},
            "research": api.get(f"{path}/research-runs"), "profile": api.get(f"{path}/profile"),
            "interview": interview, "competitors": competitors, "approved_sources": approved,
            "source_decisions": {row["id"]: api.get(f"{path}/sources/{row['id']}/history") for row in sources
                                 if row["status"] != "discovered"},
            "discovery_runs": api.get(f"{path}/discovery-runs"), "crawl_runs": crawl_runs,
            "latest_crawl_source_results": api.get(f"{path}/crawl-runs/{crawl_runs[0]['id']}/sources") if crawl_runs else [],
            "jobs": api.get(f"{path}/job-runs"), "signals": signals, "briefs": api.get(f"{path}/briefs"),
        }
        print(f"{name}: {len(approved)} approved sources; {len(documents)} collected versions; "
              f"{interview['answered_or_skipped']}/10 interview turns; {len(competitors)} competitor candidates; "
              f"{len(signals)} signals", flush=True)
    output.write_text(json.dumps({"exported_at": datetime.now(UTC).isoformat(), "companies": evidence},
                                 ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("prepare", "research", "crawl", "interview", "discovery", "analysis",
                                          "brief", "audit", "focus", "export", "evidence"))
    parser.add_argument("--api", default="http://127.0.0.1:8001")
    parser.add_argument("--company", choices=COMPANIES)
    parser.add_argument("--focus", help="New public-safe focus for the context-change demonstration.")
    args = parser.parse_args()
    if args.stage == "focus" and not (args.company and args.focus):
        parser.error("focus requires --company and --focus")
    api = DemoAPI(args.api)
    paths = {name: api.company(name) for name in ([args.company] if args.company else COMPANIES)}
    if args.stage in {"prepare", "research"}:
        pending = {}
        for name, path in paths.items():
            if args.stage == "research" or not api.get(f"{path}/research-runs"):
                pending[name] = api.start(f"{path}/research-runs")
            if args.stage == "prepare":
                print(f"{name}: reviewed {approve_sources(api, path, name)} public URLs for this demo", flush=True)
        for name, path in paths.items():
            if name in pending:
                research = api.wait(f"{path}/research-runs", pending[name])
                print(f"{name}: research {research['status']}, {research['fact_count']} citation-backed profile entries", flush=True)
            if not any(row["fact"].casefold() == "monitoring focus" for row in api.get(f"{path}/profile")["facts"]):
                set_focus(api, path, COMPANIES[name][1])
    elif args.stage == "interview":
        with ThreadPoolExecutor(max_workers=len(paths)) as workers:
            for state in workers.map(lambda item: run_interview(api, item[1], item[0]), paths.items()):
                assert state["complete"]
    elif args.stage == "focus":
        set_focus(api, paths[args.company], args.focus)
    elif args.stage == "evidence":
        save_evidence(api, paths)
    elif args.stage == "export":
        output = HERE / "reports"
        output.mkdir(exist_ok=True)
        for name, path in paths.items():
            brief = api.get(f"{path}/briefs")[0]
            for kind in ("md", "pdf"):
                content = api.request("GET", f"{path}/briefs/{brief['id']}/export/{kind}").content
                (output / f"{name.lower()}.{kind}").write_bytes(content)
            print(f"{name}: saved Markdown and PDF for week {brief['week']}", flush=True)
    else:
        queue = {}
        for name, path in paths.items():
            history = f"{path}/discovery-runs" if args.stage == "discovery" else f"{path}/job-runs"
            endpoint = history if args.stage == "discovery" else f"{history}/{args.stage}"
            queue[name] = (history, api.start(endpoint))
        for name, (history, run_id) in queue.items():
            result = api.wait(history, run_id)
            print(f"{name}: {args.stage} {result['status']} · {result.get('details', result.get('source_count'))}", flush=True)
            if failures := result.get("failures"):
                print(f"Search failures: {failures}", flush=True)


if __name__ == "__main__":
    main()
