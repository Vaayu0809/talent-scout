# Talent Market Scout Agent: write-up

Dec 14, 2026 · @Ankur Bharati

Talent Market Scout is a LangGraph agent that turns a hiring request such as "Data Analyst, Bangalore" into a market brief covering demand, pay, skills and hiring outlook, built from live Adzuna postings with Gemini. It asks clarifying questions when a request is vague and returns the brief as JSON and Markdown. Repo: [github.com/Vaayu0809/talent-scout](https://github.com/Vaayu0809/talent-scout).

## Architecture

The agent is one `StateGraph` of nine nodes over a typed `ScoutState`, with each routing decision made by a conditional edge rather than hidden in a prompt.

**Flow:** intake → clarify (loop, max 2) → plan\_search → review\_plan (optional) → fetch ⇄ broaden (max 2 retries) → analyse\_batch × N (parallel, `Send` API) → aggregate → write\_brief.

- **Routing in edges.** `route_after_intake`: clear goes to planning, unclear to `clarify`. `route_after_fetch`: under 20 relevant postings goes to `broaden` (max 2 retries); otherwise one parallel batch per 100 postings via `Send`.
- **Tool calling.** Gemini, bound to the Adzuna `search_jobs` `@tool`, chooses titles and pages from the result counts; code dedupes, filters titles and tops up if it stops short.
- **LLM for language, code for numbers.** Gemini parses, plans, extracts skills and writes prose as Pydantic objects. Python computes pay (median, middle 50%, share disclosed), recency, employers and skill counts, and sets confidence (High ≥ 30 postings, Medium 10 to 29, Low < 10). Append-only state fields use `operator.add` so parallel batches can write together.

Why: every decision stays visible and testable, and no number in a client brief is invented by the model.

## Human-in-the-loop

The agent pauses before any search when the request is ambiguous, and optionally a second time to let the user approve the search plan.

- **Clarify.** For a broad role ("Engineer") or a multi-market location ("Texas"), `clarify` calls `interrupt()` with 1 to 3 questions offering options. Clear requests skip it.
- **Resume.** `MemorySaver` keeps the paused state under the run's `thread_id`; the UI resumes with `Command(resume=answers)` on that thread, the answers join state, and `intake` re-reads the request. After two vague rounds it proceeds and records its assumptions.
- **Optional plan review** pauses again so the user can edit titles, location and date window before any API call. A LangGraph Store remembers each user's currency.

## Failure modes

Most of what the agent gets wrong comes from the data it can see, not from the graph.

- **Outlook is inferred.** Adzuna has postings, not candidates, so the rating is a judgement from volume, freshness, employer count and pay spread.
- **Thin pay data.** Only 7% to 15% of postings disclosed pay; the Bangalore band rests on 5 postings (tagged Low). Pay periods are guessed from magnitude.
- **Snippets miss skills.** Descriptions are truncated; the top Bangalore skill appeared in only 6 of 69 postings.
- **Keyword relevance and concentration.** The title filter can drop odd titles or keep junior ones; one employer was 34 of 102 Texas postings and isn't down-weighted.
- **Quota and memory.** Free-tier Gemini returned 429 and 503 errors; fallbacks prevented crashes but weaken the brief. In-memory state is lost on restart.

## What's next

With more time I would improve the evidence first, then reliability.

1. A candidate-supply signal so "Hard to fill" is measured, not inferred.
2. Full descriptions from a second source, and pay by seniority.
3. An LLM check on borderline titles, and a flag when one employer exceeds 25%.
4. Persistent SQLite or Postgres memory, and a 20 to 30 request evaluation set in CI.
