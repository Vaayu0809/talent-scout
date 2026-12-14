import json
import os
import uuid

import streamlit as st

try:
    for k, v in st.secrets.items():
        if isinstance(v, str):
            os.environ.setdefault(k, v)
except Exception:
    pass  # no secrets file locally; .env is used instead

import altair as alt  # noqa: E402
from langgraph.types import Command  # noqa: E402

from agent import analysis  # noqa: E402
from agent.graph import build_graph  # noqa: E402

st.set_page_config(page_title="Talent Market Scout", layout="wide")

SERIES = "#257de0"
TEXT_2 = "#666666"
OUTLOOK_STYLE = {
    "Favourable": ("✅", "#008a17", "#e8f5ea"),
    "Competitive": ("⚠️", "#b26b00", "#fdf3e1"),
    "Hard to fill": ("⛔", "#c0392b", "#fbeaea"),
}
CONF_STYLE = {"High": ("#008a17", "#e8f5ea"), "Medium": ("#b26b00", "#fdf3e1"), "Low": ("#666666", "#f0f0f0")}
EXAMPLES = ["Data Analyst, Bangalore", "Engineer, Texas", "Senior Backend Engineer, London", "Nurse, Sydney"]
LABELS = {"intake": "Understood the request", "clarify": "Got your answers",
          "plan_search": "Planned the search", "review_plan": "Plan approved",
          "fetch": "Fetched postings", "broaden": "Too few postings, widening the search",
          "analyse_batch": "Extracted skills from a batch of postings",
          "aggregate": "Computed pay, demand and skills", "write_brief": "Wrote the brief"}

st.markdown("""
<style>
  .block-container {padding-top: 2rem; max-width: 1200px;}
  .pill {display:inline-block; padding:2px 10px; border-radius:999px; font-size:0.8rem; font-weight:600;}
  .outlook {border-radius:12px; padding:14px 18px; margin:4px 0 12px 0;}
  .outlook h3 {margin:0 0 4px 0; font-size:1.15rem;}
  .outlook p {margin:0; color:#333;}
  .ins-box {border:1px solid #e6e6e6; border-radius:12px; padding:4px 20px;}
  .ins-row {display:flex; align-items:flex-start; gap:12px; padding:14px 0; border-bottom:1px solid #f0f0f0;}
  .ins-row:last-child {border-bottom:none;}
  .ins-dot {color:#257de0; font-size:0.55rem; line-height:1.5rem;}
  .ins-text {flex:1; line-height:1.5;}
  .ins-side {display:flex; flex-direction:column; align-items:flex-end; gap:2px; min-width:96px;}
  .ins-n {color:#666; font-size:0.78rem;}
  .muted {color:#666; font-size:0.9rem;}
</style>
""", unsafe_allow_html=True)


@st.cache_resource
def get_graph():
    return build_graph()


graph = get_graph()
ss = st.session_state
for key, default in (("thread_id", None), ("pending", None), ("result", None), ("request", "")):
    ss.setdefault(key, default)


def step(value):
    """Start or resume the graph, showing each step live, then record whether it paused or finished."""
    cfg = {"configurable": {"thread_id": ss.thread_id}}
    paused = None
    with st.status("Scouting the market...", expanded=True) as status:
        try:
            for update in graph.stream(value, cfg, stream_mode="updates"):
                for node, data in update.items():
                    if node == "__interrupt__":
                        paused = data[0].value
                        continue
                    extra = (f" ({len((data or {}).get('postings', []))} relevant so far)"
                             if node == "fetch" else "")
                    st.write(f"✓ {LABELS.get(node, node)}{extra}")
        except Exception as e:
            status.update(label="The run stopped", state="error")
            st.error(f"Something went wrong: {e}. Try again in a minute; if it keeps happening, "
                     "the Gemini or Adzuna quota may be used up.")
            return
        status.update(label="I need a bit more detail" if paused else "Brief ready",
                      state="complete", expanded=False)
    ss.pending = paused
    ss.result = None if paused else graph.get_state(cfg).values


def start(request: str, user_id: str, review: bool, currency: str):
    if currency != "Local currency":
        request = f"{request} (show pay in {currency})"
    ss.thread_id, ss.pending, ss.result = str(uuid.uuid4()), None, None
    step({"request": request, "user_id": user_id or "guest", "review_plan": review})


