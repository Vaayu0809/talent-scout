
from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone

from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage
from langgraph.store.base import BaseStore
from langgraph.types import Send, interrupt

from . import analysis, config, llm, prompts
from .render import render_markdown
from .schemas import (BatchSkills, BriefDraft, HiringOutlook, Insight, MarketBrief, ParsedRequest,
                      QA, Recommendations, RunNotes, SalaryBand, SearchPlan)
from .state import ScoutState
from .tools import fetch_jobs, search_jobs

log = logging.getLogger(__name__)
PREFS_NS = ("preferences",)




def intake(state: ScoutState, *, store: BaseStore) -> dict:
    """Parse the request (plus any answers so far) into structured fields."""
    qa_text = "\n".join(f"Q: {x['question']}\nA: {x['answer']}" for x in state.get("qa", []))
    user = f"Hiring request: {state['request']}\n" + (f"\nClarifications so far:\n{qa_text}" if qa_text else "")
    if state.get("clarify_rounds", 0) >= config.MAX_CLARIFY_ROUNDS:
        user += "\n\nNo more questions may be asked. Make your best reasonable interpretation and set is_clear=true."
    update: dict = {}
    try:
        parsed = llm.call_structured(ParsedRequest, prompts.INTAKE, user)
    except llm.LLMError as e:
        parsed = _fallback_parse(state["request"])
        update["warnings"] = [f"Intake model failed, used a simple comma split: {e}"[:200]]

    if parsed.country_code:
        parsed.country_code = parsed.country_code.lower()
    if parsed.country_code and parsed.country_code not in config.ADZUNA_COUNTRIES:
        update.setdefault("warnings", []).append(
            f"Country '{parsed.country_code}' is not covered by Adzuna.")
        parsed.is_clear = False
        parsed.questions = parsed.questions or [
            "Adzuna does not cover that country. Which supported country should I search instead "
            "(e.g. India, US, UK, Canada, Australia, Germany, Singapore)?"]
        parsed.country_code = None

    # Out of questions: proceed, but record what we assumed.
    if not parsed.is_clear and state.get("clarify_rounds", 0) >= config.MAX_CLARIFY_ROUNDS:
        parsed.is_clear = True
        assumed = []
        if not parsed.role:
            parsed.role = state["request"].split(",")[0].strip()
            assumed.append(f"role taken as '{parsed.role}'")
        if not parsed.country_code:
            parsed.country_code = "in"
            assumed.append("country defaulted to India")
        update["assumptions"] = [
            "Request stayed ambiguous after clarification; proceeded with best interpretation"
            + (f" ({'; '.join(assumed)})" if assumed else "") + "."
        ] + [f"Unresolved: {a}" for a in parsed.ambiguities]

    # Currency: explicit request > remembered preference > local currency.
    local = config.ADZUNA_COUNTRIES.get(parsed.country_code or "", "USD")
    target = (parsed.currency or "").upper() or None
    if not target and store is not None:
        pref = store.get(PREFS_NS, state.get("user_id", "default"))
        if pref and pref.value.get("currency"):
            target = pref.value["currency"]
            update.setdefault("assumptions", []).append(
                f"Used your saved currency preference ({target}) from a previous run.")
    if target and target not in config.FX_TO_USD:
        update.setdefault("warnings", []).append(f"Currency {target} not supported; using {local}.")
        target = None
    update.update(parsed=parsed.model_dump(), local_currency=local, target_currency=target or local)
    return update


def _fallback_parse(request: str) -> ParsedRequest:
    parts = [p.strip() for p in request.split(",") if p.strip()]
    return ParsedRequest(role=parts[0] if parts else request, location=parts[1] if len(parts) > 1 else None,
                         country_code=None, is_clear=False,
                         questions=["Which country is this role in?"])


def route_after_intake(state: ScoutState) -> str:
    return "plan_search" if state["parsed"]["is_clear"] else "clarify"


