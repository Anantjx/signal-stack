# Signal Stack technical notes

## Architecture

The `ui/` Streamlit process calls the JSON API in `app/api/`. FastAPI owns SQLAlchemy sessions, SQLite in WAL mode, LLM calls, and jobs. The database retains company facts, interviews, source decisions, extracted document versions, observation links, signals, briefs, and actions. SQLite foreign keys protect linked records; application queries scope reads and updates to the selected company. `app/migrations.py` upgrades the original upload-only `documents` table in a write transaction while preserving existing IDs and text. `schema.sql` is the fresh-install schema.

## Source discovery and review

Website research validates model-proposed facts against fetched text. If it finds no verified fact, it can preserve a public homepage description as an attributable starting point. `app/services/discovery.py` creates two searches per public category using opted-in profile facts and interview answers. It falls back to keyword queries when the model fails and searches for explicit company comparisons. Named lists in comparison snippets can contribute candidates even without a model response. A search-only lead is unverified until an approved crawl supplies the original quote or a verbatim comparison naming both businesses. Repeat discovery preserves fetched and reviewed evidence. Specific, Recent, and Credible scores use query overlap, publication dates, and publisher cues. Changing an opted-in `Monitoring focus` stores the old and new scopes, matching candidates, and sources to reassess. Approval and removal decisions are manual and logged. Internal sources come from uploads.

## Crawling and version history

`app/services/crawling.py` selects approved sources, starting with the least recently checked. `app/crawler/monitor.py` extracts HTML via trafilatura, with a visible-text fallback, and parses up to twelve RSS/Atom entries. The transport honors robots.txt, crawl-delay and request-rate with at least two seconds between same-host requests, limits response size, rejects non-public addresses, and checks redirects within the site. A feed can supply an excerpt and an external item link without requesting the external site. Draft, removed, and dead-status sources are excluded. A 404/410 is recorded as a *health* result, so the owner can review it without losing the prior approval decision.

URLs drop fragments and common tracking parameters. The app hashes normalized extracted text with SHA-256. A changed hash at the same URL becomes a new observation and usually a new document version. Exact copies reuse the same document. Across URLs, a similar headline plus high body overlap and matching number tokens can be treated as a syndicated copy. For these copies, the observation retains the original URL, title, hash, snippet, and dates; the canonical document retains the full text used for analysis. `crawl_runs` and `crawl_source_results` record per-run counts, source health, and failures.

## Analysis and ranking

The structured-output wrapper supports local Ollama, Groq, and Gemini. By default, analysis reviews four documents per call. From the first 8,000 characters of each, it sends up to eight excerpts, keeping the opening and prioritizing remaining passages for change and context terms. Smaller models can use fewer documents per call. Analysis validates document IDs and verbatim quotes before saving. Event dates require an explicit ISO date in the evidence; publication and observation times have separate fields. HTML quotes are `VERIFIED`, feed excerpts `UNVERIFIED`, and private documents `USER_PROVIDED`. Business area, opportunity/threat/neutral label, interpretation, action, and owner role are judgment fields. Analysis caches outcomes by document version. Invalid replies get one repair attempt; failures remain eligible for a future run.

Rank is a weighted score on a 0–100 scale:

```text
0.25 × relevance + 0.25 × impact + 0.15 × urgency
  + 0.15 × credibility + 0.10 × recency + 0.10 × novelty
```

The model scores relevance, impact, and urgency. Credibility averages the source reliability and evidence strength; source reliability is the 0–5 source score scaled by 20, with a 20-point floor for a fetched HTML quote. Evidence strength is 90 for HTML, 45 for RSS-only, and 50 for internal documents. Recency starts at 100 and loses six points per day based on the event or publication date, or is zero when undated or future-dated. Novelty is 100 for a new item and 65 for a changed version. Components and an explanation are stored with every signal; the rank does not change as the document ages.

## Monday brief and actions

The scheduled and manual brief job runs crawl → analysis → deterministic assembly. Its local week begins Monday; the evidence window starts the previous Monday and ends at the time of the run. Automatic briefs exclude known event or publication dates outside the window. The demo reviewer can select standing guidance observed in the window while keeping its original publication date. Sections include a five-item executive summary, four intelligence categories, opportunities, risks, actions, a watch list, and a source appendix. Gaps and partial coverage are visible. The same saved brief produces Markdown and PDF. One brief per company/week is updated on rerun, with existing action status and owner retained.

## Scheduling and reliability

APScheduler checks every minute for due company settings. The Monday slot uses the saved local time and IANA timezone; the audit defaults to monthly on day 1. Optional monitoring and discovery refresh use fixed UTC-hour and local-date intervals. A unique scheduled slot and a single active operational job per company arbitrate between the local dispatcher and the GitHub backup endpoint. Audit reruns source checks, reports dead URLs and duplicates, flags inactivity after 30 days or two consecutive degraded checks, and lists unapproved recommendations from discovery. Source decisions remain manual.

Network operations run outside long write transactions. Crawl results commit source by source, analysis commits batch by batch, and the brief and its actions are saved together. On restart, incomplete run records are marked failed. The dashboards retain errors and partial reports; manual retries reuse cached work. SQLite and the in-process workers are intended for a single service instance. The free Docker deployment is a demo and cannot promise disk persistence or job timing.
