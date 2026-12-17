"""Production-only patches for mutation canaries (restore after run)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any


class MutationStack:
    def __init__(self) -> None:
        self._restores: list[Callable[[], None]] = []

    def apply(self, mut: dict[str, Any]) -> None:
        if mut.get("allow_phantom_script"):
            import stt_noise

            _orig = stt_noise.is_noise_transcript

            def _noise(text: str) -> bool:
                raw = (text or "").strip()
                if stt_noise._PHANTOM_SCRIPTS.search(raw):
                    return False
                return _orig(text)

            stt_noise.is_noise_transcript = _noise  # type: ignore[assignment]

            def _restore() -> None:
                stt_noise.is_noise_transcript = _orig  # type: ignore[assignment]

            self._restores.append(_restore)

        if mut.get("disable_1b_llm_accept") or mut.get("disable_1b_gate"):
            import stt_noise

            _orig = stt_noise.llm_accept_allowed
            stt_noise.llm_accept_allowed = lambda text, confidence=0.0: True  # type: ignore[assignment]

            def _restore() -> None:
                stt_noise.llm_accept_allowed = _orig  # type: ignore[assignment]

            self._restores.append(_restore)

        if mut.get("disable_resolve_llm_1b"):
            import intent_llm

            _orig = intent_llm.resolve_llm_override

            def _resolve(*args: Any, **kwargs: Any) -> str | None:
                model_intent = kwargs.get("model_intent") or (args[0] if args else "")
                confidence = float(kwargs.get("confidence") or (args[1] if len(args) > 1 else 0))
                if (model_intent or "").upper() == "ACCEPT" and confidence >= 0.85:
                    return "YES_EXPLICIT"
                return _orig(*args, **kwargs)

            intent_llm.resolve_llm_override = _resolve  # type: ignore[assignment]

            def _restore() -> None:
                intent_llm.resolve_llm_override = _orig  # type: ignore[assignment]

            self._restores.append(_restore)

        if mut.get("disable_connect_policy"):
            import stt_noise

            o_direct = stt_noise.connect_ask_direct_handoff
            o_weak = stt_noise.connect_ask_weak_only

            stt_noise.connect_ask_direct_handoff = lambda *a, **k: True  # type: ignore[assignment]
            stt_noise.connect_ask_weak_only = lambda *a, **k: False  # type: ignore[assignment]

            def _restore() -> None:
                stt_noise.connect_ask_direct_handoff = o_direct  # type: ignore[assignment]
                stt_noise.connect_ask_weak_only = o_weak  # type: ignore[assignment]

            self._restores.append(_restore)

        if mut.get("disable_flow_handler_1b"):
            import flow as flow_mod

            _orig = flow_mod.CallFlow._offer_v4

            def _offer(self, label: str, text: str):  # noqa: ANN001
                if label in ("YES_EXPLICIT", "YES_WEAK", "INTERESTED") and self._connect_ask_played():
                    return self._handoff()
                return _orig(self, label, text)

            flow_mod.CallFlow._offer_v4 = _offer  # type: ignore[method-assign]

            def _restore() -> None:
                flow_mod.CallFlow._offer_v4 = _orig  # type: ignore[method-assign]

            self._restores.append(_restore)

        if mut.get("disable_all_1b_layers"):
            inner = MutationStack()
            inner.apply(
                {
                    "disable_1b_llm_accept": True,
                    "disable_resolve_llm_1b": True,
                    "disable_connect_policy": True,
                    "disable_flow_handler_1b": True,
                }
            )
            self._restores.extend(inner._restores)

        if mut.get("disable_eager_stop"):
            import script

            orig_apply = script.ScriptedIntro._apply_reply

            async def _apply_no_early_stop(self, text: str, **kwargs: Any) -> None:
                saved = self._on_cancel_agent
                self._on_cancel_agent = None
                try:
                    await orig_apply(self, text, **kwargs)
                finally:
                    self._on_cancel_agent = saved

            script.ScriptedIntro._apply_reply = _apply_no_early_stop  # type: ignore[method-assign]

            orig_act = script.ScriptedIntro._act

            async def _act_no_stop(self, step):  # noqa: ANN001
                saved = self._on_cancel_agent
                self._on_cancel_agent = None
                try:
                    await orig_act(self, step)
                finally:
                    self._on_cancel_agent = saved

            script.ScriptedIntro._act = _act_no_stop  # type: ignore[method-assign]

            def _restore() -> None:
                script.ScriptedIntro._apply_reply = orig_apply  # type: ignore[method-assign]
                script.ScriptedIntro._act = orig_act  # type: ignore[method-assign]

            self._restores.append(_restore)

        if mut.get("disable_who_cap"):
            import flow as flow_mod

            orig = flow_mod.CallFlow._handler_v4

            def _patched(self, label: str):  # noqa: ANN001
                if label == "WHO":
                    self.handler_count += 1
                    return self._play_listen("about")
                return orig(self, label)

            flow_mod.CallFlow._handler_v4 = _patched  # type: ignore[method-assign]

            def _restore() -> None:
                flow_mod.CallFlow._handler_v4 = orig  # type: ignore[method-assign]

            self._restores.append(_restore)

        if mut.get("disable_hold_cadence"):
            import script

            orig = script.ScriptedIntro._start_handoff_hold_cadence

            def _noop(self) -> None:
                return None

            script.ScriptedIntro._start_handoff_hold_cadence = _noop  # type: ignore[method-assign]

            def _restore() -> None:
                script.ScriptedIntro._start_handoff_hold_cadence = orig  # type: ignore[method-assign]

            self._restores.append(_restore)

        if mut.get("disable_confirm_cap"):
            import flow as flow_mod
            from stt_noise import connect_ask_weak_only

            _orig = flow_mod.CallFlow._handle_v4

            def _handle_v4(self, label: str, text: str):  # noqa: ANN001
                if label == "CONFIRM_CONNECT" or (
                    self.state == flow_mod.OFFER
                    and self._connect_ask_played()
                    and connect_ask_weak_only(text)
                ):
                    self.confirm_connect_played = False
                return _orig(self, label, text)

            flow_mod.CallFlow._handle_v4 = _handle_v4  # type: ignore[method-assign]

            def _restore() -> None:
                flow_mod.CallFlow._handle_v4 = _orig  # type: ignore[method-assign]

            self._restores.append(_restore)

    def restore(self) -> None:
        for fn in reversed(self._restores):
            fn()
        self._restores.clear()