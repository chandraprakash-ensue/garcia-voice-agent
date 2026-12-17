"""Speak-first dialog: v3 (production) and v4 (sales scenario).

Gated by CallFlow.script_flow ('v3'|'v4'). v3 behaviour stays as before.
No audio/Pipecat here. webhook_outcome maps internal outcomes to the seven
n8n call-outcome values (contract unchanged).
"""

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from classify import classify, detect_language, normalise

if TYPE_CHECKING:
    from script_voice import ClipLine

GREET = "greet"
HOOK = "hook"
OFFER = "offer"
BUSY = "busy"
SEND_INFO = "send_info"
PITCH = "pitch"
CONNECTING = "connecting"

MAX_TURNS = 8
HEAR_CAP = 3
HOLD_CAP = 2
POST_HEAR_SILENCE_S = 4.5
SECOND_ASK_YES = {"ok", "okay", "alright", "theek hai", "thik hai"}

# Fixed-order banks (per-bank cursors; one_moment shared by hold+wait).
BANKS = {
    "hear": ("hear_you", "hear_2", "hear_3"),
    "hold": ("one_moment", "hold_2"),
    "wait": ("one_moment", "wait_2"),
    "clarify": ("clarify", "clarify_2"),
}

# Bare refusal on permission asks (greet/hook) -> busy_offer, not hangup.
_BARE_PERMISSION_NO = frozenset(
    {"no", "nope", "nah", "nahi", "nahin", "नहीं"}
)


def _bare_permission_no(text: str) -> bool:
    """True for bare no / nahi (incl. merged fragments like 'ha no')."""
    norm = normalise(text)
    if norm in _BARE_PERMISSION_NO:
        return True
    if any(w in norm for w in ("thanks", "thank", "interested", "bye")):
        return False
    parts = norm.split()
    return bool(parts) and parts[-1] in _BARE_PERMISSION_NO

RETRY_CLIP = {
    GREET: "intro_short",
    HOOK: "intro_short",
    OFFER: "offer_short",
    BUSY: "busy_offer",
    SEND_INFO: "offer_short",
    PITCH: "offer_short",
}

CONNECT_ASK_CLIPS = frozenset({"offer", "offer_short", "bridge_ai", "send_info"})

# v4 offer ladder (non-yes advances). Max 4 asks.
OFFER_LADDER = ("offer", "offer_short", "offer_alt", "offer_final")

# Either/or clips: email/details vs callback vs connect.
EITHER_OR_CLIPS = frozenset({"offer_alt", "not_decision_maker", "offer_final", "busy_offer"})
DETAILS_WORDS = (
    "email", "mail", "send", "details", "whatsapp", "brochure", "info",
    "bhej", "message",
)
CALLBACK_WORDS = (
    "call back", "callback", "call later", "later", "baad", "callback",
    "call me later", "phone later",
)

HANDLER_CLIPS = frozenset(
    {
        "about",
        "is_this_ai",
        "bridge_ai",
        "what_does_it_do",
        "how_it_works",
        "price",
        "industry_fit",
        "already_have",
        "in_house",
        "not_decision_maker",
        "number_source",
        "human_request",
        "trust_quality",
        "send_info",
    }
)

CLIP_TO_HANDLER_LABEL: dict[str, str] = {}

HANDLER_LABEL_TO_CLIP = {
    "WHO": "about",
    "IDENTITY": "about",
    "IS_AI": "is_this_ai",
    "AI_QUESTION": "is_this_ai",
    "TECH": "bridge_ai",
    "WHAT_DOES_IT_DO": "what_does_it_do",
    "HOW_IT_WORKS": "how_it_works",
    "PRICE": "price",
    "INDUSTRY_FIT": "industry_fit",
    "ALREADY_HAVE": "already_have",
    "IN_HOUSE": "in_house",
    "NOT_DECISION_MAKER": "not_decision_maker",
    "NUMBER_SOURCE": "number_source",
    "LEAD_SOURCE_Q": "number_source",
    "HUMAN_REQUEST": "human_request",
    "TRUST_QUALITY": "trust_quality",
    "SEND_INFO": "send_info",
}

for _lbl, _clip in HANDLER_LABEL_TO_CLIP.items():
    CLIP_TO_HANDLER_LABEL.setdefault(_clip, _lbl)

OVERRIDE_LABELS = frozenset(
    {
        "YES_EXPLICIT",
        "YES_WEAK",
        "INTERESTED",
        "MAYBE",
        "WHAT_DOES_IT_DO",
        "HOW_IT_WORKS",
        "AI_QUESTION",
        "IS_AI",
        "HEAR_CHECK",
        "WHO",
        "IDENTITY",
        "PRICE",
        "TECH",
        "SEND_INFO",
        "CONFIRM_CONNECT",
        "BUSY",
        "HOLD",
        "GREETING",
        "UNCLEAR",
        "LEAD_SOURCE_Q",
        "NUMBER_SOURCE",
        "INDUSTRY_FIT",
        "ALREADY_HAVE",
        "IN_HOUSE",
        "NOT_DECISION_MAKER",
        "HUMAN_REQUEST",
        "TRUST_QUALITY",
        # Hard exits excluded: LLM must not inject them.
    }
)