def bar_chart(rows: list[dict], label: str, value: str, value_title: str, fmt: str = "d"):
    if not rows:
        st.caption("No data.")
        return
    base = alt.Chart(alt.Data(values=rows)).encode(
        y=alt.Y(f"{label}:N", sort="-x", title=None, axis=alt.Axis(labelLimit=220, labelColor="#191919", labelOverlap=False, ticks=False)),
        x=alt.X(f"{value}:Q", title=value_title, axis=alt.Axis(grid=True, gridColor="#eeeeee", tickCount=5,
                                                              tickMinStep=1, labelColor=TEXT_2, titleColor=TEXT_2)),
        tooltip=[alt.Tooltip(f"{label}:N"), alt.Tooltip(f"{value}:Q", format=fmt, title=value_title)],
    )
    bars = base.mark_bar(color=SERIES, size=16, cornerRadiusEnd=4)
    text = base.mark_text(align="left", dx=4, color="#191919", fontSize=12).encode(
        text=alt.Text(f"{value}:Q", format=fmt))
    st.altair_chart((bars + text).properties(height=alt.Step(30)).configure_view(strokeWidth=0),
                    width="stretch")


def salaries(postings, local, target):
    out = []
    for j in postings:
        v, period = analysis.annual_salary(j, local)
        if v is not None:
            out.append({"salary": round(analysis._fx(v, local, target)), "title": j["title"],
                        "company": j["company"], "as_posted": period})
    return out


# ------------------------------------------------------------------ sidebar
with st.sidebar:
    st.subheader("Settings")
    user_id = st.text_input("Your name", value="guest", help="Used to remember your currency preference.")
    currency = st.selectbox("Show pay in", ["Local currency", "USD", "EUR", "GBP", "INR"])
    review = st.toggle("Review the search plan before searching", value=False)
    st.divider()
    st.subheader("How it works")
    st.markdown(
        "1. **Understand** the request, and ask if it's vague\n"
        "2. **Plan** title variants, location and date range\n"
        "3. **Fetch** live postings from Adzuna (widens the search up to twice if too few)\n"
        "4. **Analyse** skills with Gemini in parallel batches; pay and demand in code\n"
        "5. **Write** a brief where every number traces to postings")
    st.caption("LangGraph · LangChain · Gemini · Adzuna")

# ------------------------------------------------------------------ header & input
st.title("Talent Market Scout")
st.markdown('<p class="muted">Turn a hiring request into an evidence-backed market brief: '
            'open roles, pay, in-demand skills and how hard the role will be to fill.</p>',
            unsafe_allow_html=True)

with st.form("request_form", border=True):
    c1, c2 = st.columns([5, 1], vertical_alignment="bottom")
    request = c1.text_input("Role and location", value=ss.request,
                            placeholder="e.g. Senior Data Engineer, London")
    go = c2.form_submit_button("Scout market", type="primary", width="stretch")
st.caption("Try an example:")
ex_cols = st.columns(len(EXAMPLES))
for col, ex in zip(ex_cols, EXAMPLES):
    if col.button(ex, width="stretch"):
        ss.request = ex
        start(ex, user_id, review, currency)
if go:
    if request.strip():
        ss.request = request.strip()
        start(ss.request, user_id, review, currency)
    else:
        st.warning("Type a role and a location first, for example: Data Analyst, Bangalore.")

# ------------------------------------------------------------------ pauses
p = ss.pending
if p and p["type"] == "clarify":
    with st.container(border=True):
        st.markdown("#### A couple of quick questions")
        st.markdown('<p class="muted">Your request could mean a few different searches. '
                    'Answer what you can; I\'ll make sensible assumptions for the rest.</p>',
                    unsafe_allow_html=True)
        with st.form("clarify", border=False):
            answers = [st.text_input(q, key=f"q{i}") for i, q in enumerate(p["questions"])]
            if st.form_submit_button("Continue", type="primary"):
                step(Command(resume=answers))
                st.rerun()

