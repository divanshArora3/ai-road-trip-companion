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
    graph.add_node("format_response", format_response)

    graph.add_edge(START, "validate_request")
    graph.add_edge("validate_request", "destination_ranking")
    graph.add_edge("destination_ranking", "route_planning")
    graph.add_edge("route_planning", "weather_forecast")
    graph.add_edge("weather_forecast", "calculate_budget")
    graph.add_edge("calculate_budget", "itinerary_generation")
    graph.add_edge("itinerary_generation", "verify_plan")
    graph.add_edge("verify_plan", "format_response")
    graph.add_edge("format_response", END)
    return graph.compile()
