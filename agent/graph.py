
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.store.memory import InMemoryStore

from . import nodes
from .state import ScoutState


def build_graph(checkpointer=None, store=None):
    g = StateGraph(ScoutState)
    g.add_node("intake", nodes.intake)
    g.add_node("clarify", nodes.clarify)
    g.add_node("plan_search", nodes.plan_search)
    g.add_node("review_plan", nodes.review_plan)
    g.add_node("fetch", nodes.fetch)
    g.add_node("broaden", nodes.broaden)
    g.add_node("analyse_batch", nodes.analyse_batch)
    g.add_node("aggregate", nodes.aggregate)
    g.add_node("write_brief", nodes.write_brief)

    g.add_edge(START, "intake")
    g.add_conditional_edges("intake", nodes.route_after_intake, ["clarify", "plan_search"])
    g.add_edge("clarify", "intake")
    g.add_conditional_edges("plan_search", nodes.route_after_plan, ["review_plan", "fetch"])
    g.add_edge("review_plan", "fetch")
    g.add_conditional_edges("fetch", nodes.route_after_fetch, ["broaden", "analyse_batch", "aggregate"])
    g.add_edge("broaden", "fetch")
    g.add_edge("analyse_batch", "aggregate")
    g.add_edge("aggregate", "write_brief")
    g.add_edge("write_brief", END)
    return g.compile(checkpointer=checkpointer or MemorySaver(), store=store or InMemoryStore())
