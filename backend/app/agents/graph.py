from langgraph.graph import StateGraph, START, END
from app.agents.state import TripState
from app.agents.nodes import (
    validate_request,
    research_destinations,
    calculate_budget,
    build_itinerary,
    verify_plan,
    format_response,
)


def build_trip_graph():
    graph = StateGraph(TripState)
    graph.add_node("validate_request", validate_request)
    graph.add_node("research_destinations", research_destinations)
    graph.add_node("calculate_budget", calculate_budget)
    graph.add_node("build_itinerary", build_itinerary)
    graph.add_node("verify_plan", verify_plan)
    graph.add_node("format_response", format_response)

    graph.add_edge(START, "validate_request")
    graph.add_edge("validate_request", "research_destinations")
    graph.add_edge("research_destinations", "calculate_budget")
    graph.add_edge("calculate_budget", "build_itinerary")
    graph.add_edge("build_itinerary", "verify_plan")
    graph.add_edge("verify_plan", "format_response")
    graph.add_edge("format_response", END)
    return graph.compile()
