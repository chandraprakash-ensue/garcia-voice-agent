"""Discard low-substance STT finals (noise, bleed, fillers) before dialog acts."""

from __future__ import annotations

import os
import re

from classify import classify, normalise

# Bracketed STT noise markers and obvious non-speech.
_NOISE_MARKERS = (
    "[inaudible]",
    "(inaudible)",
    "[noise]",
    "(noise)",
    "[music]",
    "[silence]",
)

_FILLERS = frozenset(
    {
        "um",
        "uh",
        "umm",
        "uhh",
        "hmm",
        "hm",
        "mm",
        "mhm",
        "ah",
        "oh",
        "huh",
        "err",
        "uhhuh",
        "ओ",
        "हम",
        "ह्म",
        "हूँ",
        "हूं",
        "हँ",
    }
)

# Backchannels: never count as rule accept or confirm-path accept (1c).
_BACKCHANNELS = frozenset(
    {
        "hmm",
        "hm",
        "mm",
        "mhm",
        "uh",
        "uhh",
        "uhhuh",
        "uh huh",
        "uh-huh",
        "hoon",
        "hu",
        "हूँ",
        "हूं",
        "हँ",
    }
)

_ONE_WORD_ACCEPT = frozenset(
    {
        "yes",
        "yeah",
        "yep",
        "yup",
        "sure",
        "ok",
        "okay",
        "haan",
        "han",
        "haa",
        "ji",
        "bilkul",
        "theek",
        "thik",
        "chalo",
        "chaliye",
    }
)

_EXTRA_ACCEPT_SUBSTRINGS = (
    "go ahead",
    "please do",
    "yes connect",
    "connect me",
    "haan karo",
    "theek hai",
    "thik hai",
    "lets do it",
    "let's do it",
    "please connect",
)

# Direct handoff at connect-ask (before confirm_connect).
_CONNECT_ACTION_SUBSTRINGS = (
    "connect",
    "proceed",
    "go ahead",
    "transfer",
    "talk to",
    "put me through",
    "please do",
    "yes connect",
    "connect me",
    "please connect",
    "haan karo",
    "haan ji connect",
    "kar do",
    "kardo",
    "sure connect",
    "yes please",
    "please proceed",
)

_DIRECT_CONNECT_HANDOFF_SUBSTRINGS = _CONNECT_ACTION_SUBSTRINGS

_CONNECT_ASK_WEAK_EXACT = frozenset(
    {
        "ji",
        "ok",
        "okay",
        "okay okay",
        "ok ok",
        "chalo",
        "chaliye",
        "haan haan",
        "han han",
        "yep",
        "yeah",
    }
)

_CONNECT_ASK_WEAK_ONE_WORD = frozenset(
    {"ji", "ok", "okay", "chalo", "chaliye", "yep", "yeah", "haan", "han"}
)

_CONNECT_ASK_DIRECT_ONE_WORD = frozenset({"yes", "sure", "bilkul"})

# Phone-line STT often emits the wrong script for noise or for Hindi said on an
# English-only model: Oriya, Bengali, Telugu, Gurmukhi, Gujarati, Tamil,
# Kannada, Malayalam, and Arabic/Urdu. Devanagari is real Hindi and stays.
_PHANTOM_SCRIPTS = re.compile(
    "["
    "\u0980-\u09ff"  # Bengali
    "\u0a00-\u0a7f"  # Gurmukhi
    "\u0a80-\u0aff"  # Gujarati
    "\u0b00-\u0b7f"  # Oriya
    "\u0b80-\u0bff"  # Tamil
    "\u0c00-\u0c7f"  # Telugu
    "\u0c80-\u0cff"  # Kannada
    "\u0d00-\u0d7f"  # Malayalam
    "\u0600-\u06ff"  # Arabic
    "\u0750-\u077f"
    "\ufb50-\ufdff"
    "\ufe70-\ufeff"
    "]"
)

# Letters outside Latin + Devanagari are often misheard noise on phone lines.
_NON_SPEECH_CHARS = re.compile(r"[^\w\s\u0900-\u097f]", re.UNICODE)

STT_GATE_MODE = (os.getenv("STT_GATE_MODE", "enforce") or "enforce").strip().lower()


