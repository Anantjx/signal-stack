"""Record the real Streamlit dashboard. Requires Playwright, Chrome and Playwright FFmpeg."""

import argparse
from pathlib import Path

from playwright.sync_api import Page, sync_playwright

from run_demo import DemoAPI


def caption(page: Page, text: str, seconds: int) -> None:
    page.evaluate("""text => {
        document.getElementById('demo-caption')?.remove();
        const banner = document.createElement('div');
        banner.id = 'demo-caption';
        banner.textContent = text;
        banner.style.cssText = 'position:fixed;bottom:18px;left:24%;right:3%;padding:14px 20px;' +
            'font:17px/1.4 system-ui,sans-serif;background:#103049;color:#fff;' +
            'border-radius:8px;z-index:99999;pointer-events:none;box-shadow:0 2px 12px #0005';
        document.body.append(banner);
    }""", text)
    page.wait_for_timeout(round(seconds * 1000 * page.demo_speed))


def section(page: Page, name: str, heading: str | None = None) -> None:
    page.get_by_test_id("stSidebarNav").get_by_role("link", name=name, exact=True).click()
    page.get_by_role("heading", name=heading or name, exact=True).first.wait_for()
    page.get_by_test_id("stAppViewContainer").evaluate("element => element.scrollTo(0, 0)")


def select_company(page: Page, name: str) -> None:
    combo = page.get_by_test_id("stSidebar").get_by_role("combobox")
    combo.click()
    page.get_by_role("option", name=name, exact=True).click()
    page.get_by_role("option", name=name, exact=True).wait_for(state="hidden")


def show_scope_change(page: Page) -> None:
    section(page, "Signal Stack")
    focus = page.get_by_text("Monitoring focus changed", exact=True).first
    scope_run = page.get_by_test_id("stExpander").filter(has=focus).first
    scope_run.locator("summary").click()
    focus.evaluate("element => element.scrollIntoView({block: 'start'})")
    caption(page, "10 / Context change. Starbucks shifts from store promotions and commodity news to EU coffee traceability. The earlier and revised focus are saved with the discovery run.", 8)

    scope_run.get_by_text("Approved sources to review", exact=True).evaluate("element => element.scrollIntoView({block: 'start'})")
    caption(page, "The audit flagged nine approved sources whose descriptions matched the earlier focus but missed newly added terms. Review whether to keep them for store intelligence.", 12)

    scope_run.get_by_text("Suggestions for the new focus", exact=True).evaluate("element => element.scrollIntoView({block: 'start'})")
    caption(page, "Ten recommendations include the European Commission's implementation and due-diligence pages. They match the new traceability focus and need review and approval before monitoring.", 12)


def record(page: Page, origin: str, api: DemoAPI) -> None:
    companies = {row["name"]: f"/companies/{row['id']}" for row in api.get("/companies")}
    primary = companies["MeetUniversity"]
    page.goto(origin)
    page.get_by_role("heading", name="Company Setup").wait_for()
    select_company(page, "MeetUniversity")
    caption(page, "1 / Setup. Enter a company name and a public website. This is the saved MeetUniversity workspace, reviewed through the same app an evaluator can use for a new company.", 20)

    section(page, "Profile", "Company Profile")
    caption(page, "2 / Research. The profile shows fetched pages and access failures. The editable facts in this demo were reviewed against the official sites. The monitoring focus is a demo assumption.", 23)

    section(page, "Interview", "AI Interview")
    count = api.get(f"{primary}/interview")["answered_or_skipped"]
    caption(page, f"3 / Adaptive interview. MeetUniversity has {count} of 10 saved turns. The app uses the profile and earlier turns; guided questions keep the interview moving when the local model fails.", 21)
    timeline = page.get_by_text("Interview timeline", exact=True)
    if timeline.count():
        timeline.click()
        timeline.scroll_into_view_if_needed()
    caption(page, "The timeline shows the saved turns, including follow-ups and a skipped internal question. Use Review or edit previous answers to make a correction or change what goes to public discovery.", 16)

    section(page, "Signal Stack")
    candidates = len(api.get(f"{primary}/competitors"))
    caption(page, f"4 / Source discovery. Search plans and provider failures are visible here. The app saved {candidates} named competitor or substitute candidates for MeetUniversity, each with its own evidence link.", 21)
    candidate = page.get_by_test_id("stExpander").filter(has=page.get_by_text("Open candidate evidence", exact=True))
    if candidate.count():
        candidate.first.locator("summary").click()
    caption(page, "The live search returned source leads. The reviewed MeetUniversity competitor profiles cite named offers in a fetched public comparison. The reason describes where each service overlaps.", 18)

    section(page, "Source Manager")
    sources = api.get(f"{primary}/sources")
    approved = sum(row["status"] == "approved" for row in sources)
    caption(page, f"5 / Approval. MeetUniversity currently has {approved} approved sources. Source Manager distinguishes customers, competitors, market sources and internal uploads. This demonstration uses public evidence.", 21)
    history = page.get_by_text("Review history and document versions", exact=True)
    if history.count():
        history.click()
    caption(page, "Source decisions and document observations stay in history. A new crawl checks only approved sources and honors access restrictions.", 18)

    section(page, "Settings")
    caption(page, "6 / Monitoring. Settings contains manual commands, crawl and job histories, plus settings for a local-time Monday brief and monthly audit. Failed checks show up in the dashboard.", 22)

    section(page, "Intelligence Feed")
    caption(page, "7 / Intelligence Feed. Review evidence by category, date, relevance, impact, competitor and verification. Each model interpretation is displayed apart from its source quote.", 18)
    details = page.get_by_test_id("stExpander").first
    if details.count():
        details.locator("summary").click()
    caption(page, "The rank combines business relevance, impact, urgency, source credibility, recency and novelty. A fetched quote proves it appeared at the cited URL; it does not independently corroborate the claim.", 20)

    section(page, "Monday Brief", "Monday Morning Brief")
    caption(page, "8 / Executive brief. The saved sample uses reviewed public evidence, ranked by the app. It has a five-item summary, opportunities, threats, action owners and an evidence appendix.", 22)
    appendix = page.get_by_role("heading", name="Source Appendix", exact=True)
    if appendix.count():
        appendix.scroll_into_view_if_needed()
    caption(page, "The appendix gives original links and attributable quotes. The owner can update recommended actions and export the same report to Markdown or PDF.", 19)

    for name in ("Automattic", "Starbucks"):
        select_company(page, name)
        page.get_by_role("heading", name=f"Monday Morning Brief — {name}", exact=True).wait_for()
        page.get_by_role("heading", name=f"Monday Morning Brief — {name}", exact=True).scroll_into_view_if_needed()
        caption(page, f"9 / Reusability. {name} uses the same pipeline. The saved report reflects that company's public sources and different decision context.", 20)

    show_scope_change(page)


