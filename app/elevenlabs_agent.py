"""ElevenLabs Conversational AI session.

The phone already speaks 8 kHz. This session sends 16 kHz PCM and plays back
whatever PCM rate the agent metadata announces. It does not talk to Pipecat.
"""

from __future__ import annotations

import asyncio
import base64
import json
from typing import Awaitable, Callable
from urllib.parse import urlencode

import aiohttp
from loguru import logger

AudioCb = Callable[[bytes, int], Awaitable[None]]
TextCb = Callable[[str, str], Awaitable[None]]
DoneCb = Callable[[], Awaitable[None]]


def output_sample_rate(fmt: str) -> int:
    """PCM rate from an ElevenLabs format name. ulaw is 8 kHz. Unknown is 16 kHz."""
    text = (fmt or "").strip().lower()
    if text.startswith("pcm_"):
        rate = text.split("_", 1)[1]
        if rate.isdigit():
            return int(rate)
    if text.startswith("ulaw"):
        return 8000
    return 16000


def is_ulaw(fmt: str) -> bool:
    return (fmt or "").strip().lower().startswith("ulaw")


def server_event(message: dict) -> dict:
    """One normalized event from an ElevenLabs server message."""
    kind = str(message.get("type") or "")
    if kind == "audio" or "audio_event" in message:
        event = message.get("audio_event") or {}
        return {
            "kind": "audio",
            "audio_b64": event.get("audio_base_64") or event.get("audio_base64") or "",
        }
    if kind == "user_transcript" or "user_transcription_event" in message:
        event = message.get("user_transcription_event") or {}
        return {"kind": "user", "text": str(event.get("user_transcript") or "")}
    if kind == "agent_response" or "agent_response_event" in message:
        event = message.get("agent_response_event") or {}
        return {"kind": "agent", "text": str(event.get("agent_response") or "")}
    if kind == "ping" or "ping_event" in message:
        event = message.get("ping_event") or {}
        return {"kind": "ping", "event_id": event.get("event_id")}
    if kind == "interruption" or "interruption_event" in message:
        return {"kind": "interruption"}
    if kind == "conversation_initiation_metadata":
        event = message.get("conversation_initiation_metadata_event") or {}
        return {
            "kind": "ready",
            "output_format": str(event.get("agent_output_audio_format") or ""),
            "input_format": str(event.get("user_input_audio_format") or ""),
            "conversation_id": str(event.get("conversation_id") or ""),
        }
    if kind in ("conversation_ended", "conversation_end"):
        return {"kind": "end"}
    # Built-in end_call arrives as agent_tool_response (ElevenLabs JS SDK ends
    # the session on that). client_tool_call is the older/custom path.
    if kind == "agent_tool_response":
        response = message.get("agent_tool_response") or {}
        if response.get("tool_name") == "end_call":
            return {"kind": "end"}
        return {"kind": "other", "type": kind}
    if kind == "client_tool_call":
        call = message.get("client_tool_call") or {}
        if call.get("tool_name") == "end_call":
            return {
                "kind": "end",
                "tool_call_id": str(call.get("tool_call_id") or ""),
            }
        return {"kind": "other", "type": kind}
    if kind == "error" or "error_event" in message:
        event = message.get("error_event") or message
        return {"kind": "error", "message": str(event.get("message") or event)}
    return {"kind": "other", "type": kind}


def _ulaw_to_pcm(data: bytes) -> bytes:
    import audioop

    return audioop.ulaw2lin(data, 2)


