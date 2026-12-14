import uuid

import pytest
import requests
from langgraph.store.memory import InMemoryStore
from langgraph.types import Command

from agent import analysis, config
from agent.graph import build_graph
from agent.schemas import MarketBrief
from tests.fakes import FakeAdzuna, FakeLLM, install


def run(graph, request, answers=None, **extra):
    cfg = {"configurable": {"thread_id": str(uuid.uuid4())}}
    out = graph.invoke({"request": request, "user_id": "u1", **extra}, cfg)
    pauses = []
    while "__interrupt__" in out:
        payload = out["__interrupt__"][0].value
        pauses.append(payload)
        reply = answers(payload) if answers else ["anything"]
        out = graph.invoke(Command(resume=reply), cfg)
    return out, pauses


def test_clear_request_goes_straight_through(monkeypatch):
    install(monkeypatch)
    out, pauses = run(build_graph(), "Data Analyst, Bangalore")
    assert pauses == []
    brief = MarketBrief.model_validate(out["brief"])
    assert brief.run_notes.questions_and_answers == []
    assert brief.market_data["demand"]["relevant_postings"] >= config.MIN_POSTINGS
    assert brief.recommendations.salary_band.low is not None
    assert "Made Up Skill" not in brief.recommendations.lead_skills      # only skills seen in data
    assert "PostgreSQL" in brief.recommendations.lead_skills             # Postgres merged
    assert brief.insights[2].evidence_postings == brief.run_notes.postings_analysed  # clipped to n
    assert {i.confidence for i in brief.insights} <= {"High", "Medium", "Low"}
    assert "# Talent Market Brief" in out["brief_markdown"]


def test_ambiguous_request_pauses_and_resumes(monkeypatch):
    install(monkeypatch)
    out, pauses = run(build_graph(), "Engineer, Texas",
                      answers=lambda p: ["Software engineer", "Austin"])
    assert len(pauses) == 1 and pauses[0]["type"] == "clarify"
    assert len(pauses[0]["questions"]) == 2
    qa = out["brief"]["run_notes"]["questions_and_answers"]
    assert qa[0]["answer"] == "Software engineer"
    assert out["brief"]["location"] == "Austin"


def test_vague_answers_stop_after_max_rounds(monkeypatch):
    install(monkeypatch)
    out, pauses = run(build_graph(), "Vague thing")
    assert len(pauses) == config.MAX_CLARIFY_ROUNDS
    assert any("ambiguous" in a for a in out["brief"]["run_notes"]["assumptions"])


def test_few_postings_broadens_twice_then_continues(monkeypatch):
    adz, _ = install(monkeypatch, adzuna=FakeAdzuna(per_query=2))
    out, _ = run(build_graph(), "Niche role")
    notes = out["brief"]["run_notes"]
    assert notes["fetch_rounds"] == 3
    assert sum("Broadening" in a for a in notes["assumptions"]) == 2
    assert any("thin sample" in w for w in notes["warnings"])
    assert adz.calls[-1][2].get("where") is None  # last round searched the whole country


def test_large_result_set_is_batched(monkeypatch):
    _, fake = install(monkeypatch, adzuna=FakeAdzuna(per_query=50))
    monkeypatch.setattr(config, "BATCH_SIZE", 30)
    out, _ = run(build_graph(), "Data Analyst, Bangalore")
    n = out["brief"]["run_notes"]["postings_analysed"]
    assert fake.calls.count("BatchSkills") == -(-n // 30) > 1


def test_api_errors_do_not_crash(monkeypatch):
    install(monkeypatch, adzuna=FakeAdzuna(fail_with=requests.Timeout()))
    out, _ = run(build_graph(), "Data Analyst, Bangalore")
    notes = out["brief"]["run_notes"]
    assert notes["postings_analysed"] == 0
    assert any("timeout" in w.lower() for w in notes["warnings"])
    assert out["brief"]["recommendations"]["salary_band"]["low"] is None


def test_llm_outage_falls_back(monkeypatch):
    install(monkeypatch, fake_llm=FakeLLM(fail=True))
    out, _ = run(build_graph(), "Data Analyst, Bangalore", answers=lambda p: ["India"])
    assert out["brief"]["hiring_outlook"]["rating"] in ("Favourable", "Competitive", "Hard to fill")
    assert any("model failed" in w for w in out["brief"]["run_notes"]["warnings"])


def test_plan_review_pause_applies_edits(monkeypatch):
    adz, _ = install(monkeypatch)
    out, pauses = run(build_graph(), "Data Analyst, Bangalore", review_plan=True,
                      answers=lambda p: {"plan": {"title_variants": ["bi analyst"],
                                                  "relevance_keywords": ["analyst"]}})
    assert pauses[0]["type"] == "review_plan"
    assert {c[2]["what"] for c in adz.calls} == {"bi analyst"}


def test_currency_preference_remembered(monkeypatch):
    install(monkeypatch)
    g = build_graph(store=InMemoryStore())
    first, _ = run(g, "Data Analyst, Bangalore in USD")
    second, _ = run(g, "Data Analyst, Bangalore")
    assert first["brief"]["market_data"]["compensation"]["currency"] == "USD"
    assert second["brief"]["market_data"]["compensation"]["currency"] == "USD"
    assert any("saved currency" in a for a in second["brief"]["run_notes"]["assumptions"])


# ---------------- pure analysis

def test_salary_period_detection():
    assert analysis.annual_salary({"salary_min": 25, "salary_max": 35}, "USD") == (30 * 2080, "hourly")
    assert analysis.annual_salary({"salary_min": 40000, "salary_max": 40000}, "INR") == (480000, "monthly")
    assert analysis.annual_salary({"salary_min": 900000}, "INR") == (900000, "annual")
    assert analysis.annual_salary({"salary_min": 900000, "salary_is_predicted": True}, "INR") == (None, None)
    assert analysis.annual_salary({}, "INR") == (None, None)


def test_skills_counted_once_and_merged():
    s = analysis.skill_stats({"a": ["Postgres", "PostgreSQL", "sql"], "b": ["postgresql"]}, 2)
    top = {x["skill"]: x["postings"] for x in s["top_skills"]}
    assert top == {"PostgreSQL": 2, "SQL": 1}


def test_dedupe():
    jobs = [{"id": "1", "title": "A", "company": "X", "location": "L"},
            {"id": "1", "title": "A", "company": "X", "location": "L"},
            {"id": "2", "title": "a", "company": "x", "location": "l"}]
    assert analysis.dedupe(jobs)[1] == 2


def test_pages_through_when_short_of_target(monkeypatch):
    adz, _ = install(monkeypatch, adzuna=FakeAdzuna(per_query=50))
    from agent import nodes
    monkeypatch.setattr(nodes.analysis, "is_relevant", lambda j, k: j["title"].endswith(("1", "2", "3")))
    run(build_graph(), "Data Analyst, Bangalore")
    assert any(c[1] > 1 for c in adz.calls)  # fetched page 2+


def test_relevance_matches_words_in_any_order():
    kw = ["data analyst"]
    assert analysis.is_relevant({"title": "Senior Analyst, Data Science"}, kw)
    assert analysis.is_relevant({"title": "Data Analytics Analyst"}, kw)
    assert not analysis.is_relevant({"title": "Business Analyst"}, kw)
    assert not analysis.is_relevant({"title": "Data Engineer"}, kw)
