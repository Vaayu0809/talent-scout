
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field


class ParsedRequest(BaseModel):
    role: Optional[str] = Field(None, description="Specific job title, e.g. 'Software Engineer'. Null if unknown.")
    location: Optional[str] = Field(None, description="City or region as the user means it, e.g. 'Austin'.")
    country_code: Optional[str] = Field(None, description="Two-letter Adzuna country code (in, us, gb, ...).")
    seniority: Optional[str] = Field(None, description="junior / mid / senior / lead, if stated")
    work_mode: Optional[Literal["remote", "hybrid", "onsite"]] = None
    currency: Optional[str] = Field(None, description="ISO currency the user wants, only if they asked")
    is_clear: bool = Field(..., description="True only if role and location are specific enough to search")
    ambiguities: list[str] = Field(default_factory=list, description="What is unclear, one line each")
    questions: list[str] = Field(default_factory=list, max_length=3,
                                 description="1-3 short targeted questions, only if not clear")

class SearchPlan(BaseModel):
    title_variants: list[str] = Field(..., min_length=1, max_length=4,
                                      description="Search phrases for the same role, most specific first")
    broader_titles: list[str] = Field(default_factory=list, max_length=3,
                                      description="Wider titles to try if too few postings are found")
    where: str = Field(..., description="Location string for Adzuna; empty means whole country")
    country_code: str
    max_days_old: int = 30
    target_postings: int = 60
    relevance_keywords: list[str] = Field(..., min_length=1,
                                          description="Lower-case words; a posting title must contain one to count as relevant")


class PostingSkills(BaseModel):
    id: str
    skills: list[str] = Field(default_factory=list,
                              description="Canonical skill names, e.g. 'PostgreSQL' not 'Postgres'")


class BatchSkills(BaseModel):
    postings: list[PostingSkills]


Confidence = Literal["High", "Medium", "Low"]
Outlook = Literal["Favourable", "Competitive", "Hard to fill"]


class Insight(BaseModel):
    finding: str
    evidence_postings: int = Field(..., description="Number of postings this finding rests on")
    confidence: Confidence = "Low"
    confidence_reason: str = ""


class SalaryBand(BaseModel):
    low: Optional[float] = None
    high: Optional[float] = None
    currency: str
    period: Literal["annual"] = "annual"
    basis: str = ""


class Recommendations(BaseModel):
    job_title: str
    salary_band: SalaryBand
    lead_skills: list[str] = Field(..., max_length=8)


class HiringOutlook(BaseModel):
    rating: Outlook
    reason: str


class QA(BaseModel):
    question: str
    answer: str


class RunNotes(BaseModel):
    questions_and_answers: list[QA] = Field(default_factory=list)
    postings_fetched: int = 0
    postings_analysed: int = 0
    fetch_rounds: int = 0
    search_queries: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class BriefDraft(BaseModel):

    summary: str = Field(..., description="2-3 sentences")
    insights: list[Insight] = Field(..., min_length=3, max_length=8)
    recommended_title: str
    lead_skills: list[str] = Field(..., min_length=1, max_length=8)
    outlook: HiringOutlook


class MarketBrief(BaseModel):
    role: str
    location: str
    generated_at: str
    summary: str
    insights: list[Insight]
    recommendations: Recommendations
    hiring_outlook: HiringOutlook
    market_data: dict
    run_notes: RunNotes
