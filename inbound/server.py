"""Inbound Twilio server entrypoint wrapping the shared Pipecat pipeline."""

from __future__ import annotations

import sys

from inbound.config import apply_inbound_env_defaults


def main() -> None:
    """Boot the inbound voice agent replica with hardened security defaults."""
    apply_inbound_env_defaults()

    import agent  # noqa: E402
    from dashboard_api import require_admin_configured  # noqa: E402
    from inbound.dev_bridge import register_dev_bridge_routes  # noqa: E402
    from inbound.webhook import register_inbound_routes  # noqa: E402

    # Pipecat's runner looks for `bot` on sys.modules["__main__"].
    globals()["bot"] = agent.bot
    main_mod = sys.modules.get("__main__")
    if main_mod is not None:
        setattr(main_mod, "bot", agent.bot)

    from java_api import java_mode
import utils.transport
import utils.session
    if java_mode():
        agent.serve(extra_route_registrars=(register_inbound_routes,))
    else:
        require_admin_configured()
        agent.serve(extra_route_registrars=(register_inbound_routes, register_dev_bridge_routes))


if __name__ == "__main__":
    main()
