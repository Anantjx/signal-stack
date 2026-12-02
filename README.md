---
title: Signal Stack
emoji: 📡
colorFrom: blue
colorTo: indigo
sdk: docker
app_port: 7860
---

# Signal Stack

Signal Stack turns company research and approved sources into an intelligence feed and a Monday Morning Brief. Streamlit calls FastAPI, and SQLite keeps your profile, interviews, document history, brief actions, and job logs.

**[Open the public demo](https://anantjx.github.io/signal-stack/)** to see the workflow, watch the recorded app walkthrough, and read the sample briefs. To research a new company or run the scheduler, use the local or Docker setup below.

## Run locally

Requires Python 3.11. From the project folder in PowerShell:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

If reusing an environment created without `pip`, first run `.\.venv\Scripts\python.exe -m ensurepip --upgrade`. On macOS/Linux use `python3.11 -m venv .venv`, `.venv/bin/python`, and `cp -n .env.example .env`.

Choose a schema-capable LLM in `.env`:

| Backend | Setup |
| --- | --- |
| Ollama (default) | Install [Ollama](https://ollama.com/), run `ollama pull qwen2.5:3b`, and start `ollama serve` if it is not already running. |
| Groq | Set `LLM_PROVIDER=groq` and a free-tier `GROQ_API_KEY`. Default model: `openai/gpt-oss-20b`. |
| Gemini | Set `LLM_PROVIDER=gemini` and a free-tier `GEMINI_API_KEY`. Default model: `gemini-3.1-flash-lite`. |

On a memory-constrained machine, try `ollama pull qwen2.5:1.5b` with `LLM_MODEL=qwen2.5:1.5b`, `LLM_BATCH_SIZE=2` and `OLLAMA_CONTEXT_SIZE=8192`. A smaller model may miss findings or produce less useful recommendations.

Start one API worker in the first terminal and Streamlit in the second:

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

```powershell
.\.venv\Scripts\python.exe -m streamlit run ui/app.py --server.address 127.0.0.1
```

Open [Signal Stack](http://127.0.0.1:8501) or the local [API docs](http://127.0.0.1:8000/docs). FastAPI initializes SQLite and upgrades the original document table on startup. [schema.sql](schema.sql) describes a blank database.

## Reproduce the demo

The [demo package](demo/README.md) includes three PDF and Markdown briefs, the recorded walkthrough, live collection evidence, the Starbucks focus-change comparison, and a fresh-company validation with Buffer.

1. In **Setup**, enter `MeetUniversity` and `https://www.meetuniversity.com/`, or enter another organization's public site. **Open workspace** opens its **Profile** and reuses a saved workspace for the same URL. Review the cited facts once research finishes and add or correct missing information.
2. In **Interview**, generate one question at a time. Save or skip each question; the ten-turn interview adapts to answers. Optionally select public-safe answers for discovery.
3. In **Signal Stack**, choose which public facts discovery can use and find sources. Review candidate URLs, reasons, scores, and competitor evidence. Search providers may be blocked or return few candidates; the run shows details. In **Source Manager**, approve useful candidates or add a public article or RSS/Atom feed in a relevant category. Internal CSV, Excel, PDF and text uploads also require approval before monitoring.
4. In **Settings**, choose **Run monitoring**, then **Refresh run history**. Monitoring crawls approved sources and analyzes new or changed evidence. Open **Intelligence Feed** to inspect ranks, evidence, interpretation, and filters.
5. In **Monday Brief**, choose **Run Monday brief**, refresh after the job finishes, and download Markdown or PDF. Assign recommended actions and change their status. The brief shows gaps when there is no meaningful development in the evidence.
6. In **Settings**, save your IANA timezone and Monday brief time to enable automatic briefing and source audits. Use **Run source audit** for an immediate health report and new source recommendations.

Live results depend on source access, publication dates, and the chosen model. For a repeatable demo with one approved RSS feed, a robots-blocked entry, a changed article, a ranked signal, PDF export, and a retained action status, run:

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests/test_monitoring.py::test_approved_crawl_feed_brief_and_action_tracking
```

Run everything with `.\.venv\Scripts\python.exe -m pytest -q`. Tests use temp databases and simulated sites/models.

## Configuration

| Setting | Default or purpose |
| --- | --- |
| `SQLITE_PATH` | `signal_stack.sqlite3`; an absolute path or a path relative to the repo. |
| `SIGNAL_STACK_API_URL` | `http://127.0.0.1:8000`; the API base the UI calls. |
| `LLM_PROVIDER`, `LLM_MODEL` | `ollama`, `groq`, or `gemini`; optional model ID override. |
| `OLLAMA_URL`, `GROQ_API_KEY`, `GEMINI_API_KEY` | Local Ollama URL (`http://127.0.0.1:11434`) or the selected cloud provider's API key. |
| `OLLAMA_CONTEXT_SIZE` | Local context window, default `16384`; lower it on memory-constrained machines. |
| `LLM_BATCH_SIZE`, `LLM_MAX_BATCHES`, `LLM_MIN_INTERVAL_SECONDS` | `4` documents per batch, `4` batches per run, and `12` seconds between hosted call starts. |
| `CRAWLER_CONTACT`, `CRAWL_SOURCE_LIMIT` | Optional public contact in the crawler user agent; `24` approved sources per run. |
| `SCHEDULER_ENABLED` | `1` enables the local dispatcher; company schedules begin when saved in Settings. |
| `SIGNAL_STACK_SCHEDULER_TOKEN` | Optional random bearer token for backup dispatch. Leave blank to disable that endpoint. |

## Deploy a free demo

For the public demo page, import this repository in Vercel with the **repository root** as the Root Directory. [`vercel.json`](vercel.json) builds the workflow page, sample reports, and video as static files. For an interactive app with company setup, live research, and scheduled runs, deploy the Docker app below.

Create a [Hugging Face Docker Space](https://huggingface.co/docs/hub/spaces-sdks-docker) on CPU Basic and upload or push the source tree with this README. The included [`Dockerfile`](Dockerfile) binds Streamlit and FastAPI internally, with Nginx on port 7860. Set `SIGNAL_STACK_WEB_USER` as a Space variable and `SIGNAL_STACK_WEB_PASSWORD` as a Space secret. Open the direct HTTPS `.hf.space` URL and sign in with those credentials. Set `LLM_PROVIDER` and the matching cloud key as a Space secret; local Ollama is not bundled in the image.

For backup scheduling, configure a random `SIGNAL_STACK_SCHEDULER_TOKEN` on the host and the same GitHub Actions repository secret. Set the GitHub repository variable `SIGNAL_STACK_URL` to the direct HTTPS app URL with no path. The [backup workflow](.github/workflows/signal-stack-backup.yml) runs hourly and can be started manually. Both triggers share the same SQLite job slots. You can disable the local dispatcher and use the backup alone; this reduces timing precision.

**Cost:** The local stack has no software fees; Ollama uses your storage, memory, and electricity. Groq/Gemini quotas and eligible models vary by account, region, and time. Use a free-tier account/project without paid billing; the app does not meter or cap provider-level spending if a billed key is supplied, and it never switches providers automatically. Public search can be throttled or disabled by the provider. Free Spaces can sleep, lose SQLite state at restart, and do not guarantee Monday delivery. GitHub-hosted workflow allowances and delays depend on the repository plan. Use a persistent disk and an always-on process if brief history and automatic delivery matter.

## Known limitations

- This is a single-operator app: no account roles, tenant authentication, or email delivery. The Docker proxy adds a shared login. Local FastAPI should stay bound to loopback. SQLite is plaintext and intended for one API process; back it up separately.
- Hosted providers receive research text and the profile/interview context used for their respective tasks. Only opted-in facts and answers go to public discovery or source analysis. Approved upload text is analyzed only via loopback Ollama configured with a local model. Keep sensitive data out of cloud demos.
- Crawling handles public static HTML and RSS/Atom. It does not render JavaScript, follow external feed-entry requests, or bypass robots.txt, authentication, bot challenges, or paywalls. Feed-only text remains unverified. Crawls use per-site pacing and bounded response sizes; they can miss changes between runs or older entries outside the feed limit.
- Source scoring, title similarity, and analysis are heuristics. `VERIFIED` means the quote was found at the attributed URL, not that the publisher's claim was independently confirmed. Unknown dates remain unknown. The model may miss developments, select a weak quote, or suggest unhelpful actions. Successful analyses are cached, so later model or profile edits do not rescore historical text.
- Uploads are limited to 5 MB and bounded parsed text. Image-only PDFs need a text layer; tables are flattened. PDF export uses standard fonts and has limited support for some scripts and emoji.
- The dispatcher can catch up inside the current week or month while the app is online. Failed or interrupted slots are recorded; use the manual buttons for retries. Missed periods while offline are not backfilled. The backup cannot work when the host is unreachable.

See the [technical notes](docs/technical.md) for architecture, ranking, brief structure, crawl boundaries, and recovery behavior.
