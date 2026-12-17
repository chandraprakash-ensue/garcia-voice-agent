"""Intent route latency must match intent_source 'llm' (not only legacy 'intent_llm')."""

from script import ScriptedIntro


def test_route_ms_for_llm_source():
    intro = ScriptedIntro.__new__(ScriptedIntro)
    intro.intent_llm_stats = [{"latency_ms": 312, "used": True}]
    intro.line_router_stats = []

    turn = {"intent_source": "llm", "route_ms": 312}
    assert intro._route_ms_for_turn(turn) == 312.0

    assert intro._route_ms_for_source("llm") == 312.0
    assert intro._route_ms_for_source("rules") == 0.0