@dataclass(frozen=True)
class Step:
    clips: tuple[str, ...]
    then: str  # "listen" | "ai" | "hangup"
    outcome: str | None = None
    intent: str = ""


@dataclass
class CallFlow:
    default_language: str = "en"
    language_lock: str = ""
    max_turns: int = MAX_TURNS
    state: str = GREET
    language: str = "en"
    played: set = field(default_factory=set)
    retries: dict = field(default_factory=dict)
    asks: int = 0
    last_clip: str | None = None
    intent: str = ""
    showed_interest: bool = False
    asked_question: bool = False
    asked_pricing: bool = False
    asked_technology: bool = False
    turns: int = 0
    finished: bool = False
    identified: bool = False
    about_available: bool = True
    silence_steps: int = 0
    unclear_count: int = 0
    outcome: str | None = None
    last_state: str = GREET
    label: str = ""
    script_flow: str = "v3"
    soft_rebuttal: bool = False
    handler_count: int = 0
    soft_rebuttal_used: bool = False
    awaiting_soft_rebuttal: bool = False
    busy_prompts: int = 0
    hear_count: int = 0
    hold_count: int = 0
    bank_cursors: dict = field(default_factory=dict)
    after_hear: bool = False
    post_hear_silence_count: int = 0
    last_bank: str | None = None
    last_bank_index: int | None = None
    cancel_pending_agent: bool = False
    confirm_connect_played: bool = False
    router_plays: int = 0
    line_router_max: int = 4
    clip_lines: dict | None = None

    def __post_init__(self) -> None:
        if self.language_lock in ("en", "hi"):
            self.language = self.language_lock
        else:
            self.language = self.default_language
        if self.script_flow not in ("v3", "v4", "inbound"):
            self.script_flow = "v3"
        if not self.bank_cursors:
            self.bank_cursors = {name: 0 for name in BANKS}

    # ------------------------------------------------------------ public API

    def on_reply(
        self,
        text: str,
        label: str | None = None,
        router_clip: str | None = None,
    ) -> Step:
        # CONNECTING keeps finished=False so WAIT / hard exits still route.
        if self.finished:
            return Step((), "listen")
        self.turns += 1
        self.silence_steps = 0
        self.last_bank = None
        self.last_bank_index = None
        if self.language_lock not in ("en", "hi"):
            self.language = detect_language(text, self.language)
        if label is not None and label not in OVERRIDE_LABELS:
            label = None
        resolved = label or classify(text)
        self.label = resolved
        if resolved != "UNCLEAR":
            self.unclear_count = 0
        if self.turns == 1 and resolved == "VOICEMAIL":
            return self._end((), "voicemail")
        if self.script_flow == "v4":
            if resolved == "UNCLEAR" and router_clip:
                return self._router_clip_v4(router_clip)
            return self._handle_v4(resolved, text)
        return self._handle(resolved, text)

    def on_silence(self) -> Step:
        if self.finished:
            return Step((), "listen")
        self.turns += 1
        self.label = "SILENCE"
        self.last_bank = None
        self.last_bank_index = None
        if self.script_flow == "v4" and self.after_hear:
            return self._post_hear_silence()
        self.silence_steps += 1
        if self.script_flow == "v4":
            return self._silence_v4()
        if self.silence_steps == 1:
            if self.state == GREET and "hook" not in self.played:
                self.silence_steps = 0
                return self._go_hook()
            return self._play_listen(RETRY_CLIP[self.state])
        if self.silence_steps == 2:
            self.played.add("hear_you")
            self.last_clip = "hear_you"
            return Step(("hear_you",), "listen")
        return Step((), "listen")

    def ack_count_for_log(self) -> int | None:
        if self.last_bank == "hear":
            return self.hear_count
        if self.last_bank == "hold":
            return self.hold_count
        if self.last_bank in ("wait", "clarify") and self.last_bank_index is not None:
            return self.last_bank_index + 1
        return None

    def handoff_fields(self) -> dict:
        return {
            "language": self.language,
            "last_state": self.last_state,
            "intent": self.intent,
            "showed_interest": self.showed_interest,
            "asked_pricing": self.asked_pricing,
            "asked_technology": self.asked_technology,
            "asked_question": self.asked_question,
        }

    # -------------------------------------------------------- v3 (unchanged)

    def _handle(self, label: str, text: str) -> Step:
        if label == "DND":
            return self._end(("dnd",), "do_not_call")
        if label == "OBJECT":
            return self._end(("goodbye",), "not_interested")
        if label == "HOLD":
            return self._hold()
        if label == "BUSY":
            # Already in busy: treat as either/or reply (do not replay forever).
            if self.state == BUSY:
                return self._busy_reply(label)
            return self._busy()
        if label == "WRONG_PERSON":
            return self._end(("goodbye",), "wrong_person")
        # Soft labels that used to be hard exits under older phrase lists.
        if label == "NOT_DECISION_MAKER":
            return self._end(("goodbye",), "wrong_person")
        if label == "ALREADY_HAVE":
            return self._end(("goodbye",), "not_interested")
        if label == "NOT_INTERESTED":
            return self._end(("goodbye",), "not_interested")
        if label == "NO":
            # Permission questions: bare no/nahi -> busy_offer (not "no thanks").
            if self.state in (GREET, HOOK) and _bare_permission_no(text):
                return self._busy()
            return self._end(("goodbye",), "not_interested")
        if label == "SEND_INFO":
            return self._to_send_info()
        if self.state == BUSY:
            return self._busy_reply(label)
        if self.state == SEND_INFO:
            return self._send_info_reply(label, text)
        if label in ("LEAD_SOURCE_Q", "NUMBER_SOURCE"):
            return self._identify()
        if label in ("PRICE", "TECH", "WHAT_DOES_IT_DO", "HOW_IT_WORKS", "MAYBE"):
            return self._bridge()
        if label == "HEAR_CHECK":
            return self._hear()
        if label in ("AI_QUESTION", "IS_AI"):
            return self._is_this_ai()
        if label in ("WHO", "IDENTITY"):
            return self._identify()
        if label in (
            "INDUSTRY_FIT",
            "IN_HOUSE",
            "HUMAN_REQUEST",
            "TRUST_QUALITY",
        ):
            return self._unclear()
        if label == "UNCLEAR":
            return self._unclear()
        if label == "GREETING":
            if self.state == GREET:
                return self._go_hook()
            return self._hear()
        return self._state_reply(label, text)

    def _state_reply(self, label: str, text: str) -> Step:
        if self.state == GREET:
            if label in ("YES_EXPLICIT", "YES_WEAK", "INTERESTED"):
                self.showed_interest = True
                return self._go_hook()
            return self._unclear()
        if self.state == HOOK:
            if label in ("YES_EXPLICIT", "YES_WEAK", "INTERESTED"):
                self.showed_interest = True
                return self._go_offer()
            return self._unclear()
        return self._offer_reply(label, text)

    def _offer_reply(self, label: str, text: str) -> Step:
        if label == "YES_EXPLICIT" or (
            label in ("YES_WEAK", "INTERESTED") and normalise(text) in SECOND_ASK_YES
        ):
            return self._handoff()
        if label in ("NO", "NOT_INTERESTED"):
            return self._end(("goodbye",), "not_interested")
        if label in ("MAYBE", "WHAT_DOES_IT_DO", "HOW_IT_WORKS", "PRICE", "TECH"):
            return self._bridge()
        if label in ("YES_WEAK", "INTERESTED") and self.asks >= 2:
            return self._to_send_info()
        return self._ask("offer_short")

    def _busy_reply(self, label: str) -> Step:
        if label in ("YES_EXPLICIT", "YES_WEAK", "BUSY", "INTERESTED"):
            return self._end(("callback_ok",), "callback_requested")
        if label == "SEND_INFO":
            return self._to_send_info()
        if label in ("NO", "NOT_INTERESTED"):
            return self._end(("goodbye",), "not_interested")
        if label == "HOLD":
            return self._hold()
        if label == "UNCLEAR":
            return self._unclear()
        # Ambiguous (e.g. GREETING): one replay max, then assume callback.
        if self.busy_prompts >= 2:
            return self._end(("callback_ok",), "callback_requested")
        self.busy_prompts += 1
        return self._play_listen("busy_offer")

    def _hold(self) -> Step:
        """Caller asked for a brief pause."""
        if self.script_flow == "v4":
            return self._next_bank("hold")
        # v3 has no hold clip inventory; stay silent and listen.
        return Step((), "listen")

    def _next_bank(self, bank: str) -> Step:
        """Play next clip from BANKS[bank] via per-bank cursor (not global played)."""
        clips = BANKS[bank]
        cursor = self.bank_cursors.get(bank, 0)
        if bank == "hear":
            if self.hear_count >= HEAR_CAP:
                return self._end(("goodbye",), "no_response")
        elif bank == "hold":
            if self.hold_count >= HOLD_CAP:
                return self._end(("goodbye",), "no_response")
        elif bank == "wait":
            if cursor >= len(clips):
                return Step((), "listen")
        elif bank == "clarify":
            if cursor >= len(clips):
                return self._end(("goodbye",), "no_response")

        # Skip if next clip would equal last outbound clip (shared one_moment).
        while cursor < len(clips) and clips[cursor] == self.last_clip:
            cursor += 1
        if cursor >= len(clips):
            if bank == "wait":
                self.bank_cursors[bank] = cursor
                return Step((), "listen")
            if bank in ("hear", "hold", "clarify"):
                return self._end(("goodbye",), "no_response")
            return Step((), "listen")

        clip = clips[cursor]
        self.bank_cursors[bank] = cursor + 1
        self.last_bank = bank
        self.last_bank_index = cursor
        if bank == "hear":
            self.hear_count += 1
            self.after_hear = True
            self.post_hear_silence_count = 0
        elif bank == "hold":
            self.hold_count += 1
        return self._play_listen(clip)

    def _post_hear_silence(self) -> Step:
        """After HEAR ack: short_ask once; second silence -> goodbye."""
        self.after_hear = False
        self.post_hear_silence_count += 1
        if self.post_hear_silence_count >= 2:
            return self._end(("goodbye",), "no_response")
        short = "intro_short" if self.state in (GREET, HOOK) else "offer_short"
        if short == self.last_clip:
            return self._end(("goodbye",), "no_response")
        return self._play_listen(short)

    def _connecting_reply(self, label: str) -> Step:
        """Handoff wait: WAIT bank only; hard exits cancel pending agent."""
        if label == "DND":
            self.cancel_pending_agent = True
            return self._end(("dnd",), "do_not_call")
        if label in ("NO", "NOT_INTERESTED", "OBJECT"):
            self.cancel_pending_agent = True
            return self._end(("goodbye",), "not_interested")
        if label in ("HEAR_CHECK", "HOLD", "GREETING", "BUSY", "UNCLEAR"):
            return self._next_bank("wait")
        return Step((), "listen")

    def _send_info_reply(self, label: str, text: str) -> Step:
        if label == "CONFIRM_CONNECT":
            return self._handle_v4(label, text)
        if label == "YES_EXPLICIT" or (
            label in ("YES_WEAK", "INTERESTED") and normalise(text) in SECOND_ASK_YES
        ):
            self.intent = "send_details"
            return self._handoff()
        if label in ("NO", "NOT_INTERESTED"):
            return self._end(("goodbye",), "not_interested")
        if label in ("YES_WEAK", "INTERESTED", "UNCLEAR", "MAYBE"):
            return self._ask("offer_short")
        return self._unclear()

    def _unclear(self) -> Step:
        self.unclear_count += 1
        if self.unclear_count == 1:
            short = RETRY_CLIP.get(self.state, "intro_short")
            return self._play_many(["clarify", short])
        if self.unclear_count == 2 and "send_info" not in self.played:
            return self._to_send_info()
        return Step((), "listen")

    def _go_hook(self) -> Step:
        self.state = HOOK
        return self._play_listen("hook")

    def _go_offer(self) -> Step:
        self.showed_interest = True
        return self._ask("offer")

    def _busy(self) -> Step:
        self.state = BUSY
        self.busy_prompts += 1
        return self._play_listen("busy_offer")

    def _to_send_info(self) -> Step:
        self.intent = "send_details"
        self.showed_interest = True
        self.state = SEND_INFO
        if "send_info" in self.played:
            return self._ask("offer_short")
        return self._ask("send_info")

    def _bridge(self) -> Step:
        self.asked_question = True
        self.showed_interest = True
        if self.label == "PRICE":
            self.asked_pricing = True
        if self.label == "TECH":
            self.asked_technology = True
        return self._ask("bridge_ai")

    def _hear(self) -> Step:
        if "hear_you" not in self.played:
            return self._play_listen("hear_you")
        pending = self._pending_ask()
        if pending:
            if pending in CONNECT_ASK_CLIPS:
                return self._ask(pending)
            return self._play_listen(pending)
        return self._play_listen(RETRY_CLIP.get(self.state, "intro_short"))

    def _identify(self) -> Step:
        self.identified = True
        clips = ["about"]
        if self.state == GREET:
            clips.append("hook")
            self.state = HOOK
        return self._play_many(clips)

    def _is_this_ai(self) -> Step:
        clips = ["is_this_ai"]
        if self.state == GREET:
            clips.append("hook")
            self.state = HOOK
        return self._play_many(clips)

    def _pending_ask(self) -> str | None:
        if self.state == GREET:
            return None
        if self.state == HOOK:
            return "intro_short"
        if self.state == BUSY:
            return "busy_offer"
        if self.state == SEND_INFO:
            return "offer_short"
        return "offer_short" if "offer" in self.played else "offer"

    def _play_many(self, clips: list[str]) -> Step:
        for clip in clips:
            self.played.add(clip)
        self.last_clip = clips[-1]
        return Step(tuple(clips), "listen")

    def _ask(self, clip: str) -> Step:
        if clip in CONNECT_ASK_CLIPS:
            if self.asks >= 2 and clip != "send_info":
                if "send_info" not in self.played:
                    return self._to_send_info()
                return Step((), "listen")
            if clip != "send_info":
                self.asks += 1
            self.state = OFFER if self.state not in (BUSY, SEND_INFO) else self.state
            if clip == "send_info":
                self.state = SEND_INFO
            if clip == "offer":
                self.state = OFFER
        return self._play_listen(clip)

    def _play_listen(self, clip: str) -> Step:
        self.played.add(clip)
        self.last_clip = clip
        return Step((clip,), "listen")

    def revert_clip(self, clip: str) -> None:
        """Undo played/bank/caps when a clip is barge-cancelled almost immediately."""
        self.played.discard(clip)
        if self.last_clip == clip:
            self.last_clip = None
        bank = self.last_bank
        idx = self.last_bank_index
        if bank and idx is not None and bank in BANKS:
            clips = BANKS[bank]
            if idx < len(clips) and clips[idx] == clip:
                self.bank_cursors[bank] = idx
                if bank == "hear":
                    self.hear_count = max(0, self.hear_count - 1)
                    self.after_hear = False
                elif bank == "hold":
                    self.hold_count = max(0, self.hold_count - 1)
                self.last_bank = None
                self.last_bank_index = None

    def _handoff(self) -> Step:
        self.showed_interest = True
        self.last_state = self.state
        self.outcome = "send_info" if self.intent == "send_details" else "handoff_to_ai"
        self.played.add("connecting")
        self.last_clip = "connecting"
        if self.script_flow == "v4":
            # Delay finished so CONNECTING can take WAIT / hard exits.
            self.state = CONNECTING
            self.finished = False
            return Step(("connecting",), "ai", self.outcome, self.intent)
        self.finished = True
        return Step(("connecting",), "ai", self.outcome, self.intent)

    def mark_handoff_complete(self) -> None:
        """Agent audio is live; stop accepting CONNECTING replies."""
        self.finished = True
        if self.state == CONNECTING or self.script_flow == "inbound":
            self.last_state = self.state

    def _end(self, clips: tuple[str, ...], outcome: str) -> Step:
        if outcome in (
            "do_not_call",
            "not_interested",
            "no_clear_answer",
            "wrong_person",
            "no_response",
            "callback_requested",
        ):
            if self.state == CONNECTING:
                self.cancel_pending_agent = True
            elif self.last_clip in CONNECT_ASK_CLIPS or self.state in (
                OFFER,
                SEND_INFO,
                PITCH,
                CONNECTING,
                BUSY,
            ):
                self.cancel_pending_agent = True
        self.finished = True
        self.last_state = self.state
        self.outcome = outcome
        return Step(clips, "hangup", outcome)

    # -------------------------------------------------------- v4

    def _silence_v4(self) -> Step:
        # still_there -> speak_up -> no_clear_answer hangup
        if self.silence_steps == 1:
            if self.state == GREET and "hook" not in self.played:
                # First silence after greet: still_there (not auto-hook).
                return self._play_listen("still_there")
            return self._play_listen("still_there")
        if self.silence_steps == 2:
            return self._play_listen("speak_up")
        if self.state == BUSY:
            # Keep the defer/callback path open after busy_offer (e.g. time-of-day reply).
            self.silence_steps = 0
            return Step((), "listen")
        return self._end(("no_clear_answer",), "no_clear_answer")

    def _handle_v4(self, label: str, text: str) -> Step:
        if self.awaiting_soft_rebuttal:
            return self._soft_rebuttal_reply(label, text)

        if label == "CONFIRM_CONNECT":
            if self.confirm_connect_played:
                return self._unclear_v4()
            self.confirm_connect_played = True
            return self._play_listen("confirm_connect")

        from stt_noise import connect_ask_weak_only

        if (
            self.state == OFFER
            and self._connect_ask_played()
            and not self.confirm_connect_played
            and connect_ask_weak_only(text)
        ):
            self.confirm_connect_played = True
            return self._play_listen("confirm_connect")

        if self.state == CONNECTING:
            return self._connecting_reply(label)

        if label == "DND":
            return self._end(("dnd",), "do_not_call")
        if label == "WRONG_PERSON":
            return self._end(("wrong_person",), "wrong_person")
        if label == "OBJECT":
            return self._end(("goodbye",), "not_interested")
        if label == "NOT_INTERESTED":
            if self.soft_rebuttal and not self.soft_rebuttal_used:
                self.soft_rebuttal_used = True
                self.awaiting_soft_rebuttal = True
                return self._play_listen("soft_rebuttal")
            return self._end(("goodbye",), "not_interested")
        if label == "NO":
            if self.state in (GREET, HOOK) and _bare_permission_no(text):
                return self._busy()
            return self._end(("goodbye",), "not_interested")

        if label == "HOLD":
            return self._hold()

        # Either/or replies must win over hear-check and generic BUSY handlers.
        if self.state == BUSY:
            return self._either_or_reply(label, text, default="callback")
        if self.state == SEND_INFO:
            return self._send_info_reply_v4(label, text)
        if self.last_clip == "human_request":
            return self._human_request_reply(label, text)
        if self.last_clip in EITHER_OR_CLIPS:
            return self._either_or_reply(label, text, default="connect")

        if label == "HEAR_CHECK" or (
            label == "GREETING" and self.state != GREET and self.last_clip not in (None, "greet")
        ):
            return self._hear_v4()

        if label == "BUSY":
            norm = normalise(text)
            if any(
                w in norm
                for w in (
                    "call later",
                    "call back",
                    "callback",
                    "baad mein",
                    "baad me",
                    "baad mein call",
                    "baad me call",
                )
            ):
                return self._end(("callback_ok",), "callback_requested")
            self.state = BUSY
            self.busy_prompts += 1
            return self._play_listen("busy_offer")

        if label in HANDLER_LABEL_TO_CLIP:
            return self._handler_v4(label)

        if self.state == GREET:
            return self._greet_v4(label, text)
        if self.state == HOOK:
            return self._hook_v4(label, text)
        if self.state == PITCH:
            # Pitch clips already chained into offer; treat as offer ask.
            self.state = OFFER
        if self.state == OFFER:
            from stt_noise import connect_ask_direct_handoff

            if self._connect_ask_played() and connect_ask_direct_handoff(text, rule_label=label):
                return self._handoff()
            return self._offer_v4(label, text)
        return self._unclear_v4()

    def _soft_rebuttal_reply(self, label: str, text: str) -> Step:
        self.awaiting_soft_rebuttal = False
        if label in ("YES_EXPLICIT", "YES_WEAK", "INTERESTED", "SEND_INFO") or (
            label == "GREETING" and normalise(text) in SECOND_ASK_YES
        ):
            self.intent = "send_details"
            self.state = SEND_INFO
            return self._play_listen("send_info") if "send_info" not in self.played else self._handoff()
        return self._end(("goodbye",), "not_interested")

    def _greet_v4(self, label: str, text: str) -> Step:
        if label in ("YES_EXPLICIT", "YES_WEAK", "INTERESTED", "GREETING"):
            self.showed_interest = True
            return self._go_hook()
        if label == "UNCLEAR" or label == "MAYBE":
            return self._unclear_v4()
        return self._unclear_v4()

    def _hook_v4(self, label: str, text: str) -> Step:
        from stt_noise import hook_explicit_connect_handoff

        if hook_explicit_connect_handoff(text, rule_label=label):
            return self._handoff()
        if label in ("YES_EXPLICIT", "YES_WEAK", "INTERESTED"):
            self.showed_interest = True
            return self._go_pitch()
        if label == "UNCLEAR" or label == "MAYBE":
            return self._unclear_v4()
        return self._unclear_v4()

    def _go_pitch(self) -> Step:
        """pitch_value + pitch_demo + offer in one Step (existing multi-clip play)."""
        self.state = OFFER
        self.showed_interest = True
        self.asks = 1
        return self._play_many(["pitch_value", "pitch_demo", "offer"])

    def _connect_ask_played(self) -> bool:
        return bool(self.played & CONNECT_ASK_CLIPS)

    def _offer_v4(self, label: str, text: str) -> Step:
        from stt_noise import (
            confirm_path_accepts_llm,
            connect_ask_direct_handoff,
            connect_ask_weak_only,
            is_backchannel,
        )

        # Handoff only after a connect-ask clip has been played (not bare "okay" after about).
        if label == "CONFIRM_CONNECT":
            return self._handle_v4(label, text)
        if label in ("YES_EXPLICIT", "YES_WEAK", "INTERESTED"):
            if is_backchannel(text):
                return self._advance_offer_ladder()
            if self._connect_ask_played():
                if self.confirm_connect_played:
                    if connect_ask_direct_handoff(text, rule_label=label):
                        return self._handoff()
                    if confirm_path_accepts_llm(text, 0.0):
                        return self._handoff()
                    return self._advance_offer_ladder()
                if connect_ask_direct_handoff(text, rule_label=label):
                    return self._handoff()
                return self._handle_v4("CONFIRM_CONNECT", text)
            if label == "YES_WEAK":
                if "hook" not in self.played:
                    self.showed_interest = True
                    return self._go_hook()
                if "offer" not in self.played:
                    self.showed_interest = True
                    return self._go_pitch()
                return self._play_listen("offer")
            if label == "YES_EXPLICIT":
                if "hook" not in self.played:
                    return self._go_hook()
                if "offer" not in self.played:
                    return self._go_pitch()
                return self._handoff()
        # Hesitation / unclear / maybe advances the ladder (does not hang up).
        return self._advance_offer_ladder()

    def _advance_offer_ladder(self) -> Step:
        """Non-yes advances offer -> offer_short -> offer_alt -> offer_final -> goodbye."""
        idx = 0
        for i, name in enumerate(OFFER_LADDER):
            if name in self.played:
                idx = i + 1
        if idx >= len(OFFER_LADDER):
            return self._end(("goodbye",), "not_interested")
        clip = OFFER_LADDER[idx]
        self.asks = idx + 1
        self.state = OFFER
        return self._play_listen(clip)

    def _handler_v4(self, label: str) -> Step:
        clip = HANDLER_LABEL_TO_CLIP[label]
        if label == "WHO" and clip == "about" and "about" in self.played:
            self.handler_count += 1
            self.asked_question = True
            if self.handler_count >= 3:
                return self._advance_offer_ladder()
            return self._play_listen("offer_short")
        self.asked_question = True
        self.showed_interest = True
        if label == "PRICE":
            self.asked_pricing = True
        if label == "TECH":
            self.asked_technology = True
        if label == "SEND_INFO":
            self.intent = "send_details"
            self.state = SEND_INFO
            return self._play_listen("send_info")
        if label == "HUMAN_REQUEST":
            return self._play_listen("human_request")
        self.handler_count += 1
        if self.handler_count > 3:
            self.state = OFFER
            return self._play_listen("offer_alt")
        # Stay in ask state; do not follow with offer_short.
        if self.state in (GREET, HOOK, PITCH):
            self.state = OFFER
        return self._play_listen(clip)

    def _hear_v4(self) -> Step:
        return self._next_bank("hear")

    def _unclear_v4(self) -> Step:
        self.unclear_count += 1
        # Offer/pitch: ladder unchanged (v4 contract).
        if self.state in (OFFER, PITCH):
            return self._advance_offer_ladder()
        if self.state == GREET:
            step = self._next_bank("clarify")
            if step.then == "hangup":
                return step
            if step.clips and self.unclear_count == 1:
                # First unclear at greet: clarify + intro_short when possible.
                if step.clips[-1] != "intro_short":
                    return self._play_many([step.clips[0], "intro_short"])
            return step
        # Hook / other: clarify bank then goodbye on exhaust.
        return self._next_bank("clarify")

    def _human_request_reply(self, label: str, text: str) -> Step:
        if label in ("YES_EXPLICIT", "YES_WEAK", "INTERESTED", "BUSY"):
            return self._end(("callback_ok",), "callback_requested")
        if label in ("NO", "NOT_INTERESTED"):
            return self._end(("goodbye",), "not_interested")
        if label == "SEND_INFO":
            self.intent = "send_details"
            return self._handoff()
        return self._advance_offer_ladder()

    def _send_info_reply_v4(self, label: str, text: str) -> Step:
        if label in ("YES_EXPLICIT", "YES_WEAK", "INTERESTED") or normalise(text) in SECOND_ASK_YES:
            self.intent = "send_details"
            return self._handoff()
        if label in ("NO", "NOT_INTERESTED"):
            return self._end(("goodbye",), "not_interested")
        return self._play_listen("offer_short")

    def _either_or_reply(self, label: str, text: str, *, default: str) -> Step:
        """details -> send_details handoff; callback -> callback_ok; else connect."""
        if label in ("NO", "NOT_INTERESTED"):
            return self._end(("goodbye",), "not_interested")
        if label == "HOLD":
            return self._hold()
        norm = normalise(text)
        wants_details = label == "SEND_INFO" or any(
            w in norm for w in ("email", "mail", "send", "details", "whatsapp", "bhej", "brochure", "info")
        )
        wants_callback = label == "BUSY" or any(
            w in norm
            for w in (
                "call back",
                "callback",
                "call later",
                "later",
                "baad",
                "tomorrow",
                "afternoon",
                "morning",
                "evening",
                "monday",
                "tuesday",
                "wednesday",
                "thursday",
                "friday",
                "saturday",
                "sunday",
            )
        )
        yes = label in ("YES_EXPLICIT", "YES_WEAK", "INTERESTED")
        if wants_details:
            self.intent = "send_details"
            return self._handoff()
        if wants_callback or (yes and default == "callback"):
            return self._end(("callback_ok",), "callback_requested")
        if yes:
            return self._handoff()
        # In busy: do not leave the either/or by advancing the offer ladder.
        if self.state == BUSY:
            if self.busy_prompts >= 2:
                return self._end(("callback_ok",), "callback_requested")
            self.busy_prompts += 1
            return self._play_listen("busy_offer")
        return self._advance_offer_ladder()

    def _router_clip_v4(self, clip_id: str) -> Step:
        """Play a validated line-router clip (never handoff/exit)."""
        from script_meta import ROUTER_FORBIDDEN

        if clip_id in ROUTER_FORBIDDEN or clip_id == "connecting":
            return self._unclear_v4()
        if self.router_plays >= self.line_router_max:
            return self._unclear_v4()
        self.router_plays += 1
        self.unclear_count = 0
        yes = "continue"
        if self.clip_lines and clip_id in self.clip_lines:
            line = self.clip_lines[clip_id]
            yes = line.yes_means or "continue"

        if clip_id in BANKS.get("clarify", ()):
            try:
                idx = list(BANKS["clarify"]).index(clip_id)
            except ValueError:
                return self._unclear_v4()
            self.bank_cursors["clarify"] = idx + 1
            self.last_bank = "clarify"
            self.last_bank_index = idx
            return self._play_listen(clip_id)

        if clip_id in CLIP_TO_HANDLER_LABEL and self.handler_count < 3:
            step = self._handler_v4(CLIP_TO_HANDLER_LABEL[clip_id])
            self._apply_router_yes_means(clip_id, yes)
            return step
        if clip_id in CLIP_TO_HANDLER_LABEL and self.handler_count >= 3:
            return self._advance_offer_ladder()

        if clip_id in OFFER_LADDER:
            idx = OFFER_LADDER.index(clip_id)
            self.asks = idx + 1
            self.state = OFFER
            step = self._play_listen(clip_id)
            self._apply_router_yes_means(clip_id, yes)
            return step

        if clip_id == "busy_offer":
            self.state = BUSY
            self.busy_prompts += 1
            step = self._play_listen("busy_offer")
            self._apply_router_yes_means(clip_id, yes)
            return step

        if clip_id == "intro_short":
            step = self._play_listen("intro_short")
            self._apply_router_yes_means(clip_id, yes)
            return step

        if clip_id == "offer_short":
            step = self._play_listen("offer_short")
            self._apply_router_yes_means(clip_id, yes)
            return step

        if clip_id in self.played:
            return self._unclear_v4()
        step = self._play_listen(clip_id)
        self._apply_router_yes_means(clip_id, yes)
        return step

    def _apply_router_yes_means(self, clip_id: str, yes_means: str) -> None:
        if yes_means == "connect":
            if self.state in (GREET, HOOK, PITCH):
                self.state = OFFER
            self.showed_interest = True
        elif yes_means == "details":
            self.intent = "send_details"
            self.state = SEND_INFO
            self.showed_interest = True
        elif yes_means == "callback":
            if clip_id != "human_request":
                self.state = BUSY
        elif yes_means == "choice":
            if clip_id == "busy_offer":
                self.state = BUSY
            else:
                self.state = OFFER


