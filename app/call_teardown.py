"""Shared live-agent teardown (used by agent.finish and exit tests)."""

_teardown_done: set[int] = set()


async def teardown_live_agent(intro, bridge, close, *, drain_s: float = 1.0) -> None:
    key = id(bridge)
    if key in _teardown_done:
        return
    _teardown_done.add(key)
    await intro.drain_router_shadow(drain_s)
    intro.shutdown()
    if close.reason is None:
        close.note("unknown", "the call ended without a stop, hangup, or disconnect")
    await bridge.stop_agent()


def reset_teardown_guard(bridge) -> None:
    _teardown_done.discard(id(bridge))