def stt_gate_discard_reason(text: str) -> str | None:
    """Early discard before dialog (noise/bleed). None when transcript may act on flow."""
    if not (text or "").strip():
        return "empty"
    # Wrong-script hallucinations must not reach the intent model. A short
    # Arabic or Gurmukhi burst has been labeled as a real answer.
    if _PHANTOM_SCRIPTS.search(text or ""):
        return "phantom_script"
    if is_noise_transcript(text) and classify(text) == "UNCLEAR":
        if _PHANTOM_SCRIPTS.search(text or ""):
            return "phantom_script"
        if is_backchannel(text):
            return "backchannel"
        return "noise_transcript"
    return None


def stt_gate_log_message(action: str, reason: str, *, context: str = "accept") -> str:
    """Stable call_log message for stt_gate / gate_would_drop events."""
    return f"context={context} action={action} reason={reason} mode={STT_GATE_MODE}"


def router_accept_allowed(text: str, confidence: float) -> tuple[bool, str]:
    """Same policy as intent LLM ACCEPT on UNCLEAR (line router uses this too)."""
    if llm_accept_allowed(text, confidence):
        return True, "allow"
    _action, reason = evaluate_accept_heuristic(text, confidence=confidence)
    return False, reason


def is_backchannel(text: str) -> bool:
    norm = normalise(text or "")
    if not norm:
        return False
    if norm in _BACKCHANNELS:
        return True
    words = norm.split()
    return len(words) == 1 and words[0] in _BACKCHANNELS


def discard_stt_noise(text: str) -> bool:
    """True when a final transcript should be logged and ignored (no barge / no flow)."""
    return stt_gate_discard_reason(text) is not None


