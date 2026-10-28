from langgraph.graph import StateGraph, START, END
from app.agents.state import TripState
from app.agents.nodes import (
    validate_request,
    research_destinations,
    plan_route,
    fetch_weather,
    calculate_budget,
    build_itinerary,
    verify_plan,
    revise_route,
    revise_budget,
    revise_itinerary,
    format_response,
)


def build_trip_graph():
    graph = StateGraph(TripState)
    graph.add_node("validate_request", validate_request)
    graph.add_node("destination_ranking", research_destinations)
    graph.add_node("route_planning", plan_route)
    graph.add_node("weather_forecast", fetch_weather)
    graph.add_node("calculate_budget", calculate_budget)
    graph.add_node("itinerary_generation", build_itinerary)
    graph.add_node("verify_plan", verify_plan)
    graph.add_node("revise_route", revise_route)
    graph.add_node("revise_budget", revise_budget)
    graph.add_node("revise_itinerary", revise_itinerary)
    graph.add_node("format_response", format_response)

    graph.add_edge(START, "validate_request")
    graph.add_edge("validate_request", "destination_ranking")
    graph.add_edge("destination_ranking", "route_planning")
    graph.add_conditional_edges(
        "route_planning",
        lambda state: "calculate_budget" if state.get("call_counts", {}).get("route_plans", 0) > 1 else "weather_forecast",
        {"weather_forecast": "weather_forecast", "calculate_budget": "calculate_budget"},
    )
    graph.add_edge("weather_forecast", "calculate_budget")
    graph.add_edge("calculate_budget", "itinerary_generation")
    graph.add_edge("itinerary_generation", "verify_plan")
    graph.add_conditional_edges(
        "verify_plan",
        lambda state: state.get("verification_decision", "finish"),
        {"revise_route": "revise_route", "revise_budget": "revise_budget", "revise_itinerary": "revise_itinerary", "finish": "format_response"},
    )
    graph.add_edge("revise_route", "route_planning")
    graph.add_edge("revise_budget", "calculate_budget")
    graph.add_edge("revise_itinerary", "itinerary_generation")
    graph.add_edge("format_response", END)
    return graph.compile()


def build_trip_modification_graph():
    """Reuse planning nodes, dispatching only through dependencies of changed fields."""
    graph = StateGraph(TripState)
    graph.add_node("destination_ranking", research_destinations)
    graph.add_node("route_planning", plan_route)
    graph.add_node("weather_forecast", fetch_weather)
    graph.add_node("calculate_budget", calculate_budget)
    graph.add_node("itinerary_generation", build_itinerary)
    graph.add_node("verify_plan", verify_plan)
    graph.add_node("revise_route", revise_route)
    graph.add_node("revise_budget", revise_budget)
    graph.add_node("revise_itinerary", revise_itinerary)
    graph.add_node("format_response", format_response)

    def first_step(state: TripState) -> str:
        steps = set(state.get("recalculation_steps", []))
        if "destination_research" in steps:
            return "destination_ranking"
        if "route_planning" in steps:
            return "route_planning"
        if "weather_forecast" in steps:
            return "weather_forecast"
        if "budget_calculation" in steps:
            return "calculate_budget"
        if "itinerary_generation" in steps:
            return "itinerary_generation"
        return "verify_plan"

    graph.add_conditional_edges(START, first_step, {
        "destination_ranking": "destination_ranking",
        "route_planning": "route_planning",
        "weather_forecast": "weather_forecast",
        "calculate_budget": "calculate_budget",
        "itinerary_generation": "itinerary_generation",
        "verify_plan": "verify_plan",
    })
    graph.add_edge("destination_ranking", "route_planning")
    graph.add_conditional_edges(
        "route_planning",
        lambda state: (
            "calculate_budget" if state.get("call_counts", {}).get("route_plans", 0) > 1
            else "weather_forecast" if "weather_forecast" in state.get("recalculation_steps", [])
            else "calculate_budget"
        ),
        {"weather_forecast": "weather_forecast", "calculate_budget": "calculate_budget"},
    )
    graph.add_conditional_edges(
        "weather_forecast",
        lambda state: "calculate_budget" if "budget_calculation" in state.get("recalculation_steps", []) else "itinerary_generation",
        {"calculate_budget": "calculate_budget", "itinerary_generation": "itinerary_generation"},
    )
    graph.add_conditional_edges(
        "calculate_budget",
        lambda state: "itinerary_generation" if "itinerary_generation" in state.get("recalculation_steps", []) else "verify_plan",
        {"itinerary_generation": "itinerary_generation", "verify_plan": "verify_plan"},
    )
    graph.add_edge("itinerary_generation", "verify_plan")
    graph.add_conditional_edges(
        "verify_plan",
        lambda state: state.get("verification_decision", "finish"),
        {"revise_route": "revise_route", "revise_budget": "revise_budget", "revise_itinerary": "revise_itinerary", "finish": "format_response"},
    )
    graph.add_edge("revise_route", "route_planning")
    graph.add_edge("revise_budget", "calculate_budget")
    graph.add_edge("revise_itinerary", "itinerary_generation")
    graph.add_edge("format_response", END)
    return graph.compile()