# =============================================================== 2. clarify (HITL pause)

def clarify(state: ScoutState) -> dict:
    """Pause the graph and ask 1-3 questions. Resumes here with Command(resume=answers)."""
    questions = (state["parsed"].get("questions") or ["Could you specify the exact role and city?"])[:3]
    answers = interrupt({"type": "clarify", "questions": questions,
                         "ambiguities": state["parsed"].get("ambiguities", [])})
    # Accept a list (one answer per question), a dict {question: answer}, or a single string.
    if isinstance(answers, dict):
        answers = [answers.get(q, "") for q in questions]
    elif isinstance(answers, str):
        answers = [answers] + [""] * (len(questions) - 1)
    qa = [{"question": q, "answer": (a or "").strip() or "(no answer)"} for q, a in zip(questions, answers)]
    return {"qa": qa, "clarify_rounds": state.get("clarify_rounds", 0) + 1}



def plan_search(state: ScoutState) -> dict:
    p = state["parsed"]
    user = json.dumps({k: p.get(k) for k in ("role", "location", "country_code", "seniority", "work_mode")})
    try:
        plan = llm.call_structured(SearchPlan, prompts.PLAN, user)
    except llm.LLMError as e:
        role = p.get("role") or state["request"]
        plan = SearchPlan(title_variants=[role], broader_titles=[], where=p.get("location") or "",
                          country_code=p.get("country_code") or "in",
                          relevance_keywords=[w for w in re.findall(r"[a-z]+", role.lower()) if len(w) > 2][:3] or [role.lower()])
        return {"plan": plan.model_dump(), "fetch_round": 0, "retries": 0,
                "warnings": [f"Planner model failed, used the role as the only search title: {e}"[:200]]}
    plan.country_code = p.get("country_code") or plan.country_code  # intake is the source of truth
    plan.target_postings = config.TARGET_POSTINGS
    plan.relevance_keywords = [k.lower() for k in plan.relevance_keywords]
    return {"plan": plan.model_dump(), "fetch_round": 0, "retries": 0}


def route_after_plan(state: ScoutState) -> str:
    return "review_plan" if state.get("review_plan") else "fetch"


def review_plan(state: ScoutState) -> dict:
    """Optional second pause: the user approves or edits the plan before any API calls."""
    reply = interrupt({"type": "review_plan", "plan": state["plan"]})
    if not isinstance(reply, dict) or not reply.get("plan"):
        return {"qa": [{"question": "Approve the search plan?", "answer": "approved as drafted"}]}
    edited = {**state["plan"], **{k: v for k, v in reply.get("plan", {}).items() if v not in (None, "", [])}}
    plan = SearchPlan.model_validate(edited)
    return {"plan": plan.model_dump(),
            "qa": [{"question": "Approve the search plan?", "answer": f"edited: {json.dumps(reply.get('plan'))}"}]}