def _next_offer_ladder_clip(played: set[str]) -> str | None:
    for name in OFFER_LADDER:
        if name not in played:
            return name
    return None


def allowed_clips(
    *,
    script_flow: str,
    state: str,
    played: set[str],
    hear_count: int,
    hold_count: int,
    bank_cursors: dict[str, int],
    handler_count: int,
    clip_lines: dict | None,
) -> list[str]:
    """Legal router clip ids for the current snapshot (v4 only)."""
    from script_meta import ROUTER_FORBIDDEN

    if script_flow != "v4" or not clip_lines:
        return []
    out: list[str] = []

    def meta_ok(name: str) -> bool:
        line = clip_lines.get(name)
        if line is None or not line.router_allowed:
            return False
        if name in ROUTER_FORBIDDEN:
            return False
        if line.kind in ("handoff", "exit"):
            return False
        if line.states and state not in line.states:
            return False
        if name in played:
            return False
        return True

    if handler_count < 3:
        for name in HANDLER_CLIPS:
            if meta_ok(name):
                out.append(name)

    cursor = bank_cursors.get("clarify", 0)
    clarify = BANKS.get("clarify", ())
    if cursor < len(clarify):
        c = clarify[cursor]
        if meta_ok(c):
            out.append(c)

    if state in (GREET, HOOK) and meta_ok("intro_short"):
        out.append("intro_short")

    if state in (OFFER, PITCH, SEND_INFO) and meta_ok("offer_short"):
        out.append("offer_short")

    if state in (OFFER, PITCH):
        nxt = _next_offer_ladder_clip(played)
        if nxt and meta_ok(nxt):
            out.append(nxt)

    if state == BUSY and meta_ok("busy_offer"):
        out.append("busy_offer")

    # De-dupe stable order.
    seen: set[str] = set()
    unique: list[str] = []
    for c in out:
        if c not in seen:
            seen.add(c)
            unique.append(c)
    return unique


