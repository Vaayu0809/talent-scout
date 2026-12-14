# Talent Market Scout Agent

A human-in-the-loop agent, built with **LangGraph** and **LangChain**, that turns a hiring request
like *"Data Analyst, Bangalore"* into an evidence-backed talent market brief: how many jobs are open,
what they pay, which skills employers want, and how hard the role will be to hire.

It asks clarifying questions when a request is vague (*"Engineer, Texas"*), pulls live postings from the
[Adzuna](https://developer.adzuna.com/) jobs API through tool calling, analyses them, and returns the
brief as JSON and Markdown. LLM: Google Gemini.

**Live demo:** _add your Streamlit Cloud link here_ · **Demo video:** _add your link here_

## How it works

```mermaid
graph TD
  START([start]) --> intake
  intake -.unclear.-> clarify["clarify (interrupt)"]
  clarify --> intake
  intake -.clear.-> plan_search
  plan_search -.review on.-> review_plan["review_plan (interrupt)"]
  plan_search -.review off.-> fetch
  review_plan --> fetch
  fetch -.too few, retries left.-> broaden
  broaden --> fetch
  fetch -.enough or retries used.-> analyse_batch["analyse_batch x N (Send, parallel)"]
  fetch -.no postings at all.-> aggregate
  analyse_batch --> aggregate
  aggregate --> write_brief
  write_brief --> END([end])
```

| Node | What it does |
|---|---|
| `intake` | Gemini parses the request into role, location, country, seniority, work mode, currency, and decides `is_clear`. Loads a saved currency preference from the Store. |
| `clarify` | **Pause #1.** `interrupt()` shows 1-3 targeted questions; the run resumes with `Command(resume=answers)` and goes back to `intake`. Max 2 rounds, then it proceeds and records assumptions. |
| `plan_search` | Gemini drafts a search plan: title variants, broader fallback titles, location, date window, relevance keywords. |
| `review_plan` | **Optional pause #2.** The user approves or edits the plan before any API calls. |
| `fetch` | Gemini is bound to the `search_jobs` `@tool` and decides which searches (and pages) to run. Results are deduped and filtered for relevance. |
| `broaden` | If fewer than 20 relevant postings: retry 1 adds broader titles and a 90-day window, retry 2 drops the city filter. Max 2 retries, then it continues and says so in the brief. |
| `analyse_batch` | One Gemini call per batch of up to 100 postings, fanned out in parallel with the `Send` API, extracting canonical skills per posting. |
| `aggregate` | Pure Python: demand (volume, recency, top employers), pay (median, middle 50%, share disclosing, in one currency and period), skills (counted once per posting, variants merged). |
| `write_brief` | Gemini writes the summary, insights and outlook as a Pydantic `BriefDraft`. Code then sets the confidence tags, salary band and lead skills from the computed data, so every number traces back to postings. |

### Key design decisions
- **LLM for language, Python for numbers.** Gemini extracts skills and writes prose; medians, percentiles and counts are computed in `agent/analysis.py`. The model never produces a statistic we can't trace.
- **Confidence is a rule, not a vibe:** High is 30 or more postings behind an insight, Medium is 10 to 29, Low is under 10 (`agent/config.py`).
- **Salary cleaning:** Adzuna-estimated salaries (`salary_is_predicted`) are excluded from "disclosed pay". Hourly and monthly figures are detected by magnitude and annualised (x2080, x12). Optional currency conversion uses static rates and is flagged in the run notes.
- **Graceful degradation:** Adzuna calls retry with backoff on 429s and timeouts and never raise. Every LLM call retries, then falls back to a second Gemini model, then to a deterministic path (comma-split intake, plan from the role name, keyword skill matching, template brief). Failures show up under *Warnings* in the brief instead of crashing.
- **Memory:** a `MemorySaver` checkpointer keeps paused runs per `thread_id`; an `InMemoryStore` remembers each user's currency preference across runs.

### State
See `agent/state.py`; every field is commented. Append-only fields (`qa`, `queries`, `batch_skills`,
`assumptions`, `warnings`) use an `operator.add` reducer so parallel batches can write at the same time.

## Assessment requirements: where each one lives

| Requirement | Where |
|---|---|
| LangGraph `StateGraph` with a typed state | `agent/graph.py`, `agent/state.py` (every field commented) |
| Clarify pause with `interrupt()`, resumed with `Command(resume=...)` | `nodes.clarify`; resumed in `cli.py` and `app.py` |
| Checkpointer so a paused run resumes on the same thread | `MemorySaver` in `build_graph`, one `thread_id` per run |
| Conditional edges: clarify or skip, enough postings or fetch again | `route_after_intake`, `route_after_fetch` |
| Jobs API as a `@tool` bound to the model | `agent/tools.py` `search_jobs`; `bind_tools` in `agent/llm.py`, used by `nodes.fetch` |
| Structured output through Pydantic | `agent/schemas.py`; `with_structured_output` in `agent/llm.py` |
| Plan: title variants, location, date range, target postings | `SearchPlan` schema, `nodes.plan_search` |
| Dedupe; broaden at most twice, then continue and say so | `analysis.dedupe`, `nodes.broaden`, warning in run notes |
| Batch when > 200 postings, then merge | `Send` fan-out to `analyse_batch` (100 per batch), merged in `aggregate` |
| Demand, pay (median, middle 50%, share disclosing, one currency and period), skills (once per posting, variants merged) | `agent/analysis.py` |
| Brief as JSON and Markdown with summary, insights + confidence + posting counts, recommendations, outlook, run notes | `MarketBrief` schema, `nodes.write_brief`, `agent/render.py` |
| Edge cases: > 200 postings, niche roles, vague requests or answers, messy salaries, API errors | `tests/test_graph.py` covers each one |
| Good to have: web UI, second pause (plan review), `Send` API, retries and fallback model | `app.py`, `nodes.review_plan`, `nodes.route_after_fetch`, `agent/llm.py` |
| Stretch: long-term memory with a LangGraph Store | `InMemoryStore` remembers each user's currency (`nodes.intake` / `write_brief`) |
| Two sample runs | `samples/data_analyst_bangalore`, `samples/engineer_texas` |
| Write-up | `WRITEUP.md` |

## Setup

```bash
git clone <your repo url> && cd talent-scout
python -m venv .venv
source .venv/bin/activate          # macOS/Linux
# .venv\Scripts\Activate.ps1      # Windows PowerShell
pip install -r requirements.txt
cp .env.example .env               # Windows: copy .env.example .env   (then fill in the keys)
```

Keys (both free):
- `GOOGLE_API_KEY` from [Google AI Studio](https://aistudio.google.com/apikey). Check which models your key can use and their limits at aistudio.google.com/rate-limit, and set `GEMINI_MODEL` / `GEMINI_FALLBACK_MODEL` to match.
- `ADZUNA_APP_ID` and `ADZUNA_APP_KEY` from [developer.adzuna.com](https://developer.adzuna.com/).

## Run

```bash
# Terminal
python cli.py "Data Analyst, Bangalore" --out samples/data_analyst_bangalore
python cli.py "Engineer, Texas" --out samples/engineer_texas
python cli.py "Product Manager, London" --review-plan     # also pause to approve the plan

# Web UI
streamlit run app.py

# Tests (offline: Gemini and Adzuna are faked)
pytest -q
```

## Deploy (Streamlit Community Cloud, free)
1. Push this repo to GitHub as a **public** repo (`.env` is git-ignored).
2. Go to [share.streamlit.io](https://share.streamlit.io), sign in with GitHub, click **Create app**, choose the repo, branch `main`, file `app.py`.
3. Under **Advanced settings → Secrets**, paste:
   ```toml
   GOOGLE_API_KEY = "..."
   ADZUNA_APP_ID = "..."
   ADZUNA_APP_KEY = "..."
   GEMINI_MODEL = "gemini-3.6-flash"
   GEMINI_FALLBACK_MODEL = "gemini-3.1-flash-lite"
   ```
4. Deploy. The app reads these secrets into environment variables at start-up.

## Project layout
```
agent/
  config.py     thresholds, limits, countries, FX table
  state.py      typed graph state
  schemas.py    Pydantic models (LLM outputs and the final brief)
  prompts.py    all prompts
  llm.py        Gemini calls with retry and fallback model
  tools.py      Adzuna API + the @tool
  analysis.py   dedupe, salary normalisation, skill merging, statistics
  nodes.py      graph nodes and routing functions
  graph.py      graph wiring, checkpointer and store
  render.py     JSON brief -> Markdown
app.py          Streamlit UI
cli.py          terminal runner, writes samples/
samples/        two sample runs
tests/          offline tests with fake Gemini and Adzuna
```

## Known limitations
- **Demand only, no supply.** Adzuna shows job postings, not candidates, so the hiring outlook is inferred from demand signals (volume, freshness, employer count, pay spread) and is a judgement, not a measurement.
- **Salary period is guessed** from the size of the number; a very low annual salary could be misread as monthly.
- **Adzuna coverage** is 19 countries; descriptions are truncated (about 500 characters), so skills buried later in an ad are missed.
- **Relevance filter is keyword-based** on titles, so it can drop well-titled but unusual matches or keep a few false positives.
- **In-memory checkpointer and store** reset when the app restarts; a paused run or saved preference does not survive a redeploy. Swap in `SqliteSaver` or Postgres for persistence.
- **FX rates are static** approximations.
- **Free-tier Gemini limits** can cause throttling on large runs; retries and the fallback model soften this.