def show_unseen_company(page: Page, origin: str, api: DemoAPI) -> None:
    company = next(row for row in api.get("/companies") if row["name"] == "Buffer")
    path = f"/companies/{company['id']}"
    run = next(row for row in api.get(f"{path}/discovery-runs") if row["id"] == 1)
    job = next(row for row in api.get(f"{path}/job-runs?job=brief") if row["trigger"] == "scheduler")
    page.goto(origin)
    page.get_by_role("heading", name="Company Setup").wait_for()
    select_company(page, "Buffer")

    section(page, "Signal Stack")
    row = page.get_by_text(f"Run {run['id']} · {run['status']} · {run['started']}", exact=True)
    row.click()
    row.scroll_into_view_if_needed()
    caption(page, f"11 / Unseen company. A fresh Buffer workspace produced {run['competitor_count']} named alternatives "
            "through public discovery. The run shows the searches and the provider failures.", 14)

    section(page, "Settings")
    row = page.get_by_text(f"brief · {job['status']} · scheduler · {job['started']}", exact=True)
    row.click()
    row.scroll_into_view_if_needed()
    caption(page, f"12 / Automatic brief. The local scheduler claimed the weekly slot after source approval. "
            f"The saved run is {job['status']} and records the crawl and model results.", 14)

    section(page, "Monday Brief", "Monday Morning Brief")
    page.get_by_role("heading", name="Source Appendix", exact=True).scroll_into_view_if_needed()
    caption(page, "The report cites the fetched source for the ranked development. Coverage gaps remain visible for "
            "categories without approved evidence.", 14)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ui", default="http://127.0.0.1:8502/")
    parser.add_argument("--api", default="http://127.0.0.1:8001")
    parser.add_argument("--buffer-ui", help="Streamlit URL for the separate Buffer validation workspace.")
    parser.add_argument("--buffer-api", help="FastAPI URL for the separate Buffer validation workspace.")
    parser.add_argument("--output", type=Path, default=Path(__file__).resolve().parent / "signal-stack-demo.webm")
    parser.add_argument("--preview", action="store_true", help="Run the navigation without recording a full-duration video.")
    args = parser.parse_args()
    if bool(args.buffer_ui) != bool(args.buffer_api):
        parser.error("Pass both --buffer-ui and --buffer-api to record the unseen-company workflow.")
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome", args=["--no-proxy-server"])
        recording = {} if args.preview else {"record_video_dir": args.output.parent / ".recording",
                                              "record_video_size": {"width": 1280, "height": 800}}
        context = browser.new_context(viewport={"width": 1280, "height": 800}, **recording)
        page = context.new_page()
        page.demo_speed = 0.025 if args.preview else 1
        try:
            try:
                record(page, args.ui, DemoAPI(args.api))
                if args.buffer_ui:
                    show_unseen_company(page, args.buffer_ui, DemoAPI(args.buffer_api))
            finally:
                context.close()
            if page.video:
                page.video.save_as(args.output)
                page.video.delete()
                print(args.output)
            else:
                print("Streamlit walkthrough navigation passed.")
        finally:
            browser.close()


if __name__ == "__main__":
    main()