elif p and p["type"] == "review_plan":
    plan = p["plan"]
    with st.container(border=True):
        st.markdown("#### Review the search plan")
        st.markdown('<p class="muted">Nothing has been searched yet. Edit anything, then approve.</p>',
                    unsafe_allow_html=True)
        with st.form("plan", border=False):
            titles = st.text_input("Job titles to search (comma separated)", ", ".join(plan["title_variants"]))
            c1, c2 = st.columns(2)
            where = c1.text_input("Location (empty searches the whole country)", plan["where"])
            days = c2.number_input("Posted within the last N days", 1, 365, plan["max_days_old"])
            keywords = st.text_input("A posting counts if its title matches (comma separated)",
                                     ", ".join(plan["relevance_keywords"]))
            if st.form_submit_button("Approve and search", type="primary"):
                split = lambda s: [x.strip() for x in s.split(",") if x.strip()]  # noqa: E731
                step(Command(resume={"plan": {"title_variants": split(titles), "where": where,
                                              "max_days_old": int(days),
                                              "relevance_keywords": split(keywords)}}))
                st.rerun()

# ------------------------------------------------------------------ result
r = ss.result
if r:
    b = r["brief"]
    md = b["market_data"]
    d, c, sk = md["demand"], md["compensation"], md["skills"]
    rec, o, notes = b["recommendations"], b["hiring_outlook"], b["run_notes"]
    cur = c["currency"]

    st.markdown(f"## {b['role']} · {b['location']}")
    icon, fg, bg = OUTLOOK_STYLE[o["rating"]]
    st.markdown(f'<div class="outlook" style="background:{bg}; border-left:5px solid {fg};">'
                f'<h3 style="color:{fg};">{icon} Hiring outlook: {o["rating"]}</h3><p>{o["reason"]}</p></div>',
                unsafe_allow_html=True)

    k = st.columns(4)
    k[0].metric("Relevant postings", d["relevant_postings"], help="After dedupe and title filtering", border=True)
    k[1].metric("Posted in last 7 days", d["posted_last_7_days"], border=True)
    k[2].metric("Median pay (annual)", f"{c['median']:,} {cur}" if c.get("median") else "Not enough data",
                help=f"From {c['postings_with_pay']} postings that disclose pay", border=True)
    k[3].metric("Postings that disclose pay", f"{c['share_disclosing_pay']:.0%}", border=True)

    st.markdown(f"**Summary.** {b['summary']}")
    if notes["warnings"]:
        st.warning("Heads-up: " + " ".join(notes["warnings"][:2]))

    tabs = st.tabs(["Insights", "Recommendations", "Pay", "Skills", "Demand", "Postings", "Run notes", "Export"])

    with tabs[0]:
        rows = "".join(
            f'<div class="ins-row"><span class="ins-dot">●</span><span class="ins-text">{ins["finding"]}</span>'
            f'<span class="ins-side"><span class="pill" style="color:{CONF_STYLE[ins["confidence"]][0]}; '
            f'background:{CONF_STYLE[ins["confidence"]][1]};">{ins["confidence"]}</span>'
            f'<span class="ins-n">{ins["evidence_postings"]} postings</span></span></div>'
            for ins in b["insights"])
        st.markdown(f'<div class="ins-box">{rows}</div>', unsafe_allow_html=True)
        st.caption("Confidence: High = 30+ postings behind the finding, Medium = 10-29, Low = under 10.")

    with tabs[1]:
        band = rec["salary_band"]
        c1, c2 = st.columns(2)
        with c1, st.container(border=True):
            st.markdown("**Suggested job title**")
            st.markdown(f"### {rec['job_title']}")
        with c2, st.container(border=True):
            st.markdown("**Suggested salary band (annual)**")
            st.markdown(f"### {band['low']:,.0f} to {band['high']:,.0f} {band['currency']}" if band.get("low")
                        else "### Not enough data")
            st.caption(band["basis"])
        with st.container(border=True):
            st.markdown("**Lead the job description with these skills**")
            st.markdown(" ".join(f'<span class="pill" style="background:#eaf2fc; color:#1b5fae; margin:2px;">'
                                 f'{s}</span>' for s in rec["lead_skills"]), unsafe_allow_html=True)

    with tabs[2]:
        if c.get("median"):
            k = st.columns(3)
            k[0].metric("25th percentile", f"{c['p25']:,} {cur}", border=True)
            k[1].metric("Median", f"{c['median']:,} {cur}", border=True)
            k[2].metric("75th percentile", f"{c['p75']:,} {cur}", border=True)
            rows = salaries(r.get("postings", []), r["local_currency"], cur)
            hist = alt.Chart(alt.Data(values=rows)).mark_bar(color=SERIES, cornerRadiusTopLeft=4,
                                                              cornerRadiusTopRight=4).encode(
                x=alt.X("salary:Q", bin=alt.Bin(maxbins=12), title=f"Annual salary ({cur})",
                        axis=alt.Axis(labelColor=TEXT_2, titleColor=TEXT_2, format="~s")),
                y=alt.Y("count():Q", title="Postings", axis=alt.Axis(gridColor="#eeeeee", tickMinStep=1,
                                                                     labelColor=TEXT_2, titleColor=TEXT_2)),
                tooltip=[alt.Tooltip("salary:Q", bin=True, title="Salary range", format=",.0f"),
                         alt.Tooltip("count():Q", title="Postings")])
            median_rule = alt.Chart(alt.Data(values=[{"m": c["median"]}])).mark_rule(
                color=TEXT_2, strokeDash=[6, 4], strokeWidth=1.5).encode(x="m:Q", tooltip=[
                    alt.Tooltip("m:Q", title="Median", format=",.0f")])
            st.altair_chart((hist + median_rule).properties(height=260).configure_view(strokeWidth=0),
                            width="stretch")
            st.caption("Dashed line: median. " + " ".join(a for a in notes["assumptions"]
                                                            if "salar" in a.lower() or "estimated" in a.lower()))
            with st.expander("Table view"):
                st.dataframe(rows, width="stretch")
        else:
            st.info(f"Only {c['postings_with_pay']} postings disclose pay, which is too few for a reliable range.")

    with tabs[3]:
        st.caption(f"Share of the {d['relevant_postings']} postings that ask for each skill. "
                   "Each skill counts once per posting; spelling variants are merged.")
        rows = [{"skill": s["skill"], "share": round(s["share"] * 100, 1), "postings": s["postings"]}
                for s in sk["top_skills"]]
        bar_chart(rows, "skill", "share", "% of postings", fmt=".1f")

    with tabs[4]:
        k = st.columns(3)
        k[0].metric("Distinct employers", d["distinct_employers"], border=True)
        k[1].metric("Posted in last 30 days", d["posted_last_30_days"], border=True)
        k[2].metric("Median posting age", f"{d['median_age_days']} days" if d["median_age_days"] is not None
                    else "n/a", border=True)
        st.markdown("**Top hiring employers**")
        bar_chart([{"employer": e["name"], "postings": e["postings"]} for e in d["top_employers"]],
                  "employer", "postings", "Postings")

    with tabs[5]:
        st.dataframe([{"Title": j["title"], "Company": j["company"], "Location": j["location"],
                       "Posted": (j.get("created") or "")[:10], "Salary min": j["salary_min"],
                       "Salary max": j["salary_max"], "Estimated salary": j["salary_is_predicted"],
                       "Link": j["url"]} for j in r.get("postings", [])],
                     column_config={"Link": st.column_config.LinkColumn(display_text="Open")},
                     width="stretch", hide_index=True)

    with tabs[6]:
        st.markdown(f"**Postings:** {notes['postings_fetched']} fetched, {notes['postings_analysed']} analysed, "
                    f"{notes['fetch_rounds']} fetch round(s).")
        st.markdown("**Questions asked**")
        if notes["questions_and_answers"]:
            for qa in notes["questions_and_answers"]:
                st.markdown(f"- {qa['question']}  \n  ↳ _{qa['answer']}_")
        else:
            st.markdown("- None: the request was clear.")
        st.markdown("**Searches run**")
        st.code("\n".join(notes["search_queries"]) or "none", language=None)
        if notes["assumptions"]:
            st.markdown("**Assumptions**")
            st.markdown("\n".join(f"- {a}" for a in notes["assumptions"]))
        if notes["warnings"]:
            st.markdown("**Warnings**")
            st.markdown("\n".join(f"- {w}" for w in notes["warnings"]))

    with tabs[7]:
        c1, c2 = st.columns(2)
        c1.download_button("Download brief (Markdown)", r["brief_markdown"], "brief.md", width="stretch")
        c2.download_button("Download brief (JSON)", json.dumps(b, indent=2), "brief.json",
                           width="stretch")
        with st.expander("Preview Markdown"):
            st.markdown(r["brief_markdown"])
        with st.expander("Raw JSON"):
            st.json(b)