def fetch(state: ScoutState) -> dict:
    """Let the model call the jobs tool, then dedupe and keep relevant postings."""
    plan = state["plan"]
    messages = [SystemMessage(prompts.FETCH.format(max_calls=config.MAX_TOOL_CALLS_PER_ROUND)),
                HumanMessage(f"Search plan:\n{json.dumps(plan, indent=1)}\n"
                             f"This is fetch round {state.get('fetch_round', 0) + 1}.")]
    new_jobs, queries, warnings, calls = [], [], [], 0
    pages: dict[tuple, dict] = {}  # (what, where, days) -> last page fetched and total matches

    def run(args: dict) -> dict:
        res = fetch_jobs(**{k: args[k] for k in args if k in ("what", "where", "country", "max_days_old", "page")})
        queries.append(_describe_query(args, res))
        if res.get("error"):
            warnings.append(f"Jobs API: {res['error']}")
        new_jobs.extend(res["jobs"])
        key = (args["what"].lower(), args.get("where", ""), args.get("max_days_old", 30))
        pages[key] = {"page": max(args.get("page", 1), pages.get(key, {}).get("page", 0)),
                      "total": res["count"], "full": len(res["jobs"]) >= config.RESULTS_PER_PAGE}
        return res

    def relevant_now() -> list[dict]:
        unique, _ = analysis.dedupe(state.get("all_postings", []) + new_jobs)
        return [j for j in unique if analysis.is_relevant(j, plan["relevance_keywords"])]

    try:
        for _turn in range(3):  # model looks at counts and may ask for more pages
            ai = llm.call_with_tools([search_jobs], messages)
            if not ai.tool_calls:
                break
            messages.append(ai)
            for tc in ai.tool_calls:
                if calls >= config.MAX_TOOL_CALLS_PER_ROUND:
                    messages.append(ToolMessage("Tool call budget used up.", tool_call_id=tc["id"]))
                    continue
                calls += 1
                res = run({"where": plan["where"], "max_days_old": plan["max_days_old"],
                           **tc["args"], "country": plan["country_code"]})
                messages.append(ToolMessage(json.dumps({
                    "total_matches": res["count"], "returned": len(res["jobs"]), "error": res.get("error"),
                    "relevant_unique_so_far": len(relevant_now()), "target": plan["target_postings"]}),
                    tool_call_id=tc["id"]))
    except llm.LLMError as e:
        warnings.append(f"Tool-calling model failed, ran the plan's searches directly: {e}"[:200])
    if calls == 0:  # model made no calls or failed: run the plan deterministically
        for title in plan["title_variants"]:
            run({"what": title, "where": plan["where"], "country": plan["country_code"],
                 "max_days_old": plan["max_days_old"], "page": 1})


    extra = 0
    while len(relevant_now()) < plan["target_postings"] and extra < config.MAX_EXTRA_PAGES:
        more = [(k, v) for k, v in pages.items() if v["full"] and v["page"] * config.RESULTS_PER_PAGE < v["total"]]
        if not more:
            break
        (what, where, days), v = more[0]
        run({"what": what, "where": where, "country": plan["country_code"], "max_days_old": days,
             "page": v["page"] + 1})
        extra += 1

    all_postings, _ = analysis.dedupe(state.get("all_postings", []) + new_jobs)
    relevant = [j for j in all_postings if analysis.is_relevant(j, plan["relevance_keywords"])]
    relevant = relevant[: config.MAX_POSTINGS]
    rounds = state.get("fetch_round", 0) + 1
    notes = [f"Round {rounds}: kept {len(relevant)} of {len(all_postings)} unique postings whose titles match "
             f"{plan['relevance_keywords']}; the rest were off-target titles."]
    if len(relevant) < config.MIN_POSTINGS and state.get("retries", 0) >= config.MAX_RETRIES:
        warnings.append(f"Only {len(relevant)} relevant postings after {rounds} fetch rounds; "
                        "the brief is based on this thin sample.")
    return {"all_postings": all_postings, "postings": relevant, "fetch_round": rounds,
            "raw_fetched": state.get("raw_fetched", 0) + len(new_jobs), "queries": queries,
            "assumptions": notes, "warnings": list(dict.fromkeys(warnings))}


def _describe_query(args: dict, res: dict) -> str:
    return (f"what='{args.get('what')}' where='{args.get('where', '')}' country={args.get('country')} "
            f"days={args.get('max_days_old', 30)} page={args.get('page', 1)} -> {len(res['jobs'])} returned"
            + (f" (error: {res['error']})" if res.get("error") else ""))


