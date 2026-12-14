"""Shared graph wiring and retry bounds for isolated reflection loops."""

from functools import partial
from typing import Any, Callable

from langgraph.graph import END, START, StateGraph


def can_retry(attempt: int, max_attempts: int) -> bool:
    return attempt < max_attempts


def next_route(state: dict[str, Any]) -> str:
    return str(state.get("route", "fail"))


def assemble_reflection_graph(
    state_type: type,
    dependencies: Any,
    *,
    nodes: dict[str, Callable],
    gates: dict[str, tuple[Callable, dict[str, str]]],
):
    """Wire business nodes without embedding their validation or review policy."""
    graph = StateGraph(state_type)
    for name, node in nodes.items():
        graph.add_node(name, partial(node, dependencies))
    graph.add_edge(START, "generate_candidate")
    graph.add_edge("generate_candidate", "hard_check_candidate")
    for name, (router, routes) in gates.items():
        graph.add_conditional_edges(name, partial(router, dependencies), routes)
    if "critic_candidate" not in gates:
        graph.add_edge("critic_candidate", "route_candidate")
    graph.add_conditional_edges(
        "route_candidate",
        next_route,
        {
            "accept": END,
            "revise": "generate_candidate",
            "block": END,
            "fail": END,
            "not_needed": END,
        },
    )
    # The outer workflow node owns the durable checkpoint boundary.
    return graph.compile(checkpointer=False)