def outcome_if_hung_up(flow: CallFlow) -> str:
    if flow.outcome:
        return flow.outcome
    if flow.script_flow == "inbound":
        return "inbound_no_speech"
    return "hung_up_early" if flow.state in (GREET, HOOK, PITCH) else "no_response"


_WEBHOOK = {
    "handoff_to_ai": ("handoff_to_ai", {}),
    "inbound_handled": ("handoff_to_ai", {"call_direction": "inbound"}),
    "inbound_no_speech": ("no_response", {"call_direction": "inbound"}),
    "human_transfer": ("handoff_to_ai", {"call_direction": "inbound", "intent": "human_transfer"}),
    "send_info": ("handoff_to_ai", {"intent": "send_details"}),
    "not_interested": ("not_interested", {}),
    "wrong_person": ("not_interested", {"reason": "wrong_person"}),
    "callback_requested": (
        "callback_requested",
        {"call_summary": "Caller is busy and asked for a later call"},
    ),
    "do_not_call": ("do_not_call", {}),
    "no_clear_answer": ("no_clear_answer", {}),
    "no_response": ("no_response", {}),
    "voicemail": ("no_response", {"reason": "voicemail"}),
    "agent_unavailable": (
        "callback_requested",
        {"call_summary": "Assistant unavailable after transfer"},
    ),
    "hung_up_early": ("hung_up_early", {}),
}


def webhook_outcome(outcome: str) -> tuple[str, dict]:
    return _WEBHOOK.get(outcome, ("no_response", {"raw_outcome": outcome}))
