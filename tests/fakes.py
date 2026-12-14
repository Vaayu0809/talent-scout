"""Offline fakes for Gemini and Adzuna so the graph can be tested without keys."""
from __future__ import annotations

import json
import random
import re
from datetime import datetime, timedelta, timezone

from langchain_core.messages import AIMessage

from agent import llm, schemas, tools

SKILL_POOL = ["SQL", "Python", "Excel", "Power BI", "Tableau", "Postgres", "Communication", "Statistics"]


class FakeAdzuna:
    """Returns `per_query` synthetic postings per call. Can simulate errors."""

    def __init__(self, per_query=40, fail_with=None, seed=1):
        self.per_query, self.fail_with, self.calls = per_query, fail_with, []
        self.rng = random.Random(seed)

    def __call__(self, country, page, params):
        self.calls.append((country, page, dict(params)))
        if self.fail_with:
            raise self.fail_with
        n = self.per_query(params) if callable(self.per_query) else self.per_query
        now = datetime.now(timezone.utc)
        out = []
        for i in range(n):
            pay = self.rng.choice([None, None, 600000, 900000, 1200000, 45000, 30])  # annual/monthly/hourly
            out.append({
                "id": f"{params['what']}-{params.get('where', '')}-{page}-{i}",
                "title": f"{params['what'].title()} {i}",
                "company": {"display_name": f"Company {i % 7}"},
                "location": {"display_name": params.get("where") or "Country"},
                "created": (now - timedelta(days=i % 40)).isoformat().replace("+00:00", "Z"),
                "description": "We need " + ", ".join(self.rng.sample(SKILL_POOL, 3)),
                "salary_min": pay, "salary_max": pay * 1.2 if pay else None,
                "salary_is_predicted": "1" if i % 9 == 0 else "0",
            })
        return {"count": n * 5, "results": out}


class FakeLLM:
    def __init__(self, fail=False):
        self.fail = fail
        self.calls = []

    def structured(self, schema, system, user, attempts=2):
        self.calls.append(schema.__name__)
        if self.fail:
            raise llm.LLMError("fake outage")
        if schema is schemas.ParsedRequest:
            return self._parse(user)
        if schema is schemas.SearchPlan:
            p = json.loads(user)
            role = p["role"].lower()
            return schemas.SearchPlan(title_variants=[role, f"junior {role}"], broader_titles=[f"{role.split()[-1]}"],
                                      where=p["location"] or "", country_code=p["country_code"],
                                      relevance_keywords=[role])
        if schema is schemas.BatchSkills:
            ids = re.findall(r"^\[(.+?)\]", user, flags=re.M)
            descs = re.findall(r"We need (.+)", user)
            return schemas.BatchSkills(postings=[schemas.PostingSkills(id=i, skills=d.split(", "))
                                                 for i, d in zip(ids, descs)])
        if schema is schemas.BriefDraft:
            data = json.loads(user)["market_data"]
            n = data["demand"]["relevant_postings"]
            return schemas.BriefDraft(
                summary=f"{n} postings.", recommended_title="Data Analyst",
                lead_skills=["SQL", "Postgres", "Made Up Skill"],
                insights=[schemas.Insight(finding="a", evidence_postings=n),
                          schemas.Insight(finding="b", evidence_postings=12),
                          schemas.Insight(finding="c", evidence_postings=5000)],
                outlook=schemas.HiringOutlook(rating="Competitive", reason="many employers"))
        raise AssertionError(schema)

    def _parse(self, user):
        if "Engineer, Texas" in user and "Clarifications" not in user:
            return schemas.ParsedRequest(role=None, location="Texas", country_code="us", is_clear=False,
                                         ambiguities=["engineer type", "city"],
                                         questions=["Which kind of engineer?", "Which city in Texas?"])
        if "Engineer, Texas" in user:
            return schemas.ParsedRequest(role="Software Engineer", location="Austin", country_code="us", is_clear=True)
        if "Vague" in user:
            return schemas.ParsedRequest(role=None, location=None, is_clear=False, questions=["What role?"])
        if "Niche" in user:
            return schemas.ParsedRequest(role="Underwater Welder", location="Shimla", country_code="in", is_clear=True)
        cur = "USD" if "in USD" in user else None
        return schemas.ParsedRequest(role="Data Analyst", location="Bangalore", country_code="in",
                                     currency=cur, is_clear=True)

    def with_tools(self, tools_, messages):
        self.calls.append("tools")
        if self.fail:
            raise llm.LLMError("fake outage")
        if any(isinstance(m, AIMessage) for m in messages):
            return AIMessage(content="done")
        plan = json.loads(messages[1].content.split("Search plan:\n", 1)[1].split("\nThis is fetch round")[0])
        return AIMessage(content="", tool_calls=[
            {"name": "search_jobs", "id": f"c{i}", "args": {"what": t, "where": plan["where"],
                                                            "max_days_old": plan["max_days_old"]}}
            for i, t in enumerate(plan["title_variants"])])


def install(monkeypatch, adzuna=None, fake_llm=None):
    adzuna = adzuna or FakeAdzuna()
    fake_llm = fake_llm or FakeLLM()
    monkeypatch.setattr(tools, "_adzuna_get", adzuna)
    monkeypatch.setattr(llm, "call_structured", fake_llm.structured)
    monkeypatch.setattr(llm, "call_with_tools", fake_llm.with_tools)
    monkeypatch.setattr("time.sleep", lambda *_: None)
    return adzuna, fake_llm
