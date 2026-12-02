# Signal Stack: three-company demo

The demo uses real public pages collected through the approved-source crawl. The samples cover the week of **November 30, 2026**.

| Company | Industry | Approved sources | Unique collected versions | Sample brief |
| --- | --- | ---: | ---: | --- |
| MeetUniversity | Study-abroad counselling | 28 | 17 | [PDF](reports/meetuniversity.pdf) · [Markdown](reports/meetuniversity.md) |
| Automattic (WordPress.com and WooCommerce) | Hosted publishing and commerce | 7 | 29 | [PDF](reports/automattic.pdf) · [Markdown](reports/automattic.md) |
| Starbucks | Coffeehouse retail and coffee procurement | 13 | 11 | [PDF](reports/starbucks.pdf) · [Markdown](reports/starbucks.md) |
| **Total** | **3 industries** | **48** | **57** | |

**Deliverables:** [6:42 Streamlit walkthrough, including Buffer](signal-stack-demo.webm) · [Starbucks scope-change close-up](starbucks-scope-change.webm) · [Evidence and operational history](evidence.json) · [Reviewed public sources](sources.csv) · [Test evidence](test-results.txt) · [Local setup](../README.md#run-locally) · [Technical notes](../docs/technical.md).

The collection count uses distinct public document versions with exact-hash observations from currently approved sources. Repeated copies count once. The evidence export records URLs, excerpts, hashes, publication metadata where available, first/last observation timestamps, approval decisions, and failures. MeetUniversity's 28 approvals cover six customer, ten competitor, and twelve market/regulatory sources. Its seven reviewed competitor profiles cite a fetched comparison. Search candidates show Specific, Recent, and Credible scores; manually entered sources start with unchecked scores and carry their reviewed monitoring reasons.

## Interview and evidence quality

All three demo companies have **10 completed turns** each. MeetUniversity's interview includes two follow-ups and one skipped internal question. The customer follow-up was edited to record the evidence that would trigger a funding checklist review. Answers and monitoring scope are demo assumptions. The official-site profiles have eight reviewed verbatim facts across the three companies. MeetUniversity's seven competitor and substitute profiles cite a fetched comparison published by Yocket, itself a competitor.

The low-memory run used local Ollama with `qwen2.5:0.5b`. A later MeetUniversity research run fetched the site and saved six verbatim marketing excerpts, which were removed during review because they did not describe the counselling offering clearly. The run and earlier model failures remain in the research history. The sample reports use manually reviewed excerpts from the actual crawl; ranking, citations, report assembly and exports use the app. Some sources returned HTTP errors, were blocked or had unreadable extraction. Customer coverage uses public guidance and offer comparisons where direct customer testimony is unavailable. No founder answers or private company records were supplied, so every report shows an internal intelligence gap.

Starbucks discovery returned five named candidates, with one supported by an approved page. Automattic's final discovery did not substantiate a competitor shortlist. The evidence log retains the provider failures and the rejection of a search result that described its own product.

## Starbucks: change the monitoring focus

1. **Baseline, discovery run 4:** seasonal drinks, rewards, competing offers, commodity prices and store operations. A market search included `coffeehouses seasonal drinks rewards green coffee procurement commodity prices impacts latest industry news`.
2. **Revised focus, discovery run 6 / audit job 10:** EU deforestation rules and green-coffee import traceability. The market search included `European Union deforestation EUDR geolocation traceability due diligence green coffee regulation official guidance`.
3. **Result:** the audit flagged nine approved source descriptions for reassessment, including the holiday menu comparison and Dutch Bros’ seasonal lineup. The ten recommended entries, some shared across categories, include the European Commission’s [EUDR implementation page](https://green-forum.ec.europa.eu/nature-and-biodiversity/deforestation-regulation-implementation_en) and [due-diligence guide](https://green-forum.ec.europa.eu/nature-and-biodiversity/deforestation-regulation-implementation/understand-due-diligence_en). These are search leads requiring review and approval. Two crawl checks failed; Google News RSS also failed. The recorded comparison has the exact queries, recommendations, and source-by-source reasons.
4. **Decision:** approved the Commission's due-diligence guide under Market (source `164`) and retained the existing sources while reviewing the new scope. The following crawl fetched one additional document and logged two source failures.

## Unseen-company validation: Buffer

In a fresh SQLite workspace, enter `Buffer` and `https://buffer.com/`. Run website research, opt in the public profile evidence, and add a public-safe `Monitoring focus` such as “Social media scheduling, creator analytics, and social media platform updates.” Answer the first interview question with a labeled demo assumption about scheduling and reporting for creators and small teams. Run discovery before adding any sources or competitor names.

The [Buffer validation export](buffer-validation.json) records **48 suggestions and five named competitor leads**. The keyword fallback handled the small model's invalid search plan, and the run kept the Google News redirect in its failure list. After approval of the discovered SocialPilot article in Market, saving Monday 09:00 UTC let the minute dispatcher catch the already-due weekly slot. Local Ollama `qwen2.5:1.5b` analyzed the fetched article and wrote a **completed scheduled brief** with one cited development. The quote describes how X counts impressions from clips and photo reposts. The small model's suggested action was broad and used the company name as owner; the current analysis substitutes a category-based role when that happens.

Two comparison sources were then approved for verification. One fetched successfully and one failed. On the final rediscovery the same five profiles were retained and each was upgraded using a verbatim comparison in the fetched page. The export retains the initial leads, later evidence, and access failure. To repeat the scheduled test, use `SCHEDULER_ENABLED=1` with an empty SQLite file, save a Monday time that has already passed in the current week, and keep the API running through the next minute tick. Discovery results and crawl access can vary.

## Reproduce locally

Run the API and UI in separate shells after installing the [project dependencies](../README.md#run-locally):

```powershell
$env:SQLITE_PATH = 'demo/signal_stack.sqlite3'
$env:CRAWL_SOURCE_LIMIT = '32'
$env:SCHEDULER_ENABLED = '0'
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8001
```

```powershell
$env:SIGNAL_STACK_API_URL = 'http://127.0.0.1:8001'
.\.venv\Scripts\python.exe -m streamlit run ui/app.py --server.address 127.0.0.1 --server.port 8502
```

Run each stage with `.\.venv\Scripts\python.exe -m demo.run_demo`:

1. `prepare` starts research and loads the reviewed approvals; `crawl` collects approved evidence. Use `interview` to save the public-context answers for the three companies.
2. To replay the Starbucks change before the new approval, mark the EUDR due-diligence guide Removed in **Source Manager**, then run `discovery --company Starbucks`. Run `focus --company Starbucks --focus 'European Union deforestation EUDR geolocation traceability due diligence for green coffee imports and procurement.'` and `audit --company Starbucks`. Review the new suggestions and approve the guide again if relevant.
3. `brief` runs the crawl/analysis/brief workflow, and `export` and `evidence` save results from FastAPI. `python -m demo.review_demo` checks the sample quotes against collected HTML and assembles the reviewed briefs. `--profiles` checks and saves the official-site profile edits. These review commands are tied to the captured evidence and may fail if live content has changed.

The included evidence and report exports can be opened without a live database. To re-record the browser walkthrough, install `playwright`, run `python -m playwright install chromium`, and use Chrome.
