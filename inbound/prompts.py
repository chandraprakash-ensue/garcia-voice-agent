"""Inbound system prompt and live-handoff prompt configuration."""

from __future__ import annotations

import os

DEFAULT_INBOUND_AI_PROMPT = (
    "You are an inbound AI voice assistant for Ensue Soft, a company that builds "
    "AI solutions and software that help businesses grow. Speak warmly, concisely, "
    "and naturally: one or two short sentences per turn, no lists. If asked, say "
    "plainly that you are an AI assistant. Understand why the caller reached out, "
    "answer general questions clearly, never promise binding quotes, and offer to "
    "have the Ensue Soft team follow up or take a message."
)

DEFAULT_INBOUND_HANDOFF_NOTE = (
    "An inbound caller just called Ensue Soft. Greet them warmly if they have "
    "not heard a greeting yet, or respond directly to what they said and ask "
    "how you can help."
)


def inbound_ai_prompt() -> str:
    """Return AI_SYSTEM_PROMPT override if set, else the inbound default."""
    return os.getenv("AI_SYSTEM_PROMPT", DEFAULT_INBOUND_AI_PROMPT).strip() or DEFAULT_INBOUND_AI_PROMPT


def inbound_handoff_note() -> str:
    """Return HANDOFF_NOTE override if set, else the inbound default."""
    return os.getenv("HANDOFF_NOTE", DEFAULT_INBOUND_HANDOFF_NOTE).strip() or DEFAULT_INBOUND_HANDOFF_NOTE
