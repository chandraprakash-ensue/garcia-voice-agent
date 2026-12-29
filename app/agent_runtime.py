"""Per-call configuration for Java-managed outbound ElevenLabs conversations."""

import os
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

ID_PATTERN = r"^[a-zA-Z0-9_-]{1,128}$"


class Runtime(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    provider: Literal["ELEVENLABS"]
    voiceId: str = Field(pattern=ID_PATTERN)
    language: Literal["en", "hi"]
    systemPrompt: str = Field(min_length=1)
    openingMessage: str = Field(min_length=1)


class CallRuntime(Runtime):
    providerAgentId: str = Field(pattern=ID_PATTERN)
    # Older reservations predate the agent name in the runtime snapshot.
    agentName: str = Field(default="your assistant", min_length=1, max_length=150)

    def greeting_variables(self, company_name: str | None) -> dict[str, str]:
        return {
            "agent_name": self.agentName.strip() or "your assistant",
            "company_name": (company_name or "").strip() or "your team",
        }


def require_worker(worker_id: str) -> None:
    if worker_id != os.getenv("VOICE_WORKER_ID"):
        raise HTTPException(403)
    key = os.getenv("ELEVENLABS_API_KEY", "").strip()
    if not key:
        raise HTTPException(503, "ElevenLabs credentials unavailable")


def conversation_id(runtime: CallRuntime | None) -> str:
    if runtime is not None:
        return runtime.providerAgentId
    return os.getenv("ELEVENLABS_AGENT_ID", "").strip()

