


def _money(v, cur):
    return f"{v:,.0f} {cur}" if isinstance(v, (int, float)) else "n/a"


def render_markdown(b: dict) -> str:
    r, o, n = b["recommendations"], b["hiring_outlook"], b["run_notes"]
    md = b["market_data"]
    d, c, s = md["demand"], md["compensation"], md["skills"]
    band = r["salary_band"]
    lines = [
        f"# Talent Market Brief: {b['role']}, {b['location']}",
        f"_Generated {b['generated_at']} from {n['postings_analysed']} relevant postings (Adzuna)._",
        "",
        "## Summary", b["summary"], "",
        f"## Hiring outlook: **{o['rating']}**", o["reason"], "",
        "## Insights",
        "| Finding | Confidence | Postings |", "|---|---|---|",
        *[f"| {i['finding']} | {i['confidence']} | {i['evidence_postings']} |" for i in b["insights"]],
        "",
        "## Recommendations",
        f"- **Job title:** {r['job_title']}",
        f"- **Salary band:** {_money(band['low'], band['currency'])} to {_money(band['high'], band['currency'])} "
        f"per year ({band['basis']})" if band.get("low") else f"- **Salary band:** {band['basis']}",
        f"- **Lead skills:** {', '.join(r['lead_skills'])}",
        "",
        "## Market data",
        f"- Relevant postings: {d['relevant_postings']} ({d['posted_last_7_days']} in the last 7 days, "
        f"median age {d['median_age_days']} days), {d['distinct_employers']} distinct employers",
        "- Top employers: " + (", ".join(f"{e['name']} ({e['postings']})" for e in d["top_employers"]) or "n/a"),
        f"- Pay disclosed by {c['postings_with_pay']} postings ({c['share_disclosing_pay']:.0%})"
        + (f": median {_money(c['median'], c['currency'])}, middle 50% {_money(c['p25'], c['currency'])} to "
           f"{_money(c['p75'], c['currency'])} per year" if c.get("median") else ""),
        "- Top skills: " + (", ".join(f"{x['skill']} ({x['postings']})" for x in s["top_skills"][:10]) or "n/a"),
        "",
        "## Run notes",
        f"- Postings fetched: {n['postings_fetched']} raw, {n['postings_analysed']} relevant after dedupe and title filter, "
        f"{n['fetch_rounds']} fetch round(s)",
    ]
    if n["questions_and_answers"]:
        lines.append("- Questions asked:")
        lines += [f"  - **Q:** {x['question']}  **A:** {x['answer']}" for x in n["questions_and_answers"]]
    else:
        lines.append("- Questions asked: none (request was clear)")
    lines.append("- Searches: ")
    lines += [f"  - `{q}`" for q in n["search_queries"]]
    if n["assumptions"]:
        lines.append("- Assumptions:")
        lines += [f"  - {a}" for a in n["assumptions"]]
    if n["warnings"]:
        lines.append("- Warnings:")
        lines += [f"  - {w}" for w in n["warnings"]]
    return "\n".join(lines) + "\n"
