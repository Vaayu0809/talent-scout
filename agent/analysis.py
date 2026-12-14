
from __future__ import annotations

import re
import statistics
from collections import Counter
from datetime import datetime, timezone

from . import config

def _norm(s: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def dedupe(jobs: list[dict]) -> tuple[list[dict], int]:

    seen_ids, seen_keys, out = set(), set(), []
    for j in jobs:
        key = (_norm(j.get("title")), _norm(j.get("company")), _norm(j.get("location")))
        if j.get("id") in seen_ids or key in seen_keys:
            continue
        seen_ids.add(j.get("id"))
        seen_keys.add(key)
        out.append(j)
    return out, len(jobs) - len(out)


def is_relevant(job: dict, keywords: list[str]) -> bool:

    words = set(_norm(job.get("title")).split())
    for k in keywords:
        parts = [w for w in _norm(k).split() if w]
        if parts and all(any(t == w or t.startswith(w) for t in words) for w in parts):
            return True
    return False


def _fx(amount: float, src: str, dst: str) -> float:
    if src == dst:
        return amount
    return amount * config.FX_TO_USD[src] / config.FX_TO_USD[dst]


def annual_salary(job: dict, currency: str) -> tuple[float | None, str | None]:

    if job.get("salary_is_predicted"):
        return None, None
    lo, hi = job.get("salary_min"), job.get("salary_max")
    vals = [float(v) for v in (lo, hi) if isinstance(v, (int, float)) and v > 0]
    if not vals:
        return None, None
    mid = sum(vals) / len(vals)
    usd = _fx(mid, currency, "USD") if currency in config.FX_TO_USD else mid
    if usd < 150:
        return mid * 2080, "hourly"
    if usd < 1500:
        return mid * 12, "monthly"
    if usd > 1_000_000:
        return None, None
    return mid, "annual"


def percentile(values: list[float], p: float) -> float:
    s = sorted(values)
    k = (len(s) - 1) * p
    f, c = int(k), min(int(k) + 1, len(s) - 1)
    return s[f] + (s[c] - s[f]) * (k - f)


def compensation_stats(jobs: list[dict], local_currency: str, target_currency: str) -> dict:
    values, periods, predicted = [], Counter(), 0
    for j in jobs:
        if j.get("salary_is_predicted"):
            predicted += 1
        v, period = annual_salary(j, local_currency)
        if v is not None:
            values.append(_fx(v, local_currency, target_currency))
            periods[period] += 1
    n = len(jobs)
    out = {
        "currency": target_currency,
        "period": "annual",
        "postings_with_pay": len(values),
        "share_disclosing_pay": round(len(values) / n, 3) if n else 0.0,
        "postings_with_estimated_pay_excluded": predicted,
        "periods_detected": dict(periods),
        "converted_from": local_currency if local_currency != target_currency else None,
    }
    if values:
        out.update({
            "median": round(statistics.median(values)),
            "p25": round(percentile(values, 0.25)),
            "p75": round(percentile(values, 0.75)),
            "min": round(min(values)),
            "max": round(max(values)),
        })
    return out


# ---------------------------------------------------------------- demand

def _age_days(created: str | None, now: datetime) -> float | None:
    if not created:
        return None
    try:
        dt = datetime.fromisoformat(created.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return max((now - dt).total_seconds() / 86400, 0)
    except ValueError:
        return None


def demand_stats(jobs: list[dict], now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    ages = [a for a in (_age_days(j.get("created"), now) for j in jobs) if a is not None]
    employers = Counter(j.get("company") or "Unknown" for j in jobs)
    employers.pop("Unknown", None)
    locations = Counter(j.get("location") or "" for j in jobs)
    locations.pop("", None)
    n = len(jobs)
    return {
        "relevant_postings": n,
        "posted_last_7_days": sum(a <= 7 for a in ages),
        "posted_last_30_days": sum(a <= 30 for a in ages),
        "median_age_days": round(statistics.median(ages), 1) if ages else None,
        "distinct_employers": len(employers),
        "top_employers": [{"name": k, "postings": v} for k, v in employers.most_common(5)],
        "top_locations": [{"name": k, "postings": v} for k, v in locations.most_common(5)],
        "top_employer_share": round(employers.most_common(1)[0][1] / n, 3) if employers and n else 0.0,
    }


# ---------------------------------------------------------------- skills

SKILL_ALIASES = {
    "postgres": "PostgreSQL", "postgresql": "PostgreSQL", "psql": "PostgreSQL",
    "js": "JavaScript", "javascript": "JavaScript", "ts": "TypeScript", "typescript": "TypeScript",
    "node": "Node.js", "nodejs": "Node.js", "node js": "Node.js",
    "react": "React", "reactjs": "React", "react js": "React",
    "powerbi": "Power BI", "power bi": "Power BI", "ms power bi": "Power BI",
    "excel": "Excel", "ms excel": "Excel", "microsoft excel": "Excel", "advanced excel": "Excel",
    "python": "Python", "python3": "Python", "sql": "SQL", "mysql": "MySQL",
    "ms sql": "SQL Server", "mssql": "SQL Server", "sql server": "SQL Server",
    "aws": "AWS", "amazon web services": "AWS", "gcp": "Google Cloud", "google cloud platform": "Google Cloud",
    "azure": "Azure", "microsoft azure": "Azure", "k8s": "Kubernetes", "kubernetes": "Kubernetes",
    "ml": "Machine Learning", "machine learning": "Machine Learning",
    "ai": "AI", "artificial intelligence": "AI", "nlp": "NLP",
    "data analysis": "Data Analysis", "data analytics": "Data Analysis", "analytics": "Data Analysis",
    "statistics": "Statistics", "statistical analysis": "Statistics",
    "data visualisation": "Data Visualization", "data visualization": "Data Visualization",
    "etl": "ETL", "a/b testing": "A/B Testing", "ab testing": "A/B Testing",
    "autocad": "AutoCAD", "auto cad": "AutoCAD", "tableau": "Tableau",
    "golang": "Go", "go": "Go", "c sharp": "C#", "c#": "C#", "dotnet": ".NET", ".net": ".NET",
    "ci cd": "CI/CD", "ci/cd": "CI/CD", "rest api": "REST APIs", "rest apis": "REST APIs",
}


def canonical_skill(name: str) -> str:
    key = re.sub(r"\s+", " ", name.strip().lower().replace("-", " ").replace("_", " "))
    key = key.rstrip(".") if key not in (".net",) else key
    return SKILL_ALIASES.get(key) or SKILL_ALIASES.get(key.replace(" ", "")) or name.strip()


def skill_stats(per_posting: dict[str, list[str]], total: int, top: int = 15) -> dict:
    """per_posting maps posting id -> skills. Each skill counts once per posting."""
    counts = Counter()
    for skills in per_posting.values():
        counts.update({canonical_skill(s) for s in skills if s and s.strip()})
    return {
        "postings_with_skills": sum(1 for s in per_posting.values() if s),
        "top_skills": [{"skill": k, "postings": v, "share": round(v / total, 3) if total else 0}
                       for k, v in counts.most_common(top)],
    }



def confidence_for(n: int) -> tuple[str, str]:
    if n >= config.HIGH_CONFIDENCE_MIN:
        return "High", f"based on {n} postings (>= {config.HIGH_CONFIDENCE_MIN})"
    if n >= config.MEDIUM_CONFIDENCE_MIN:
        return "Medium", f"based on {n} postings ({config.MEDIUM_CONFIDENCE_MIN}-{config.HIGH_CONFIDENCE_MIN - 1})"
    return "Low", f"based on only {n} postings (< {config.MEDIUM_CONFIDENCE_MIN}); directional"


def outlook_signals(demand: dict, comp: dict) -> dict:

    n = demand["relevant_postings"]
    spread = None
    if comp.get("median"):
        spread = round((comp["p75"] - comp["p25"]) / comp["median"], 2)
    return {
        "relevant_postings": n,
        "fresh_share_7d": round(demand["posted_last_7_days"] / n, 2) if n else 0,
        "distinct_employers": demand["distinct_employers"],
        "pay_spread_iqr_over_median": spread,
        "share_disclosing_pay": comp.get("share_disclosing_pay"),
    }
