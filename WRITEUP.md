# Talent Market Scout Agent: write-up

## Architecture
The agent is one LangGraph `StateGraph` over a typed `ScoutState` (`agent/state.py`). Nodes follow the
work a CSM would do: **intake → clarify → plan → (review) → fetch ⇄ broaden → analyse (parallel) → aggregate → write brief**.
The two required decisions are conditional edges in the graph, not logic hidden in prompts:
`route_after_intake` (clear or ask) and `route_after_fetch` (enough postings, broaden, or analyse).

I split work by what each tool is good at. Gemini handles language: parsing the request, planning title
variants, deciding which searches to run through the `search_jobs` tool, extracting skills, and writing the
brief. Python handles numbers: dedupe, relevance filtering, salary normalisation, percentiles, skill counts
and confidence tags. The model never produces a statistic: `write_brief` overwrites confidence, the salary
band and lead skills with values computed from the postings, so every number in the brief traces back to data.

Analysis fans out with the `Send` API, one Gemini call per batch of up to 100 postings, and the batch results
merge through an `operator.add` reducer. That keeps each call well inside the context window and the free-tier
token limits, even for 500 postings.

## Human-in-the-loop
`clarify` calls `interrupt()` with 1-3 targeted questions when the role is a broad family ("Engineer") or the
location spans several markets ("Texas"). The `MemorySaver` checkpointer stores the paused state under the
run's `thread_id`; the UI or CLI resumes with `Command(resume=answers)`, the answers are appended to `qa`,
and the graph returns to `intake`, which re-parses with the answers in context. If an answer is still vague,
it may ask once more; after two rounds it proceeds with its best interpretation and lists the assumptions in
the run notes. An optional second pause, `review_plan`, lets the user edit the search plan before any API
calls. A LangGraph `Store` remembers each user's currency preference across runs.

## What the real runs showed
- *Data Analyst, Bangalore* went straight through. Only about 11% of postings disclose pay, so the
  salary insight is tagged Low confidence even though demand insights are High.
- *Engineer, Texas* paused with two questions (which engineer, which city). "All of Texas" was accepted
  and recorded in the run notes. One employer, DataAnnotation, made up a third of the postings, which the
  brief surfaces; a recruiter should read the volume with that in mind.
- Free-tier Gemini hit its daily quota (429) mid-run; the fallback model finished the brief.

## Failure modes (honest)
- **The outlook is inferred from demand only.** Adzuna has no candidate-supply data, so "Hard to fill" versus
  "Competitive" is a judgement from volume, freshness, employer count and pay spread.
- **Salary period is guessed by magnitude.** A low annual salary can be read as monthly; estimated salaries are
  excluded, which can leave few data points in some markets.
- **Relevance is keyword-based** on titles, so it can keep a few false positives ("Data Analyst Intern" in a
  senior search) or drop unusually titled matches.
- **Skills come from truncated descriptions** (Adzuna returns snippets), so less prominent skills are
  under-counted.
- **The LLM can mis-judge ambiguity:** it may ask about a request that was clear enough, or accept one that wasn't.
- **State is in memory:** a redeploy loses paused runs and saved preferences.
- **Free-tier LLM quota** can run out mid-run; the fallback model and the deterministic fallbacks keep
  it from crashing, but the brief is weaker when they kick in (shown under Warnings).
- **One employer can dominate** the sample (agencies and aggregators repost heavily); the brief shows
  top-employer counts but does not down-weight them.

## What's next
- Persistent checkpointer and store (SQLite or Postgres) so pauses and preferences survive restarts.
- A supply signal (for example, candidate profile counts) to ground the hiring outlook.
- An LLM relevance check on borderline titles, and fetching full descriptions for better skill coverage.
- Seniority-aware pay bands, and a live FX API instead of static rates.
- An evaluation set of requests with expected clarifications and sanity ranges, run in CI.
