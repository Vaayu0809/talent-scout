from __future__ import annotations

import os
import time

import requests
from langchain_core.tools import tool

from . import config

ADZUNA_URL = "https://api.adzuna.com/v1/api/jobs/{country}/search/{page}"


def _adzuna_get(country: str, page: int, params: dict) -> dict:
    """One HTTP call. Split out so tests can replace it."""
    r = requests.get(ADZUNA_URL.format(country=country, page=page), params=params, timeout=15)
    if r.status_code == 429:
        raise RateLimited("Adzuna rate limit (429)")
    r.raise_for_status()
    return r.json()


class RateLimited(Exception):
    pass


def _slim(job: dict) -> dict:
    return {
        "id": str(job.get("id")),
        "title": job.get("title") or "",
        "company": (job.get("company") or {}).get("display_name") or "Unknown",
        "location": (job.get("location") or {}).get("display_name") or "",
        "created": job.get("created"),
        "description": (job.get("description") or "")[: config.DESCRIPTION_CHARS],
        "salary_min": job.get("salary_min"),
        "salary_max": job.get("salary_max"),
        # Adzuna estimates salary for some ads. We do not count those as disclosed pay.
        "salary_is_predicted": str(job.get("salary_is_predicted", "0")) == "1",
        "contract_time": job.get("contract_time"),
        "url": job.get("redirect_url"),
    }


def fetch_jobs(what: str, where: str = "", country: str = "in", max_days_old: int = 30,
               page: int = 1) -> dict:
    """Plain function behind the tool: retries with backoff, never raises."""
    country = (country or "in").lower()
    if country not in config.ADZUNA_COUNTRIES:
        return {"count": 0, "jobs": [], "error": f"country '{country}' not supported by Adzuna"}
    params = {
        "app_id": os.getenv("ADZUNA_APP_ID", ""),
        "app_key": os.getenv("ADZUNA_APP_KEY", ""),
        "what": what,
        "results_per_page": config.RESULTS_PER_PAGE,
        "max_days_old": max_days_old,
        "content-type": "application/json",
    }
    if where:
        params["where"] = where
    last_error = ""
    for attempt in range(3):
        try:
            data = _adzuna_get(country, page, params)
            return {"count": int(data.get("count", 0)),
                    "jobs": [_slim(j) for j in data.get("results", [])]}
        except RateLimited as e:
            last_error = str(e)
            time.sleep(2 ** attempt)
        except requests.Timeout:
            last_error = "Adzuna timeout"
            time.sleep(1)
        except requests.HTTPError as e:
            last_error = f"Adzuna HTTP error: {e}"
            if e.response is not None and e.response.status_code < 500:
                break  # bad key or bad query: retrying will not help
            time.sleep(1)
        except Exception as e:  # network down, bad JSON
            last_error = f"Adzuna error: {type(e).__name__}: {e}"
            time.sleep(1)
    return {"count": 0, "jobs": [], "error": last_error}


@tool
def search_jobs(what: str, where: str = "", country: str = "in", max_days_old: int = 30,
                page: int = 1) -> dict:
    """Search live job postings on Adzuna.

    Args:
        what: job title keywords, e.g. "data analyst".
        where: city or region, e.g. "Bangalore". Empty string searches the whole country.
        country: two-letter Adzuna country code, e.g. "in", "us", "gb".
        max_days_old: only postings newer than this many days.
        page: results page (50 per page). Ask for page 2+ only if page 1 was full.
    """
    return fetch_jobs(what, where, country, max_days_old, page)
