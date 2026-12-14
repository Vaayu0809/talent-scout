
from __future__ import annotations

import operator
from typing import Annotated, Optional, TypedDict


class ScoutState(TypedDict, total=False):

    request: str
    user_id: str
    review_plan: bool


    parsed: dict
    clarify_rounds: int
    qa: Annotated[list[dict], operator.add]
    target_currency: str
    local_currency: str


    plan: dict
    fetch_round: int
    retries: int
    queries: Annotated[list[str], operator.add]
    raw_fetched: int
    all_postings: list[dict]
    postings: list[dict]

    batch_skills: Annotated[list[dict], operator.add]
    market_data: dict


    brief: dict 
    brief_markdown: str


    assumptions: Annotated[list[str], operator.add]
    warnings: Annotated[list[str], operator.add]