def route_after_fetch(state: ScoutState):
    """Enough postings? If not, broaden (max twice). Otherwise fan out analysis batches."""
    postings = state.get("postings", [])
    if len(postings) < config.MIN_POSTINGS and state.get("retries", 0) < config.MAX_RETRIES:
        return "broaden"
    if not postings:
        return "aggregate"
    size = config.BATCH_SIZE
    return [Send("analyse_batch", {"batch": postings[i:i + size], "batch_no": i // size})
            for i in range(0, len(postings), size)]


def broaden(state: ScoutState) -> dict:
    """Widen the search. Retry 1: add broader titles and a 90-day window. Retry 2: whole country."""
    plan = dict(state["plan"])
    retry = state.get("retries", 0) + 1
    if retry == 1:
        plan["title_variants"] = list(dict.fromkeys(plan["title_variants"] + plan.get("broader_titles", [])))[:6]
        plan["max_days_old"] = max(plan["max_days_old"], 90)
        extra = [w for t in plan.get("broader_titles", []) for w in re.findall(r"[a-z]+", t.lower()) if len(w) > 3]
        note = "added broader titles and widened the date range to 90 days"
    else:
        old = plan["where"]
        plan["where"] = ""
        extra = []
        note = f"dropped the location filter ('{old}') to search the whole country"
    plan["relevance_keywords"] = list(dict.fromkeys(plan["relevance_keywords"] + extra))
    return {"plan": plan, "retries": retry,
            "assumptions": [f"Broadening #{retry}: only {len(state.get('postings', []))} relevant postings, so I {note}."]}


def analyse_batch(payload: dict) -> dict:
    """Extract skills for one batch of postings. Runs in parallel, one call per batch."""
    batch = payload["batch"]
    text = "\n\n".join(f"[{j['id']}] {j['title']} @ {j['company']}\n{j['description']}" for j in batch)
    try:
        out = llm.call_structured(BatchSkills, prompts.SKILLS, text)
        ids = {j["id"] for j in batch}
        per = {p.id: p.skills for p in out.postings if p.id in ids}  # ignore invented ids
        return {"batch_skills": [per]}
    except llm.LLMError as e:
        per = {j["id"]: _keyword_skills(j) for j in batch}
        return {"batch_skills": [per],
                "warnings": [f"Skills model failed on batch {payload['batch_no'] + 1}; used keyword matching instead."]}


def _keyword_skills(job: dict) -> list[str]:
    text = f" {analysis._norm(job['title'] + ' ' + job['description'])} "
    return sorted({canon for alias, canon in analysis.SKILL_ALIASES.items()
                   if len(alias) > 2 and f" {analysis._norm(alias)} " in text})


def aggregate(state: ScoutState) -> dict:
    postings = state.get("postings", [])
    per_posting: dict[str, list[str]] = {}
    for b in state.get("batch_skills", []):
        per_posting.update(b)
    demand = analysis.demand_stats(postings)
    comp = analysis.compensation_stats(postings, state["local_currency"], state["target_currency"])
    skills = analysis.skill_stats(per_posting, len(postings))
    notes = []
    if comp.get("converted_from"):
        notes.append(f"Salaries converted from {comp['converted_from']} to {comp['currency']} "
                     "with approximate static exchange rates.")
    if comp["periods_detected"].get("hourly") or comp["periods_detected"].get("monthly"):
        pd = comp["periods_detected"]
        notes.append(f"Salaries were stated in mixed periods ({pd.get('annual', 0)} annual, {pd.get('monthly', 0)} "
                     f"monthly, {pd.get('hourly', 0)} hourly); monthly figures were x12 and hourly x2080 to annualise.")
    if comp["postings_with_estimated_pay_excluded"]:
        notes.append(f"{comp['postings_with_estimated_pay_excluded']} postings had Adzuna-estimated salaries; "
                     "these were not counted as disclosed pay.")
    return {"market_data": {"demand": demand, "compensation": comp, "skills": skills,
                            "outlook_signals": analysis.outlook_signals(demand, comp)},
            "assumptions": notes}



def write_brief(state: ScoutState, *, store: BaseStore) -> dict:
    p, md = state["parsed"], state["market_data"]
    n = md["demand"]["relevant_postings"]
    comp = md["compensation"]
    warnings = []
    context = {"role": p.get("role"), "location": p.get("location") or "whole country",
               "seniority": p.get("seniority"), "work_mode": p.get("work_mode"),
               "market_data": md, "fetch_warnings": state.get("warnings", [])}
    try:
        draft = llm.call_structured(BriefDraft, prompts.BRIEF, json.dumps(context, indent=1))
    except llm.LLMError as e:
        draft = _fallback_draft(p, md)
        warnings.append(f"Brief model failed; wrote a template brief from the computed data: {e}"[:200])

    insights = []
    for ins in draft.insights:
        ev = max(0, min(ins.evidence_postings, n))
        conf, why = analysis.confidence_for(ev)
        insights.append(Insight(finding=ins.finding, evidence_postings=ev, confidence=conf, confidence_reason=why))
    top = [s["skill"] for s in md["skills"]["top_skills"]]
    lead = list(dict.fromkeys(analysis.canonical_skill(s) for s in draft.lead_skills))
    lead = [s for s in lead if s in top] or top[:5]  # only skills that actually appear in postings
    if comp.get("median") and comp["postings_with_pay"] >= 3:
        band = SalaryBand(low=comp["p25"], high=comp["p75"], currency=comp["currency"],
                          basis=f"middle 50% of {comp['postings_with_pay']} postings that disclose pay")
    else:
        band = SalaryBand(currency=comp["currency"],
                          basis=f"not enough disclosed salaries ({comp['postings_with_pay']}) to recommend a band")

    run_notes = RunNotes(
        questions_and_answers=[QA(**x) for x in state.get("qa", [])],
        postings_fetched=state.get("raw_fetched", 0), postings_analysed=n,
        fetch_rounds=state.get("fetch_round", 0), search_queries=state.get("queries", []),
        assumptions=list(dict.fromkeys(state.get("assumptions", []))),
        warnings=list(dict.fromkeys(state.get("warnings", []) + warnings)))
    brief = MarketBrief(
        role=p.get("role") or state["request"], location=p.get("location") or "(whole country)",
        generated_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        summary=draft.summary, insights=insights,
        recommendations=Recommendations(job_title=draft.recommended_title, salary_band=band, lead_skills=lead),
        hiring_outlook=draft.outlook, market_data=md, run_notes=run_notes)

    if store is not None and p.get("currency"):
        store.put(PREFS_NS, state.get("user_id", "default"), {"currency": p["currency"].upper()})
    data = brief.model_dump()
    return {"brief": data, "brief_markdown": render_markdown(data)}


def _fallback_draft(p: dict, md: dict) -> BriefDraft:
    d, c, s = md["demand"], md["compensation"], md["skills"]["top_skills"]
    n = d["relevant_postings"]
    pay = (f"Median disclosed pay is {c['median']:,} {c['currency']} a year." if c.get("median")
           else "Too few postings disclose pay to estimate a range.")
    insights = [
        Insight(finding=f"{n} relevant postings found; {d['posted_last_7_days']} posted in the last 7 days.", evidence_postings=n),
        Insight(finding=f"{c['share_disclosing_pay']:.0%} of postings disclose pay. {pay}", evidence_postings=c["postings_with_pay"]),
        Insight(finding="Most requested skills: " + ", ".join(x["skill"] for x in s[:5]) if s else "No skills could be extracted.",
                evidence_postings=s[0]["postings"] if s else 0),
    ]
    rating = "Hard to fill" if n < config.MIN_POSTINGS else "Competitive"
    return BriefDraft(summary=f"Template brief for {p.get('role')} in {p.get('location') or 'the whole country'}: "
                              f"{n} relevant postings analysed. {pay}",
                      insights=insights, recommended_title=p.get("role") or "",
                      lead_skills=[x["skill"] for x in s[:5]] or ["n/a"],
                      outlook=HiringOutlook(rating=rating, reason="Set by a simple rule because the model was unavailable."))