class ElevenLabsSession:
    """One Conversational AI websocket. send_audio takes 16 kHz PCM."""

    def __init__(
        self,
        api_key: str,
        agent_id: str,
        variables: dict,
        on_audio: AudioCb,
        on_transcript: TextCb,
        on_interrupt: Callable[[], Awaitable[None]],
        on_end: DoneCb,
        *,
        timeout_s: float = 15.0,
    ):
        self._api_key = api_key
        self._agent_id = agent_id
        self._variables = {str(key): str(value) for key, value in variables.items()}
        self._on_audio = on_audio
        self._on_transcript = on_transcript
        self._on_interrupt = on_interrupt
        self._on_end = on_end
        self._timeout_s = timeout_s
        self._http: aiohttp.ClientSession | None = None
        self._ws: aiohttp.ClientWebSocketResponse | None = None
        self._reader: asyncio.Task | None = None
        self._opened = asyncio.Event()
        self._output_format = "pcm_16000"
        self._stopping = False
        self._finished = False
        self._ready = False
        self._failed = False
        self._send_lock = asyncio.Lock()

    async def start(self) -> bool:
        url = "wss://api.elevenlabs.io/v1/convai/conversation?" + urlencode(
            {"agent_id": self._agent_id}
        )
        try:
            self._http = aiohttp.ClientSession()
            self._ws = await self._http.ws_connect(
                url,
                headers={"xi-api-key": self._api_key},
                heartbeat=20,
                timeout=self._timeout_s,
            )
            await self._send({
                "type": "conversation_initiation_client_data",
                "dynamic_variables": self._variables,
            })
            self._reader = asyncio.create_task(self._read())
            await asyncio.wait_for(self._opened.wait(), self._timeout_s)
        except Exception:
            logger.exception("ElevenLabs voice agent failed to connect")
            await self.stop()
            return False
        if self._failed or self._ws is None or self._ws.closed:
            logger.error("ElevenLabs voice agent did not stay connected")
            await self.stop()
            return False
        self._ready = True
        logger.info("ElevenLabs voice agent connected")
        return True

    async def send_audio(self, pcm: bytes) -> None:
        if not pcm or self._ws is None or self._ws.closed:
            return
        await self._send({"user_audio_chunk": base64.b64encode(pcm).decode("ascii")})

    async def stop(self) -> None:
        self._stopping = True
        reader = self._reader
        self._reader = None
        if reader is not None and not reader.done() and reader is not asyncio.current_task():
            reader.cancel()
            try:
                await reader
            except (asyncio.CancelledError, Exception):
                pass
        ws = self._ws
        self._ws = None
        if ws is not None and not ws.closed:
            await ws.close()
        http = self._http
        self._http = None
        if http is not None and not http.closed:
            await http.close()

    async def _send(self, payload: dict) -> None:
        ws = self._ws
        if ws is None or ws.closed:
            return
        async with self._send_lock:
            await ws.send_str(json.dumps(payload))

    async def _read(self) -> None:
        ws = self._ws
        if ws is None:
            return
        try:
            async for msg in ws:
                if msg.type != aiohttp.WSMsgType.TEXT:
                    if msg.type in (
                        aiohttp.WSMsgType.CLOSE,
                        aiohttp.WSMsgType.CLOSED,
                        aiohttp.WSMsgType.ERROR,
                    ):
                        logger.warning(
                            "ElevenLabs websocket closed "
                            f"type={getattr(msg.type, 'name', msg.type)} "
                            f"code={msg.data} reason={msg.extra}"
                        )
                        break
                    continue
                try:
                    data = msg.json(loads=json.loads)
                except (TypeError, json.JSONDecodeError):
                    continue
                if isinstance(data, dict):
                    await self._handle(data)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("ElevenLabs voice agent websocket closed")
        finally:
            await self._finish()

    async def _handle(self, message: dict) -> None:
        event = server_event(message)
        kind = event["kind"]
        if kind == "ready":
            self._output_format = event["output_format"] or self._output_format
            logger.info(
                f"ElevenLabs conversation {event['conversation_id']} "
                f"in={event['input_format'] or 'pcm_16000'} "
                f"out={self._output_format}"
            )
            self._opened.set()
        elif kind == "audio":
            raw = base64.b64decode(event["audio_b64"]) if event["audio_b64"] else b""
            if not raw:
                return
            self._opened.set()
            if is_ulaw(self._output_format):
                raw = _ulaw_to_pcm(raw)
            await self._on_audio(raw, output_sample_rate(self._output_format))
        elif kind in ("user", "agent"):
            text = event["text"].strip()
            if text:
                role = "user" if kind == "user" else "assistant"
                await self._on_transcript(role, text)
        elif kind == "ping":
            await self._send({"type": "pong", "event_id": event["event_id"]})
        elif kind == "interruption":
            await self._on_interrupt()
        elif kind == "end":
            tool_call_id = event.get("tool_call_id") or ""
            if tool_call_id:
                # Acknowledge end_call so the agent can close its side cleanly.
                await self._send({
                    "type": "client_tool_result",
                    "tool_call_id": tool_call_id,
                    "result": "Call ended.",
                    "is_error": False,
                })
            logger.info("ElevenLabs voice agent ended the call")
            await self._finish()
        elif kind == "error":
            logger.error(f"ElevenLabs voice agent error: {event['message']}")
            self._failed = True
            self._opened.set()
            await self._finish()
        elif event.get("type"):
            logger.info(f"ElevenLabs voice agent event: {event['type']}")

    async def _finish(self) -> None:
        if self._finished:
            return
        self._finished = True
        try:
            if self._ready and not self._stopping:
                await self._on_end()
        finally:
            if not self._stopping:
                await self.stop()