def is_noise_transcript(text: str) -> bool:
    """True when the STT line should not drive flow (background / bleed / filler)."""
    raw = (text or "").strip()
    if not raw:
        return True
    if is_backchannel(raw):
        return True
    if _PHANTOM_SCRIPTS.search(raw):
        return True
    low = raw.lower()
    if any(m in low for m in _NOISE_MARKERS):
        return True
    norm = normalise(raw)
    if not norm:
        return True
    # Punctuation-only or digit-only.
    if not any(c.isalpha() for c in norm):
        return True
    words = norm.split()
    if not words:
        return True
    if len(words) <= 2 and all(w in _FILLERS for w in words):
        return True
    # Single very short token that is not a dialog cue.
    if len(words) == 1 and len(words[0]) <= 2:
        if classify(raw) == "UNCLEAR":
            return True
    # Mostly symbols after normalise (STT garbage).
    cleaned = _NON_SPEECH_CHARS.sub("", norm)
    if len(cleaned) < max(2, len(norm) // 3):
        return True
    return False


def connect_ask_weak_only(text: str) -> bool:
    """Weak brush-off accepts at connect-ask: confirm_connect, not direct handoff."""
    norm = normalise(text or "")
    if not norm:
        return False
    if any(w in norm for w in ("bye", "not now", "later")) and norm not in _CONNECT_ASK_WEAK_EXACT:
        return False
    if norm in _CONNECT_ASK_WEAK_EXACT:
        return True
    words = norm.split()
    if len(words) == 1 and words[0] in _CONNECT_ASK_WEAK_ONE_WORD:
        return True
    if len(words) == 2 and words[0] == words[1] and words[0] in ("ok", "okay", "haan", "han"):
        return True
    return False


def _connect_handoff_negated(norm: str) -> bool:
    """Caller refuses or defers connect — do not treat as handoff intent."""
    if not norm:
        return False
    if "don't connect" in norm or "dont connect" in norm or "do not connect" in norm:
        return True
    if "connect mat" in norm or "mat karo connect" in norm or "mat connect" in norm:
        return True
    if "mat karo" in norm and "connect" in norm:
        return True
    if "before you connect" in norm:
        return True
    if "connect" in norm and any(w in norm for w in ("not now", "later")):
        return True
    if "connect" in norm and "not" in norm and "now" in norm:
        return True
    return False


def _connect_action_cue(norm: str) -> bool:
    if _connect_handoff_negated(norm):
        return False
    if not any(sub in norm for sub in _CONNECT_ACTION_SUBSTRINGS):
        return False
    # Bare "connect" as the only token is not enough; need proceed / please / yes context.
    words = norm.split()
    if len(words) == 1 and words[0] == "connect":
        return False
    if "proceed" in norm or "go ahead" in norm or "please" in norm:
        return True
    if any(w in norm for w in ("connect me", "talk to", "put me through", "transfer", "karo", "kar do")):
        return True
    return len(words) >= 2


def hook_explicit_connect_handoff(text: str, *, rule_label: str = "") -> bool:
    """At hook: handoff only when transcript has an explicit connect action (not bare sure/haan)."""
    if connect_ask_weak_only(text):
        return False
    norm = normalise(text or "")
    if any(w in norm for w in ("bye", "not now", "later")) and "connect" not in norm:
        return False
    if _connect_handoff_negated(norm):
        return False
    return _connect_action_cue(norm)


def connect_ask_direct_handoff(text: str, *, rule_label: str = "") -> bool:
    """Explicit connect intent at connect-ask (action word), not bare weak ack."""
    if is_backchannel(text):
        return False
    if connect_ask_weak_only(text):
        return False
    norm = normalise(text or "")
    if not norm:
        return False
    if any(w in norm for w in ("bye", "not now", "later")) and "connect" not in norm:
        return False
    if _connect_handoff_negated(norm):
        return False
    if _connect_action_cue(norm):
        return True
    words = norm.split()
    if len(words) == 1 and words[0] in _CONNECT_ASK_DIRECT_ONE_WORD:
        return True
    if rule_label == "YES_EXPLICIT" and len(words) >= 2 and not any(
        w in norm for w in ("bye", "not now", "later", "no")
    ):
        if _connect_handoff_negated(norm):
            return False
        return _connect_action_cue(norm) or words[0] in _CONNECT_ASK_DIRECT_ONE_WORD
    return False


def has_rule_accept_cue(text: str) -> bool:
    """Rules see an affirmative / interest label (not LLM-only ACCEPT)."""
    if is_backchannel(text):
        return False
    norm = normalise(text or "")
    if any(w in norm for w in ("bye", "not now", "later")):
        return False
    label = classify(text)
    if label in ("YES_EXPLICIT", "YES_WEAK", "INTERESTED"):
        return True
    if any(sub in norm for sub in _EXTRA_ACCEPT_SUBSTRINGS):
        return True
    words = norm.split()
    if len(words) == 1 and words[0] in _ONE_WORD_ACCEPT and words[0] not in _BACKCHANNELS:
        return True
    return False


def script_ratio_ok(text: str) -> bool:
    """True when transcript is mostly Latin or Devanagari (not phantom scripts)."""
    if _PHANTOM_SCRIPTS.search(text or ""):
        return False
    norm = normalise(text or "")
    if not norm:
        return False
    ok_chars = sum(
        1 for c in norm if c.isascii() or "\u0900" <= c <= "\u097f" or c.isspace()
    )
    return ok_chars >= max(1, int(len(norm) * 0.7))


def evaluate_accept_heuristic(text: str, *, confidence: float = 0.0) -> tuple[str, str]:
    """Shadow 1c heuristic: ('allow'|'confirm'|'drop', reason_code)."""
    if is_backchannel(text):
        return "drop", "backchannel"
    if is_noise_transcript(text):
        return "drop", "noise_transcript"
    if has_rule_accept_cue(text):
        return "allow", "rule_cue"
    norm = normalise(text or "")
    words = norm.split()
    if len(words) >= 2 and script_ratio_ok(text):
        return "confirm", "multi_token"
    if len(words) == 1 and words[0] in _ONE_WORD_ACCEPT:
        return "confirm", "one_word_lexicon"
    if len(words) == 1 and len(words[0]) <= 4:
        return "drop", "short_single"
    if not script_ratio_ok(text):
        return "drop", "phantom_script_ratio"
    return "drop", "no_cue"


def confirm_path_accepts_llm(text: str, confidence: float) -> bool:
    """After confirm_connect: second LLM-only ACCEPT may hand off if 1c passes."""
    action, _ = evaluate_accept_heuristic(text, confidence=confidence)
    return action in ("allow", "confirm") and not is_backchannel(text)


def llm_accept_allowed(text: str, confidence: float) -> bool:
    """LLM ACCEPT may override UNCLEAR only with rule cues or 1c confirm path."""
    if stt_gate_discard_reason(text) is not None:
        return False
    if is_noise_transcript(text):
        return False
    if _PHANTOM_SCRIPTS.search(text or ""):
        return False
    if not script_ratio_ok(text):
        return False
    if has_rule_accept_cue(text):
        return True
    action, reason = evaluate_accept_heuristic(text, confidence=confidence)
    if STT_GATE_MODE == "enforce" and action == "drop":
        return False
    if action == "confirm":
        return confidence >= 0.92
    norm = normalise(text or "")
    words = norm.split()
    if len(words) == 1 and len(words[0]) <= 4:
        return False
    return confidence >= 0.92