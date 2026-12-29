import clockfix  # noqa: F401  (must be first: makes time.time() immune to clock jumps)

import asyncio
import base64
import json
import os
import sys
import time
from pathlib import Path

import aiohttp
from dotenv import load_dotenv
from loguru import logger
from pipecat.audio.resamplers.soxr_stream_resampler import SOXRStreamAudioResampler
from datetime import datetime, timezone

from pipecat.frames.frames import (
    EndFrame,
    InputAudioRawFrame,
    InterruptionFrame,
    OutputAudioRawFrame,
    LLMRunFrame,
    TranscriptionFrame,
    TTSAudioRawFrame,
    TTSStartedFrame,
    TTSStoppedFrame,
    TTSTextFrame,
)
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.runner import PipelineRunner
from pipecat.pipeline.task import PipelineParams, PipelineTask
from pipecat.audio.vad.silero import SileroVADAnalyzer
from pipecat.audio.vad.vad_analyzer import VADParams
from pipecat.processors.audio.vad_processor import VADProcessor
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.aggregators.llm_response_universal import (
    LLMContextAggregatorPair,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.runner.types import RunnerArguments
from pipecat.runner.utils import create_transport
from pipecat.serializers.protobuf import ProtobufFrameSerializer
from pipecat.transports.base_transport import TransportParams
from pipecat.transports.smallwebrtc.transport import SmallWebRTCClient
from pipecat.transports.websocket.fastapi import FastAPIWebsocketParams

from call_log import CallLog, note_process
from java_api import java_mode
from call_teardown import teardown_live_agent
from call_recorder import CallRecorder
from call_timing import CloseReason, ConnectClock
from recording_store import (
    development_mode,
    object_key,
    remember_phone,
    schedule_upload,
    storage_settings,
    upload_finished_call,
)
from clip_set import clip_names_for_flow, load_clip_set
from clip_wire import ClipWire
from paths import AUDIO, RECORDINGS, SCRIPT_LINES, TTS_CACHE
from twilio_clock import install as install_twilio_clock
from twilio_recording import link_pending, recording_start_for
from flow import outcome_if_hung_up, webhook_outcome
from script import ScriptedIntro
from sarvam_audio import SarvamAudioMeter
from send_schedule import SendSchedule, parse_lead_ms
from send_timing import SendTiming

# Do not override vars Docker Compose already set (especially recording mode).
_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))
load_dotenv(_REPO_ROOT / ".env", override=False)
install_twilio_clock()

# After the dashboard agent stops talking, hang up if the caller says nothing
# for this long. This covers a dashboard flow that never sends its end event.
CALLER_SILENCE_SECONDS = float(os.getenv("CALLER_SILENCE_SECONDS", "8"))
# Quiet time after a clip has finished playing, before the re-ask. The same
# wait is used for each rung: re-ask, "can you hear me", then goodbye.
SILENCE_REPROMPT_SECS = float(os.getenv("SILENCE_REPROMPT_SECS", "7"))

# Call language at the start. "en" or "hi"; a Hindi reply switches the call
# unless LANGUAGE_LOCK holds it. "en" is the default until Hindi is in use.
DEFAULT_LANGUAGE = os.getenv("DEFAULT_LANGUAGE", "en").strip().lower()
if DEFAULT_LANGUAGE not in ("en", "hi"):
    raise RuntimeError("DEFAULT_LANGUAGE must be en or hi.")
LANGUAGE_LOCK = os.getenv("LANGUAGE_LOCK", "en").strip().lower()
if LANGUAGE_LOCK not in ("en", "hi", "off"):
    raise RuntimeError("LANGUAGE_LOCK must be en, hi, or off.")
# Dev only. Lets the agent start with English clips while Hindi is not recorded.
ALLOW_MISSING_HI = os.getenv("ALLOW_MISSING_HI", "false").strip().lower() in ("1", "true", "yes")
# legacy: each 20 ms clip chunk is timed from the previous send, so sleep
# overshoot accumulates. monotonic: one fixed schedule per clip.
CLIP_PACING = os.getenv("CLIP_PACING", "legacy").strip().lower()
if CLIP_PACING not in ("legacy", "monotonic"):
    raise RuntimeError("CLIP_PACING must be legacy or monotonic.")
# One head start per clip, then exactly 1x. 0 is off. Above 200 ms is rejected.
TWILIO_SEND_LEAD_S = parse_lead_ms(os.getenv("TWILIO_SEND_LEAD_MS")) / 1000.0
# Buffer this many ms at the start of each live agent utterance before pushing to
# Twilio, so jitter/sub-realtime streaming from Sarvam does not drain the lead.
AGENT_UTTERANCE_PREBUFFER_MS = float(
    os.getenv("AGENT_UTTERANCE_PREBUFFER_MS", "160") or 160
)
if not 0.0 <= AGENT_UTTERANCE_PREBUFFER_MS <= 500.0:
    raise RuntimeError("AGENT_UTTERANCE_PREBUFFER_MS must be between 0 and 500.")
# Speech must last this long before it stops a phone clip. 0 stops on the
# first VAD start, as before.
BARGE_IN_MIN_SPEECH_SECS = float(os.getenv("BARGE_IN_MIN_SPEECH_SECS", "0.15") or 0.15)
# How long Silero must hear speech before it emits "user started speaking".
# Lower = snappier barge-in; too low cuts on coughs. 0.08–0.10 is the range.
VAD_START_SECS = float(os.getenv("VAD_START_SECS", "0.10") or 0.10)
if not 0.05 <= VAD_START_SECS <= 0.5:
    raise RuntimeError("VAD_START_SECS must be between 0.05 and 0.5.")
VAD_CONFIDENCE = float(os.getenv("VAD_CONFIDENCE", "0.75") or 0.75)
VAD_MIN_VOLUME = float(os.getenv("VAD_MIN_VOLUME", "0.65") or 0.65)
VAD_STOP_SECS = float(os.getenv("VAD_STOP_SECS", "0.35") or 0.35)
if not 0.3 <= VAD_CONFIDENCE <= 0.95:
    raise RuntimeError("VAD_CONFIDENCE must be between 0.3 and 0.95.")
if not 0.3 <= VAD_MIN_VOLUME <= 1.0:
    raise RuntimeError("VAD_MIN_VOLUME must be between 0.3 and 1.0.")
if not 0.2 <= VAD_STOP_SECS <= 1.0:
    raise RuntimeError("VAD_STOP_SECS must be between 0.2 and 1.0.")
# false: connect to Sarvam after the connecting clip, as before. true: start
# connecting when the transfer question begins and hold the agent's audio
# until the caller has said yes.
SARVAM_PRECONNECT = os.getenv("SARVAM_PRECONNECT", "false").strip().lower() in ("1", "true", "yes", "on")
# How long start_agent waits for the websocket. The last measured call took
# about 13 s; 8 is enough once preconnect overlaps that wait with the question.
SARVAM_CONNECT_TIMEOUT_SECS = float(os.getenv("SARVAM_CONNECT_TIMEOUT_SECS", "15") or 15)
# off: rules only. shadow: call Sarvam on UNCLEAR in the background and log.
# on: await Sarvam and use the label when confidence clears the per-label floor.
INTENT_LLM = os.getenv("INTENT_LLM", "shadow").strip().lower()
if INTENT_LLM not in ("off", "shadow", "on"):
    raise RuntimeError("INTENT_LLM must be off, shadow, or on.")
LINE_ROUTER = os.getenv("LINE_ROUTER", "off").strip().lower()
if LINE_ROUTER not in ("off", "shadow", "on"):
    raise RuntimeError("LINE_ROUTER must be off, shadow, or on.")
LINE_ROUTER_MAX = int(os.getenv("LINE_ROUTER_MAX", "4") or 4)
if LINE_ROUTER_MAX < 0:
    raise RuntimeError("LINE_ROUTER_MAX must be >= 0.")
CALL_DIRECTION = os.getenv("CALL_DIRECTION", "outbound").strip().lower()
if CALL_DIRECTION not in ("outbound", "inbound"):
    raise RuntimeError("CALL_DIRECTION must be outbound or inbound.")

if CALL_DIRECTION == "inbound":
    from inbound.config import load_inbound_settings

    _INBOUND = load_inbound_settings()
    INBOUND_FALLBACK_NUMBER = _INBOUND.fallback_number
    PLAY_RECORDINGS = _INBOUND.play_recordings
else:
    INBOUND_FALLBACK_NUMBER = ""
    # true: play the recorded opening, then the voice agent. false: the voice
    # agent speaks as soon as the caller connects. No greet, hook, or offer clip.
    _PLAY_RAW = os.getenv("PLAY_RECORDINGS", "true").strip().lower() or "true"
    if _PLAY_RAW in ("1", "true", "yes", "on"):
        PLAY_RECORDINGS = True
    elif _PLAY_RAW in ("0", "false", "no", "off"):
        PLAY_RECORDINGS = False
    else:
        raise RuntimeError("PLAY_RECORDINGS must be true or false.")
VOICE_PROVIDER = os.getenv("VOICE_PROVIDER", "groq").strip().lower()
if VOICE_PROVIDER not in ("groq", "sarvam", "elevenlabs"):
    raise RuntimeError("VOICE_PROVIDER must be groq, sarvam, or elevenlabs.")
# Clips that always play in full. connecting is the AI disclosure.
UNINTERRUPTIBLE_CLIPS = frozenset(
    name.strip()
    for name in os.getenv("UNINTERRUPTIBLE_CLIPS", "connecting").split(",")
    if name.strip()
)


# buffered: on a Twilio call each clip is sent to Twilio whole, as u-law, and
# Twilio plays it at real time. Nothing in this process paces the audio, so a
# busy event loop or a slow tunnel cannot put a gap inside a word.
# paced: the old way, one 20 ms packet per 20 ms from here. Only for
# comparing; it breaks up whenever a packet is late.
CLIP_DELIVERY = os.getenv("CLIP_DELIVERY", "buffered").strip().lower()
if CLIP_DELIVERY not in ("buffered", "paced"):
    raise RuntimeError("CLIP_DELIVERY must be buffered or paced.")
# recorded: WAV files under audio/. tts: synthesize English lines from script/lines.json.
SCRIPT_VOICE = os.getenv("SCRIPT_VOICE", "recorded").strip().lower()
if SCRIPT_VOICE not in ("recorded", "tts"):
    raise RuntimeError("SCRIPT_VOICE must be recorded or tts.")
# v3: production dialog + 17 WAVs. v4: sales scenario; inbound: welcome + hold/fallback.
_DEFAULT_FLOW = "inbound" if CALL_DIRECTION == "inbound" else "v3"
SCRIPT_FLOW = os.getenv("SCRIPT_FLOW", _DEFAULT_FLOW).strip().lower() or _DEFAULT_FLOW
if SCRIPT_FLOW not in ("v3", "v4", "inbound"):
    raise RuntimeError("SCRIPT_FLOW must be v3, v4, or inbound.")
# Optional soft rebuttal on first NOT_INTERESTED (v4 only). Default off.
SCRIPT_SOFT_REBUTTAL = os.getenv("SCRIPT_SOFT_REBUTTAL", "off").strip().lower() in (
    "1",
    "true",
    "yes",
    "on",
)
# Max seconds to wait for agent after connecting clip (v4 / inbound handoff wait).
_DEFAULT_HANDOFF_WAIT = "20" if CALL_DIRECTION == "inbound" else "15"
HANDOFF_MAX_WAIT_S = float(os.getenv("HANDOFF_MAX_WAIT_S", _DEFAULT_HANDOFF_WAIT) or _DEFAULT_HANDOFF_WAIT)
if not 5.0 <= HANDOFF_MAX_WAIT_S <= 120.0:
    raise RuntimeError("HANDOFF_MAX_WAIT_S must be between 5 and 120.")


STT_LANGUAGE = os.getenv("STT_LANGUAGE", "").strip()  # unset = Sarvam auto-detect (not wired in tranche 1)
# Every clip is loaded here, at import. A missing file / failed synth stops
# the container before it takes a call.
AUDIO_DIR = AUDIO
_ACTIVE_CLIPS = clip_names_for_flow(SCRIPT_FLOW)
if not PLAY_RECORDINGS and CALL_DIRECTION == "inbound":
    from inbound.startup import load_inbound_clips

    CLIPS = load_inbound_clips(
        script_voice=SCRIPT_VOICE,
        script_flow=SCRIPT_FLOW,
        script_lines_path=SCRIPT_LINES,
        tts_cache_dir=TTS_CACHE,
        audio_dir=AUDIO_DIR,
        allow_missing_hi=ALLOW_MISSING_HI,
        names=_ACTIVE_CLIPS,
    )
elif SCRIPT_VOICE == "tts":
    from tts_clip_set import build_tts_clip_set_sync

    from speech_config import script_tts_provider

    logger.info(f"script voice=tts flow={SCRIPT_FLOW} tts={script_tts_provider()}")
    CLIPS = build_tts_clip_set_sync(
        SCRIPT_LINES, TTS_CACHE, script_flow=SCRIPT_FLOW, names=_ACTIVE_CLIPS
    )
    if SCRIPT_FLOW == "v4":
        from script_meta import validate_v4_router_metadata
        from script_voice import load_script_lines

        validate_v4_router_metadata(
            load_script_lines(SCRIPT_LINES, script_flow=SCRIPT_FLOW)
        )
else:
    allow_missing_en = frozenset()
    tts_fill: tuple[str, ...] = ()
    if SCRIPT_FLOW == "v4":
        # Production WAVs are v3-only. v4 recorded requires every new clip on disk.
        missing_v4 = [
            name
            for name in _ACTIVE_CLIPS
            if not (AUDIO_DIR / "en" / f"{name}.wav").is_file()
        ]
        if SCRIPT_FLOW == "v4":
            from script_meta import validate_v4_router_metadata
            from script_voice import load_script_lines

            validate_v4_router_metadata(
                load_script_lines(SCRIPT_LINES, script_flow=SCRIPT_FLOW)
            )
        if missing_v4 == ["confirm_connect"]:
            allow_missing_en = frozenset({"confirm_connect"})
            tts_fill = ("confirm_connect",)
            logger.warning(
                "confirm_connect.wav missing under audio/en; "
                "will synthesize it with SCRIPT_TTS_PROVIDER at startup"
            )
        elif missing_v4:
            raise RuntimeError(
                "SCRIPT_FLOW=v4 with SCRIPT_VOICE=recorded needs a WAV for every "
                "v4 clip (or set SCRIPT_VOICE=tts). Missing under audio/en/: "
                + ", ".join(missing_v4)
            )
    CLIPS = load_clip_set(
        AUDIO_DIR,
        allow_missing_hi=ALLOW_MISSING_HI,
        names=_ACTIVE_CLIPS,
        allow_missing_en=allow_missing_en if SCRIPT_VOICE == "recorded" else frozenset(),
    )
    if SCRIPT_VOICE == "recorded" and SCRIPT_FLOW == "v4" and tts_fill:
        from tts_clip_set import fill_clip_set_tts_clips_sync

        try:
            fill_clip_set_tts_clips_sync(
                CLIPS, SCRIPT_LINES, TTS_CACHE, tts_fill, script_flow=SCRIPT_FLOW
            )
            logger.info(f"TTS startup fallback filled: {', '.join(tts_fill)}")
            pcm = CLIPS.get("confirm_connect", "en")
            if pcm is not None:
                from clip_set import SAMPLE_RATE, SAMPLE_WIDTH

                dur = len(pcm) / (SAMPLE_RATE * SAMPLE_WIDTH)
                logger.info(f"confirm_connect TTS duration_s={dur:.2f}")
        except RuntimeError as exc:
            logger.warning(f"startup_clip_unavailable confirm_connect: {exc}")
    # u-law for Twilio is made now, once, so no call pays for it.
    CLIPS.prepare_ulaw()
    logger.info(f"script voice=recorded flow={SCRIPT_FLOW}")
    if CLIPS.missing_hi:
        logger.warning(
            "ALLOW_MISSING_HI is on: Hindi clips fall back to English for "
            + ", ".join(CLIPS.missing_hi)
        )


async def _queue_webrtc_audio(self, frame) -> bool:
    """Queue one chunk and wait out its duration, without waiting on the track.

    The track's future only finishes when the browser has played the bytes.
    Waiting on that future hits the 10s write limit and then every later
    sentence is silent. Returning immediately ends the speaking state in about
    a second, so the playground keeps the words and drops the voice. Sleeping
    for the chunk length keeps the sentence in real time.
    """
    track = self._audio_output_track
    if not (self._can_send() and track):
        return False
    audio = frame.audio
    chunk = getattr(track, "_bytes_per_10ms", 0)
    if chunk and len(audio) % chunk:
        audio += bytes(chunk - (len(audio) % chunk))
    track.add_audio_bytes(audio)
    rate = track._sample_rate or 24000
    await asyncio.sleep(len(audio) / (rate * 2))
    return True


SmallWebRTCClient.write_audio_frame = _queue_webrtc_audio

# What the AI agent is. Edit freely; keep the "admit it's an AI" line.
_OUTBOUND_AI_PROMPT = (
    "You are an AI voice assistant for Ensue Soft, a company that builds AI "
    "solutions that help businesses increase sales. You are speaking on a phone "
    "call. Be warm, brief and conversational: one or two short sentences per "
    "turn, no lists. If asked, say plainly that you are an AI assistant. "
    "Never promise specific results or prices. Your goal is to understand the "
    "caller's business and, if they are interested, offer to have the Ensue "
    "Soft team follow up. If they want to stop, thank them politely and end."
)
# Added as a system message at the moment the recorded part hands over.
_OUTBOUND_HANDOFF_NOTE = (
    "The caller just heard a recorded message from garcia at Ensue Soft saying "
    "an AI agent would take over, and they agreed. Introduce yourself in one "
    "short sentence as Ensue Soft's AI assistant, then ask what kind of "
    "business they run."
)

if CALL_DIRECTION == "inbound":
    from inbound.prompts import inbound_ai_prompt, inbound_handoff_note

    AI_SYSTEM_PROMPT = inbound_ai_prompt()
    HANDOFF_NOTE = inbound_handoff_note()
else:
    AI_SYSTEM_PROMPT = os.getenv("AI_SYSTEM_PROMPT", _OUTBOUND_AI_PROMPT).strip() or _OUTBOUND_AI_PROMPT
    HANDOFF_NOTE = os.getenv("HANDOFF_NOTE", _OUTBOUND_HANDOFF_NOTE).strip() or _OUTBOUND_HANDOFF_NOTE


def _require_key(name: str) -> str:
    key = os.getenv(name, "").strip()
    if not key:
        raise RuntimeError(f"{name} is missing. Add it to .env and restart the container.")
    return key


_SILERO_MODEL = None


def make_silero(params):
    """One Silero model for the process. A call only gets a fresh analyzer state."""
    global _SILERO_MODEL
    from pipecat.audio.vad.vad_analyzer import VADAnalyzer

    if _SILERO_MODEL is None:
        loaded = SileroVADAnalyzer(sample_rate=8000, params=params)
        _SILERO_MODEL = loaded._model
        return loaded
    analyzer = SileroVADAnalyzer.__new__(SileroVADAnalyzer)
    VADAnalyzer.__init__(analyzer, sample_rate=8000, params=params)
    analyzer._model = _SILERO_MODEL
    analyzer._windows_since_reset = 0
    analyzer._low_confidence_windows = 0
    return analyzer


def _preload_models() -> None:
    """Pay for the VAD model and STT imports at process start, not on the first call."""
    started = time.perf_counter()
    make_silero(VADParams())
    vad_ms = (time.perf_counter() - started) * 1000
    note_process("silero_vad_ms", vad_ms)
    logger.info(f"Startup: Silero VAD loaded in {vad_ms:.0f} ms")
    started = time.perf_counter()
    import pipecat.services.groq.stt  # noqa: F401
    import pipecat.services.sarvam.stt  # noqa: F401

    stt_ms = (time.perf_counter() - started) * 1000
    note_process("stt_import_ms", stt_ms)
    logger.info(f"Startup: STT modules imported in {stt_ms:.0f} ms")


def _background_sarvam_stt(api_key: str, settings, clock: ConnectClock):
    """Sarvam STT that connects after the pipeline is up and keeps early audio.

    The stock service awaits its websocket inside setup(), and the pipeline
    does not become ready until setup() returns. That held the first intro
    chunk for the whole connect. Caller audio that arrives early is kept and
    sent when the socket opens.
    """
    from pipecat.services.sarvam.stt import SarvamSTTService

    class BackgroundSarvamSTT(SarvamSTTService):
        def __init__(self, **kwargs):
            super().__init__(**kwargs)
            self._early_audio = bytearray()
            self._hold_audio = True

        async def setup(self, setup):
            await super(SarvamSTTService, self).setup(setup)
            self.create_task(self._connect_background(), name="sarvam_stt_connect")

        async def _connect_background(self):
            await self._connect()
            clock.mark("STT connected (background)")
            pending = bytes(self._early_audio)
            self._early_audio = bytearray()
            self._hold_audio = False
            if pending and self._socket_client:
                async for _frame in SarvamSTTService.run_stt(self, pending):
                    pass

        async def run_stt(self, audio: bytes):
            if self._hold_audio and not getattr(self, "_socket_client", None):
                self._early_audio.extend(audio)
                cap = 8000 * 2 * 30
                if len(self._early_audio) > cap:
                    del self._early_audio[: len(self._early_audio) - cap]
                yield None
                return
            async for frame in super().run_stt(audio):
                yield frame

    return BackgroundSarvamSTT(
        api_key=api_key,
        settings=settings,
        mode="transcribe",
    )


def _sarvam_stt(api_key: str, clock: ConnectClock | None):
    from pipecat.services.sarvam.stt import SarvamSTTService

    settings = SarvamSTTService.Settings(model="saaras:v4")
    if clock is None:
        return SarvamSTTService(api_key=api_key, settings=settings, mode="transcribe")
    return _background_sarvam_stt(api_key, settings, clock)


def _groq_stt():
    from pipecat.services.groq.stt import GroqSTTService

    groq_key = os.getenv("GROQ_API_KEY", "").strip()
    if not groq_key:
        raise RuntimeError("SCRIPT_STT_PROVIDER=groq requires GROQ_API_KEY")
    return GroqSTTService(
        api_key=groq_key,
        settings=GroqSTTService.Settings(model="whisper-large-v3-turbo"),
    )


def _clip_stt(clock: ConnectClock | None):
    """Transcript for the recorded opening. The live agent has its own ears.

    SCRIPT_STT_PROVIDER chooses sarvam, elevenlabs, or groq. Intent labeling
    still uses INTENT_LLM_MODEL on Sarvam, whatever produced the text.
    """
    from speech_config import script_stt_provider

    choice = script_stt_provider()
    logger.info(f"Opening STT provider: {choice}")
    if choice == "elevenlabs":
        from elevenlabs_opening_stt import build_opening_stt

        return build_opening_stt()
    if choice == "groq":
        return _groq_stt()
    sarvam_key = os.getenv("SARVAM_API_KEY", "").strip()
    if not sarvam_key:
        raise RuntimeError("SCRIPT_STT_PROVIDER=sarvam requires SARVAM_API_KEY")
    return _sarvam_stt(sarvam_key, clock)


def build_voice_services(clock: ConnectClock | None = None):
    """STT, LLM, and TTS for the provider named in VOICE_PROVIDER."""
    provider = VOICE_PROVIDER
    if provider == "elevenlabs":
        if not PLAY_RECORDINGS:
            logger.info("Voice provider: elevenlabs (clips off, no local STT)")
            return None, None, None
        logger.info("Voice provider: elevenlabs; recorded opening uses a separate STT")
        return _clip_stt(clock), None, None
    if provider == "groq":
        from pipecat.services.groq.llm import GroqLLMService
        from pipecat.services.groq.stt import GroqSTTService
        from pipecat.services.groq.tts import GroqTTSService

        api_key = _require_key("GROQ_API_KEY")
        stt = GroqSTTService(
            api_key=api_key,
            settings=GroqSTTService.Settings(model="whisper-large-v3-turbo"),
        )
        tts = GroqTTSService(
            api_key=api_key,
            settings=GroqTTSService.Settings(
                model="canopylabs/orpheus-v1-english",
                voice="autumn",
            ),
        )
        llm = GroqLLMService(
            api_key=api_key,
            settings=GroqLLMService.Settings(
                model="openai/gpt-oss-120b",
                reasoning_effort="low",
            ),
        )
    elif provider == "sarvam":
        from pipecat.services.sarvam.llm import SarvamLLMService
        from pipecat.services.sarvam.tts import SarvamTTSService

        api_key = _require_key("SARVAM_API_KEY")
        stt = _clip_stt(clock)
        tts = SarvamTTSService(
            api_key=api_key,
            settings=SarvamTTSService.Settings(
                model="bulbul:v4-flash",
                voice="simran_en_customer",
                language="en-IN",
            ),
        )
        llm = SarvamLLMService(
            api_key=api_key,
            settings=SarvamLLMService.Settings(model="sarvam-105b"),
        )
    else:
        raise RuntimeError("VOICE_PROVIDER must be groq, sarvam, or elevenlabs.")
    logger.info(f"Voice provider: {provider}")
    return stt, llm, tts


_preload_models()
if development_mode():
    logger.info("Recordings stay local (KEEP_LOCAL_RECORDINGS / development); S3 upload is off")
elif storage_settings() is None:
    logger.info("Recording S3 is not configured; call files stay in ./recordings")
else:
    logger.info("Call recordings will upload to S3 after each call")


def _make_clip_wire(output, serializer) -> ClipWire | None:
    """A ClipWire on the call's Twilio websocket, or None if it cannot be had.

    It writes the same JSON Twilio's serializer writes, to the same socket, so
    clip frames and the voice agent's audio stay in order.
    """
    client = getattr(output, "_client", None)
    send = getattr(client, "send", None)
    if send is None or not getattr(serializer, "_stream_sid", None):
        logger.warning("No Twilio websocket or stream id to send clips on")
        return None

    async def send_text(text: str) -> None:
        await send(text)  # the client logs and swallows a closed socket

    return ClipWire(send_text, lambda: getattr(serializer, "_stream_sid", None))


def _as_text(value) -> str:
    """Dashboard variables are text. Booleans become "true" or "false"."""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _call_sid(runner_args) -> str:
    """Twilio's CallSid, so the recording callback can find this call's record."""
    call_data = getattr(runner_args, "call_data", None) or {}
    return str(call_data.get("call_id") or call_data.get("call_sid") or "").strip()


def _stream_body(runner_args) -> dict:
    call_data = getattr(runner_args, "call_data", None) or {}
    body = call_data.get("body")
    return body if isinstance(body, dict) else {}


def _caller_phone(runner_args) -> str:
    """The caller/callee external number from Twilio stream parameters."""
    call_data = getattr(runner_args, "call_data", None) or {}
    body = call_data.get("body") or {}
    phone = str(
        body.get("user_phone_number")
        or body.get("from_number")
        or call_data.get("from")
        or ""
    ).strip()
    if not phone:
        logger.warning("No user_phone_number on this call; the webhook will carry an empty value")
    return phone


def _write_call_record(directory: Path, stem: str, record: dict) -> Path | None:
    """Keep the full call record next to its recording, as stem.json."""
    try:
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"{stem}.json"
        path.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
        logger.info(f"Call record saved: {path.name}")
        return path
    except Exception:
        logger.exception("Could not save the call record")
        return None


class SarvamAgentBridge(FrameProcessor):
    """After the recording, the caller talks to the dashboard voice agent.

    The local system prompt is not used on this path. Caller audio is forwarded
    to that agent, and the agent's voice is played back on the call.
    """

    def __init__(
        self,
        transcript: list,
        recorder: CallRecorder | None = None,
        playback_rate: int = 8000,
        call_log: CallLog | None = None,
        caller_phone: str = "",
        **kwargs,
    ):
        super().__init__(**kwargs)
        self._transcript = transcript
        self._call_log = call_log
        self._caller_phone = (caller_phone or "").strip()
        self._recorder = recorder
        self._logged_missing_ts = False
        self._playback_rate = playback_rate
        self._agent_name = "Sarvam"
        self._agent = None
        self._live = False
        # Set at handoff. From then on caller audio never reaches the local
        # STT or LLM, even while the Sarvam session is still connecting.
        self.handoff = False
        # Keep resampler FIR state across telephony chunk gaps (>200 ms); resetting
        # mid-utterance introduces boundary clicks. Explicit reset happens on turn end/barge-in.
        self._resampler = SOXRStreamAudioResampler(clear_after_secs=None)
        # Sarvam 16 kHz -> 8 kHz, one Pipecat stream resampler per source rate.
        # The output transport locks onto the first rate it sees (the 8 kHz clips)
        # and rejects a later change.
        self._out_resamplers: dict[int, SOXRStreamAudioResampler] = {}
        self._meter = SarvamAudioMeter()
        self._connect_task: asyncio.Task | None = None
        self._hold_audio = False
        self._held: list[bytes] = []
        self._turn_prebuffer: list[bytes] = []
        self._prebuffer_task: asyncio.Task | None = None
        self._logged_first_audio = False
        self._clock: ConnectClock | None = None
        # The dashboard agent's speech is wrapped as one TTS turn so the
        # playground shows "bot speaking" and the output transport knows when
        # the turn ends.
        self._speaking = False
        self._idle_task: asyncio.Task | None = None
        # Silence watch: runs only while the agent is quiet and the caller is
        # not talking. If it runs out, the call is ended.
        self._quiet_task: asyncio.Task | None = None
        self.on_agent_ended = None  # async callback, set by bot()
        # Live AI turn latency tracking (user speech-end -> first agent audio).
        self._live_speech_end_mono: float = 0.0
        self._live_transcript_mono: float = 0.0
        self._live_user_text: str = ""
        self._live_interrupted: bool = False
        self._live_pending_turn: dict | None = None
        self._last_persisted_turn = None

    def _mark_live_user_speech_end(self) -> None:
        self._flush_live_turn()
        self._live_speech_end_mono = time.monotonic()

    def _mark_live_user_transcript(self, text: str) -> None:
        now = time.monotonic()
        self._live_user_text = text
        self._live_transcript_mono = now
        if not self._live_speech_end_mono:
            self._live_speech_end_mono = now

    def _record_live_first_audio(self) -> None:
        if not self._live_speech_end_mono:
            return
        now = time.monotonic()
        resp_sec = now - self._live_speech_end_mono
        self._live_speech_end_mono = 0.0
        if resp_sec <= 0.0 or resp_sec > 30.0:
            self._live_transcript_mono = 0.0
            self._live_interrupted = False
            return
        if self._live_transcript_mono > 0.0 and now >= self._live_transcript_mono:
            route_ms = max(1.0, (now - self._live_transcript_mono) * 1000.0)
        else:
            route_ms = max(1.0, resp_sec * 1000.0)
        self._live_transcript_mono = 0.0
        call_sid = ""
        if self._call_log is not None:
            call_sid = getattr(self._call_log, "_dashboard_call_sid", "") or ""
        self._live_pending_turn = {
            "ts_utc": datetime.now(timezone.utc).isoformat(),
            "call_sid": call_sid,
            "user_text": (self._live_user_text or "")[:500],
            "agent_text": "",
            "intent": f"live_{self._agent_name.lower()}",
            "node_before": "live_ai",
            "node_after": "live_ai",
            "response_seconds": round(resp_sec, 3),
            "route_ms": round(route_ms, 1),
            "interrupted": self._live_interrupted,
        }
        self._live_interrupted = False
        if self._call_log is not None:
            self._call_log.event(
                "live_turn_latency",
                f"response_ms={int(round(resp_sec * 1000))} route_ms={round(route_ms, 1)}",
            )

    def _flush_live_turn(self, assistant_text: str = "") -> None:
        turn = self._live_pending_turn
        if turn is None:
            return
        self._live_pending_turn = None
        if assistant_text:
            turn["agent_text"] = assistant_text[:500]
        if not turn.get("call_sid") and self._call_log is not None:
            turn["call_sid"] = getattr(self._call_log, "_dashboard_call_sid", "") or ""
        if not turn.get("call_sid"):
            return
        try:
            from turn_latency import append_turn_latency

            append_turn_latency(turn)
        except Exception:
            pass
        try:
            from call_store import persist_turn_from_latency_async

            self._last_persisted_turn = persist_turn_from_latency_async(turn)
        except Exception as exc:
            logger.debug(f"live turn latency persist skipped: {exc}")

    def _cancel_idle_task(self) -> None:
        if self._idle_task and not self._idle_task.done():
            self._idle_task.cancel()
        self._idle_task = None

    def _cancel_prebuffer_task(self) -> None:
        if self._prebuffer_task and not self._prebuffer_task.done():
            self._prebuffer_task.cancel()
        self._prebuffer_task = None

    async def _reset_out_resamplers(self) -> None:
        for resampler in self._out_resamplers.values():
            await resampler.reset()

    async def _end_speech_after_silence(self) -> None:
        try:
            await asyncio.sleep(1.2)
        except asyncio.CancelledError:
            return
        if self._speaking:
            self._speaking = False
            await self.push_frame(TTSStoppedFrame())
        self._flush_live_turn()
        await self._reset_out_resamplers()
        self._arm_quiet_watch()

    def _disarm_quiet_watch(self) -> None:
        if self._quiet_task and not self._quiet_task.done():
            self._quiet_task.cancel()
        self._quiet_task = None

    def _arm_quiet_watch(self) -> None:
        """Start the silence countdown. Only after the agent is quiet."""
        if not self.handoff or self._speaking or not self._live:
            return
        self._disarm_quiet_watch()
        self._quiet_task = asyncio.create_task(self._quiet_watch())

    async def _quiet_watch(self) -> None:
        try:
            await asyncio.sleep(CALLER_SILENCE_SECONDS)
        except asyncio.CancelledError:
            return
        logger.info(
            f"No caller speech for {CALLER_SILENCE_SECONDS:.0f}s after the agent; staying on the line"
        )

    def _touch_speech_timer(self) -> None:
        self._cancel_idle_task()
        self._idle_task = asyncio.create_task(self._end_speech_after_silence())

    async def _to_playback_rate(self, audio: bytes, rate: int) -> bytes:
        """Match the clips. One rate for the whole call, or the output breaks."""
        target = self._playback_rate
        if len(audio) % 2:
            audio = audio[:-1]
        if not audio or rate == target:
            return audio
        resampler = self._out_resamplers.get(rate)
        if resampler is None:
            resampler = SOXRStreamAudioResampler(clear_after_secs=None)
            self._out_resamplers[rate] = resampler
        return await resampler.resample(audio, rate, target)

    def begin_connect(self, handoff: dict, clock: ConnectClock) -> asyncio.Task:
        """Start the Sarvam session now and hold its audio until release_audio()."""
        self._clock = clock
        if self._connect_task is None:
            self._hold_audio = True
            self._connect_task = asyncio.create_task(self.start_agent(handoff))
        return self._connect_task

    async def _push_agent_audio(self, pcm: bytes) -> None:
        if not self._speaking:
            self._speaking = True
            self._record_live_first_audio()
            await self.push_frame(TTSStartedFrame())
        await self.push_frame(
            TTSAudioRawFrame(audio=pcm, sample_rate=self._playback_rate, num_channels=1)
        )

    async def _drain_turn_prebuffer(self) -> None:
        chunks, self._turn_prebuffer = self._turn_prebuffer, []
        if not chunks:
            return
        combined = b"".join(chunks)
        if combined:
            await self._push_agent_audio(combined)
            self._touch_speech_timer()

    async def _flush_turn_prebuffer(self) -> None:
        self._cancel_prebuffer_task()
        await self._drain_turn_prebuffer()

    async def _flush_prebuffer_after_wait(self) -> None:
        try:
            await asyncio.sleep(0.25)
        except asyncio.CancelledError:
            return
        self._prebuffer_task = None
        if not self._live or self._hold_audio:
            self._turn_prebuffer.clear()
            return
        await self._drain_turn_prebuffer()

    async def _on_utterance_audio(self, pcm: bytes) -> None:
        prebuffer_bytes = int(
            self._playback_rate * 2 * (AGENT_UTTERANCE_PREBUFFER_MS / 1000.0)
        )
        if self._speaking or prebuffer_bytes <= 0:
            await self._push_agent_audio(pcm)
            self._touch_speech_timer()
            return
        self._turn_prebuffer.append(pcm)
        buffered = sum(len(c) for c in self._turn_prebuffer)
        if buffered >= prebuffer_bytes:
            await self._flush_turn_prebuffer()
        elif self._prebuffer_task is None or self._prebuffer_task.done():
            self._prebuffer_task = asyncio.create_task(self._flush_prebuffer_after_wait())

    async def _handle_barge_interrupt(self) -> None:
        self._cancel_idle_task()
        self._cancel_prebuffer_task()
        self._turn_prebuffer.clear()
        self._speaking = False
        if java_mode() and self._live_pending_turn is not None:
            self._live_pending_turn["interrupted"] = True
        elif java_mode() and self._last_persisted_turn:
            from java_history import history
            history().turn({"call_sid": self._call_log._dashboard_call_sid, "interrupted": True},
                           self._last_persisted_turn)
        else:
            self._live_interrupted = True
        self._flush_live_turn()
        await self._reset_out_resamplers()
        await self.broadcast_interruption()

    async def release_audio(self) -> None:
        """Play what arrived while the caller had not yet said yes."""
        self._hold_audio = False
        self._cancel_prebuffer_task()
        self._turn_prebuffer.clear()
        held, self._held = self._held, []
        if held:
            await self._push_agent_audio(b"".join(held))
            self._touch_speech_timer()

    def discard_audio(self) -> None:
        self._hold_audio = False
        self._held.clear()
        self._cancel_prebuffer_task()
        self._turn_prebuffer.clear()

    async def start_agent(self, handoff: dict | None = None) -> bool:
        if self._connect_task is not None and asyncio.current_task() is not self._connect_task:
            return await self._connect_task
        if self._connect_task is None:
            self._connect_task = asyncio.current_task()
        handoff = handoff or {}
        clock = self._clock or ConnectClock()
        self._clock = clock
        clock.mark("start_agent")
        org = os.getenv("SARVAM_ORG_ID", "").strip()
        workspace = os.getenv("SARVAM_WORKSPACE_ID", "").strip()
        app = os.getenv("SARVAM_APP_ID", "").strip()
        key = os.getenv("SARVAM_AGENT_API_KEY", "").strip()
        version_raw = os.getenv("SARVAM_AGENT_VERSION", "1").strip()
        missing = [
            name
            for name, value in (
                ("SARVAM_AGENT_API_KEY", key),
                ("SARVAM_ORG_ID", org),
                ("SARVAM_WORKSPACE_ID", workspace),
                ("SARVAM_APP_ID", app),
            )
            if not value
        ]
        if missing:
            logger.error(
                "The Sarvam voice agent is not configured. Add "
                + ", ".join(missing)
                + " to .env. SARVAM_AGENT_API_KEY comes from the voice agent "
                "dashboard (Settings, API Key), not the speech key."
            )
            return False

        from pydantic import SecretStr
        from sarvam_conv_ai_sdk import (
            AsyncSamvaadAgent,
            InteractionConfig,
            InteractionType,
            Role,
        )
        from sarvam_conv_ai_sdk.messages.types import UserIdentifierType

        class _Agent(AsyncSamvaadAgent):
            async def _handle_interaction_end(self, end_msg) -> None:
                # The SDK routes server.action.interaction_end here and does
                # not call event_callback, so the phone call would stay up
                # after the dashboard agent ends the session.
                await super()._handle_interaction_end(end_msg)
                if self._event_callback:
                    await self._event_callback(end_msg)

        version = int(version_raw) if version_raw else None
        # The dashboard prompt reads these at the start of every call. This is
        # a first call, so the callback fields are empty. A rescheduled call
        # would fill them. The dialog fields come from the recorded stage.
        agent_variables = {
            "callback_reason": "",
            "callback_context": "",
            "callback_id": "",
            "user_name": "",
            "language": LANGUAGE_LOCK
            if LANGUAGE_LOCK in ("en", "hi")
            else str(handoff.get("language", "en")),
            "last_state": str(handoff.get("last_state", "")),
            "intent": str(handoff.get("intent", "")),
            "showed_interest": _as_text(handoff.get("showed_interest", False)),
            "asked_pricing": _as_text(handoff.get("asked_pricing", False)),
            "asked_technology": _as_text(handoff.get("asked_technology", False)),
            "asked_question": _as_text(handoff.get("asked_question", False)),
        }
        if CALL_DIRECTION == "inbound":
            agent_variables["call_direction"] = "inbound"
        initial_language = "Hindi" if agent_variables["language"] == "hi" else "English"

        async def on_audio(msg) -> None:
            if not msg.audio_base64:
                return
            raw = base64.b64decode(msg.audio_base64)
            if not raw:
                return
            # The agent is talking again, so the caller is not silent-but-waiting.
            self._disarm_quiet_watch()
            rate = int(msg.sample_rate or 16000)
            self._meter.chunk(time.monotonic(), len(raw), rate)
            if not self._logged_first_audio:
                self._logged_first_audio = True
                if self._clock:
                    held = " (held until the yes)" if self._hold_audio else ""
                    self._clock.mark(f"first agent audio, {len(raw)} bytes at {rate} Hz{held}")
            # Do not record here. This buffer is ahead of the speakers; the
            # output transport records each chunk as it is actually written.
            pcm = await self._to_playback_rate(raw, rate)
            if not pcm:
                return
            if self._hold_audio:
                self._held.append(pcm)
                return
            await self._on_utterance_audio(pcm)

        async def on_transcript(msg) -> None:
            text = (msg.content or "").strip()
            if not text:
                return
            role = "assistant" if msg.role == Role.BOT else "user"
            logger.debug(f"Sarvam voice agent ({role})")
            self._transcript.append({"role": role, "content": text})
            if self._call_log is not None:
                self._call_log.say(role, text, "agent")
            if role == "user":
                self._mark_live_user_transcript(text)
                # The caller finished a turn. Count silence from here.
                self._arm_quiet_watch()
            else:
                self._flush_live_turn(text)
            # Show it in the playground transcript.
            if role == "assistant":
                await self.push_frame(TTSTextFrame(text=text, text_type="sentence"))
            else:
                await self.push_frame(
                    TranscriptionFrame(
                        text=text,
                        user_id="caller",
                        timestamp=datetime.now(timezone.utc).isoformat(),
                        finalized=True,
                    )
                )

        async def on_event(event) -> None:
            kind = type(event).__name__
            logger.info(f"Sarvam voice agent event: {kind}")
            if "Connect" in kind and self._clock:
                self._clock.mark(f"event {kind}")
            if kind == "ServerUserInterruptEvent":
                # The caller talked over the agent: drop what is still queued.
                await self._handle_barge_interrupt()
            elif kind == "ServerUserSpeechStartMsg":
                # The caller is talking. Never end the call mid-sentence.
                self._disarm_quiet_watch()
            elif kind == "ServerUserSpeechEndMsg":
                self._mark_live_user_speech_end()
                self._arm_quiet_watch()
            elif kind == "ServerInteractionEndEvent" and self.on_agent_ended:
                self._flush_live_turn()
                self._disarm_quiet_watch()
                await self.on_agent_ended()

        self._agent = _Agent(
            api_key=SecretStr(key),
            config=InteractionConfig(
                user_identifier_type=UserIdentifierType.UNKNOWN,
                user_identifier="playground",
                org_id=org,
                workspace_id=workspace,
                app_id=app,
                version=version,
                interaction_type=InteractionType.CALL,
                sample_rate=16000,
                agent_variables=agent_variables,
                initial_language_name=initial_language,
            ),
            audio_callback=on_audio,
            transcript_callback=on_transcript,
            event_callback=on_event,
        )
        logger.info(
            f"Connecting to Sarvam voice agent {app} version {version} in {initial_language}"
        )
        try:
            await self._agent.start()
            clock.mark("agent.start returned; signed URL fetched, websocket opening")
            self._live = await self._agent.wait_for_connect(timeout=SARVAM_CONNECT_TIMEOUT_SECS)
            clock.mark(
                f"wait_for_connect returned live={self._live} "
                f"(timeout {SARVAM_CONNECT_TIMEOUT_SECS:.0f}s)"
            )
        except asyncio.CancelledError:
            self._live = False
            raise
        except Exception:
            logger.exception("Sarvam voice agent failed to connect")
            self._live = False
        if not self._live:
            logger.error("Sarvam voice agent did not connect")
        else:
            logger.info("Sarvam voice agent connected")
        return self._live

    async def stop_agent(self) -> None:
        if getattr(self, "_stop_agent_invoked", False):
            return
        self._stop_agent_invoked = True
        self._flush_live_turn()
        self._live = False
        self.discard_audio()
        self._cancel_idle_task()
        self._disarm_quiet_watch()
        task = self._connect_task
        if task is not None and not task.done() and task is not asyncio.current_task():
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass
        agent = self._agent
        self._agent = None
        if agent is None:
            return
        try:
            await agent.stop()
        except Exception:
            logger.exception(f"Could not stop the {self._agent_name} voice agent")

    async def process_frame(self, frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if (
            self._recorder is not None
            and direction == FrameDirection.DOWNSTREAM
            and isinstance(frame, InputAudioRawFrame)
            and frame.audio
        ):
            meta = frame.metadata if isinstance(getattr(frame, "metadata", None), dict) else {}
            capture_s = meta.get("capture_s")
            if isinstance(capture_s, (int, float)):
                received_mono = meta.get("received_mono")
                await self._recorder.add_caller(
                    frame.audio,
                    frame.sample_rate or 16000,
                    capture_s=float(capture_s),
                    received_mono=float(received_mono)
                    if isinstance(received_mono, (int, float))
                    else None,
                )
            elif meta.get("skip_caller_recording"):
                pass
            elif self._recorder.uses_twilio_clock():
                # No stream timestamp. Placing the frame at processing time
                # would put the caller after the clip their words triggered.
                if not self._logged_missing_ts:
                    self._logged_missing_ts = True
                    logger.warning(
                        "Twilio audio had no inbound stream timestamp; leaving it out of the recording"
                    )
            else:
                received_at = time.monotonic()
                await self._recorder.add_caller(
                    frame.audio,
                    frame.sample_rate or 16000,
                    end_at=received_at,
                    pts=frame.pts if isinstance(frame.pts, int) else None,
                )
        if (
            self.handoff
            and direction == FrameDirection.DOWNSTREAM
            and isinstance(frame, InputAudioRawFrame)
        ):
            if self._live and self._agent is not None:
                audio = frame.audio
                rate = frame.sample_rate or 16000
                if rate != 16000:
                    audio = await self._resampler.resample(audio, rate, 16000)
                if audio:
                    try:
                        await self._agent.send_audio(audio)
                    except Exception:
                        logger.exception(
                            f"Could not send audio to the {self._agent_name} voice agent"
                        )
            return
        await self.push_frame(frame, direction)


class ElevenLabsAgentBridge(SarvamAgentBridge):
    """Same call audio path as Sarvam. The speaker is an ElevenLabs agent."""

    def __init__(self, *args, runtime=None, company_name=None, **kwargs):
        super().__init__(*args, **kwargs)
        self._runtime = runtime
        self._company_name = company_name
        self._agent_name = "ElevenLabs"

    async def start_agent(self, handoff: dict | None = None) -> bool:
        if self._connect_task is not None and asyncio.current_task() is not self._connect_task:
            return await self._connect_task
        if self._connect_task is None:
            self._connect_task = asyncio.current_task()
        handoff = handoff or {}
        clock = self._clock or ConnectClock()
        self._clock = clock
        clock.mark("start_agent")
        key = os.getenv("ELEVENLABS_API_KEY", "").strip()
        from agent_runtime import conversation_id
        agent_id = conversation_id(self._runtime)
        missing = [
            name
            for name, value in (
                ("ELEVENLABS_API_KEY", key),
                ("ELEVENLABS_AGENT_ID", agent_id),
            )
            if not value
        ]
        if missing:
            logger.error(
                "The ElevenLabs voice agent is not configured. Add "
                + ", ".join(missing)
                + " to .env."
            )
            return False

        from elevenlabs_agent import ElevenLabsSession

        language = (
            LANGUAGE_LOCK
            if LANGUAGE_LOCK in ("en", "hi")
            else str(handoff.get("language", "en"))
        )
        if self._runtime is not None:
            language = self._runtime.language
        variables = {
            "language": language,
            "last_state": str(handoff.get("last_state", "")),
            "intent": str(handoff.get("intent", "")),
            "showed_interest": _as_text(handoff.get("showed_interest", False)),
            "asked_pricing": _as_text(handoff.get("asked_pricing", False)),
            "asked_technology": _as_text(handoff.get("asked_technology", False)),
            "asked_question": _as_text(handoff.get("asked_question", False)),
            # This agent's tools require user_phone_number. A missing value
            # closes the ElevenLabs session, and we then hang up the phone.
            "user_phone_number": self._caller_phone,
        }
        if self._runtime is not None:
            variables.update(self._runtime.greeting_variables(self._company_name))
        if CALL_DIRECTION == "inbound":
            variables["call_direction"] = "inbound"

        async def on_audio(raw: bytes, rate: int) -> None:
            self._disarm_quiet_watch()
            if not self._logged_first_audio:
                self._logged_first_audio = True
                if self._clock:
                    held = " (held until the yes)" if self._hold_audio else ""
                    self._clock.mark(f"first agent audio, {len(raw)} bytes at {rate} Hz{held}")
            pcm = await self._to_playback_rate(raw, rate)
            if not pcm:
                return
            if self._hold_audio:
                self._held.append(pcm)
                return
            await self._on_utterance_audio(pcm)

        async def on_transcript(role: str, text: str) -> None:
            logger.debug(f"ElevenLabs voice agent ({role})")
            self._transcript.append({"role": role, "content": text})
            if self._call_log is not None:
                self._call_log.say(role, text, "agent")
            if role == "user":
                self._mark_live_user_transcript(text)
                self._arm_quiet_watch()
            else:
                self._flush_live_turn(text)
            if role == "assistant":
                await self.push_frame(TTSTextFrame(text=text, text_type="sentence"))
            else:
                await self.push_frame(
                    TranscriptionFrame(
                        text=text,
                        user_id="caller",
                        timestamp=datetime.now(timezone.utc).isoformat(),
                        finalized=True,
                    )
                )

        async def on_interrupt() -> None:
            await self._handle_barge_interrupt()

        async def on_end() -> None:
            # Same path as Sarvam ServerInteractionEndEvent: drop the Twilio call.
            self._live = False
            self._disarm_quiet_watch()
            # Goodbye audio may still be draining through the phone buffer.
            for _ in range(40):
                if not self._speaking:
                    break
                await asyncio.sleep(0.2)
            await asyncio.sleep(0.8)
            if self.on_agent_ended:
                await self.on_agent_ended()

        timeout = float(os.getenv("ELEVENLABS_CONNECT_TIMEOUT_SECS", "15") or 15)
        self._agent = ElevenLabsSession(
            key,
            agent_id,
            variables,
            on_audio,
            on_transcript,
            on_interrupt,
            on_end,
            timeout_s=timeout,
        )
        logger.info(f"Connecting to ElevenLabs voice agent {agent_id} in {language}")
        try:
            self._live = await self._agent.start()
            clock.mark(f"elevenlabs start returned live={self._live} (timeout {timeout:.0f}s)")
        except asyncio.CancelledError:
            self._live = False
            raise
        except Exception:
            logger.exception("ElevenLabs voice agent failed to connect")
            self._live = False
        if not self._live:
            logger.error("ElevenLabs voice agent did not connect")
        return self._live


async def report_to_n8n(payload: dict) -> None:
    """POST the call outcome to an n8n Webhook node. Failures are logged, not raised."""
    url = os.getenv("N8N_WEBHOOK_URL")
    if not url:
        return
    try:
        timeout = aiohttp.ClientTimeout(total=10)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.post(url, json=payload) as resp:
                logger.info(f"n8n webhook -> HTTP {resp.status}")
    except Exception:
        logger.exception("Could not reach n8n webhook")


async def bot(runner_args: RunnerArguments):
    # Pipecat parses Twilio's `start` event before it calls bot(). This origin
    # is that moment. Marks below are milliseconds since then.
    call_log = CallLog()
    clock = ConnectClock(call_log)
    clock.mark("bot entered; Twilio start already parsed")
    close = CloseReason(call_log)
    # Every call plays the 8 kHz clips in audio/. The browser transport still
    # sends 24 kHz to the speakers; it lifts the 8 kHz frames. Phone stays 8 kHz.
    # Telephony (Twilio/Exotel) also arrives as WebSocketRunnerArguments, but
    # with transport_type None until create_transport detects the provider.
    # Only the WebRTC playground and the plain websocket endpoint are browsers.
    browser = type(runner_args).__name__ == "SmallWebRTCRunnerArguments" or (
        type(runner_args).__name__ == "WebSocketRunnerArguments"
        and getattr(runner_args, "transport_type", None) == "websocket"
    )
    in_rate, out_rate = (16000, 24000) if browser else (8000, 8000)

    # Auto-detects whether the call came from Twilio or Exotel.
    transport = await create_transport(
        runner_args,
        {
            # Browser playground: choose WebSocket. Protobuf is the client protocol.
            "websocket": lambda: FastAPIWebsocketParams(
                audio_in_enabled=True,
                audio_out_enabled=True,
                audio_in_sample_rate=in_rate,
                audio_out_sample_rate=out_rate,
                serializer=ProtobufFrameSerializer(),
            ),
            # Browser playground: SmallWebRTC. Needs the webrtc extra.
            "webrtc": lambda: TransportParams(
                audio_in_enabled=True,
                audio_out_enabled=True,
                audio_in_sample_rate=in_rate,
                audio_out_sample_rate=out_rate,
            ),
            "twilio": lambda: FastAPIWebsocketParams(
                audio_in_enabled=True,
                audio_out_enabled=True,
                audio_in_sample_rate=8000,
                audio_out_sample_rate=8000,
                # 20 ms frames. The default 40 ms chunk is what the transport
                # sleeps for, so an 80 ms clip chunk was sent at twice real time
                # and Twilio buffered several seconds before the caller heard it.
                audio_out_10ms_chunks=2,
            ),
            "exotel": lambda: FastAPIWebsocketParams(
                audio_in_enabled=True,
                audio_out_enabled=True,
                audio_in_sample_rate=8000,
                audio_out_sample_rate=8000,
            ),
        },
    )

    # Groq's Whisper endpoint transcribes completed speech segments. Without
    # VAD, it keeps buffering microphone frames and never sends a segment.
    vad_params = VADParams(
        confidence=VAD_CONFIDENCE,
        start_secs=VAD_START_SECS,
        stop_secs=VAD_STOP_SECS,
        min_volume=VAD_MIN_VOLUME,
    )
    vad = VADProcessor(vad_analyzer=make_silero(vad_params))
    clock.mark("VAD ready (model already loaded)")
    managed = None
    if java_mode() and CALL_DIRECTION == "outbound":
        from outbound import call_context
        managed = await asyncio.to_thread(call_context, _call_sid(runner_args))
    play_recordings = PLAY_RECORDINGS and managed is None
    stt, llm, tts = (None, None, None) if managed else build_voice_services(clock)
    clock.mark("STT service constructed" if stt is not None else "STT skipped")

    provider = "elevenlabs" if managed else VOICE_PROVIDER
    prompt = managed.runtime.systemPrompt if managed else AI_SYSTEM_PROMPT
    messages = [{"role": "system", "content": prompt}]
    context = LLMContext(messages)
    context_aggregator = LLMContextAggregatorPair(context)
    # One source rate for the whole call. The output transport rejects a change.
    playback_rate = 8000
    recordings = RECORDINGS
    recorder = CallRecorder(recordings)
    if getattr(runner_args, "transport_type", None) == "twilio":
        # Caller audio is placed when the websocket delivered it. Clip audio
        # below is placed when it is sent. Both are the same monotonic clock.
        recorder.use_twilio_clock()
    # Record bot audio when the output transport sends it, not when a clip
    # or the agent enqueues it. An interruption clears the queue first.
    output = transport.output()
    _write_audio_frame = output.write_audio_frame
    call_t0 = time.monotonic()
    send_timing = SendTiming(lead_ms=TWILIO_SEND_LEAD_S * 1000.0)
    # Twilio's buffer, when a send lead is on. Reset per clip and after a
    # real pause. A stall shorter than half a second must not grant a new lead.
    wire = {"sched": None, "ahead": 0.0, "at": 0.0, "push": None}
    # Hands whole clips to Twilio (see clip_wire.py). Set below on a Twilio call.
    clip_wire: ClipWire | None = None
    clip_push_seen = {"v": None}
    intro_written = {"done": False}

    def _wire_residual(now: float) -> float:
        if wire["at"] <= 0.0:
            return 0.0
        return max(0.0, wire["ahead"] - (now - wire["at"]))

    async def _record_played_audio(frame):
        # Stamp before the transport blocks for this chunk's duration, so an
        # interruption can trim the part that has not been heard yet.
        started = time.monotonic()
        if isinstance(frame, OutputAudioRawFrame) and frame.audio:
            if getattr(runner_args, "transport_type", None) == "twilio":
                rate = frame.sample_rate or out_rate or 8000
                channels = getattr(frame, "num_channels", 1) or 1
                chunk_s = len(frame.audio) / (rate * channels * 2)
                # Once per clip. A send-lead burst is several chunks within a
                # few milliseconds, and each of those must not look like a new clip.
                push = intro.clip_first_push
                first_chunk = bool(push) and push != clip_push_seen["v"] and abs(started - push) < 0.05
                if first_chunk:
                    clip_push_seen["v"] = push
                playout = started
                buffered_ms = None
                if intro.playing_clip == "greet" and not intro_written["done"]:
                    intro_written["done"] = True
                    clock.mark("first greet chunk written")
                if TWILIO_SEND_LEAD_S > 0:
                    idle = wire["at"] > 0.0 and started - wire["at"] > 0.5
                    new_clip = intro.clip_first_push != wire["push"]
                    if wire["sched"] is None or new_clip or idle:
                        wire["sched"] = SendSchedule(
                            TWILIO_SEND_LEAD_S,
                            True,
                            already_buffered_s=_wire_residual(started),
                        )
                        wire["push"] = intro.clip_first_push
                    wait = wire["sched"].seconds_until_send(time.monotonic(), chunk_s)
                    if wait > 0:
                        await asyncio.sleep(wait)
                    now = time.monotonic()
                    # Place the burst where the caller hears it: 1x from the
                    # first packet, not piled on the instant it was written.
                    playout = wire["sched"].playout_at()
                    ahead = wire["sched"].committed(now, chunk_s)
                    wire["ahead"] = ahead
                    wire["at"] = now
                    buffered_ms = max(0.0, ahead) * 1000.0
                    # Pipecat sleeps again after the write, and a zero sleep
                    # restarts its own clock. The lead schedule is the only sleep.
                    output._send_interval = 0.0
                    output._next_send_time = now
                    started = now
                else:
                    # Sleep for the audio we are actually sending. The transport's
                    # own interval follows the 20 ms chunk size and used to be
                    # shorter than the clip chunk, so Twilio's buffer grew.
                    output._send_interval = chunk_s
                send_timing.record(
                    started,
                    getattr(output, "_next_send_time", 0.0),
                    started - call_t0,
                    intro.playing_clip,
                    first_chunk,
                )
                send_timing.wrote(
                    started,
                    len(frame.audio),
                    rate,
                    intro.playing_clip,
                    first_chunk,
                    buffered_ms,
                )
            heard_at = playout if getattr(runner_args, "transport_type", None) == "twilio" else started
            if clip_wire is not None and heard_at is not None and isinstance(frame, OutputAudioRawFrame):
                # Twilio may still be playing a clip it was handed whole. This
                # audio is heard after it, not on top of it.
                rate_ = frame.sample_rate or out_rate or 8000
                heard_at = clip_wire.reserve(heard_at, len(frame.audio) / (rate_ * 2))
            await recorder.add_bot_at(frame.audio, frame.sample_rate or out_rate, heard_at)
        return await _write_audio_frame(frame)

    output.write_audio_frame = _record_played_audio

    # pipecat/transports/websocket/fastapi.py writes an InterruptionFrame
    # through the serializer, which turns it into Twilio's "clear".
    serializer = getattr(getattr(output, "_params", None), "serializer", None)
    if serializer is not None and getattr(runner_args, "transport_type", None) == "twilio":
        if CLIP_DELIVERY == "buffered":
            clip_wire = _make_clip_wire(output, serializer)
        if clip_wire is None:
            logger.warning(
                "Clips are paced from this process (CLIP_DELIVERY=paced or no usable Twilio socket)"
            )
        else:
            logger.info("Clips are handed to Twilio whole and played by Twilio (CLIP_DELIVERY=buffered)")
        _serialize = serializer.serialize

        async def _serialize_and_log_clear(frame):
            if isinstance(frame, InterruptionFrame):
                if clip_wire is not None:
                    # Twilio drops what it holds. A clip being sent stops here.
                    clip_wire.on_clear()
                script_ms = intro.sent_ms if intro.playing_clip else None
                send_timing.log_clear(time.monotonic() - call_t0, script_ms)
                call_log.event(
                    "twilio_clear",
                    f"{intro.playing_clip or 'agent'}, {send_timing.clears}",
                )
            return await _serialize(frame)

        serializer.serialize = _serialize_and_log_clear
        _deserialize = serializer.deserialize

        async def _deserialize_and_note_stop(data):
            # pipecat/serializers/twilio.py deserialize returns None for every
            # event except media and dtmf, so Twilio's stop never surfaces.
            try:
                message = json.loads(data)
                event = message.get("event") if isinstance(message, dict) else None
            except (TypeError, json.JSONDecodeError, UnicodeDecodeError):
                message, event = None, None
            if event == "stop":
                close.note("twilio_stop", "Twilio sent stop")
            elif event == "mark" and clip_wire is not None:
                # Twilio has played everything up to this mark.
                name = (message.get("mark") or {}).get("name")
                if name:
                    clip_wire.on_mark(str(name))
            return await _deserialize(data)

        serializer.deserialize = _deserialize_and_note_stop
    phone = managed.to_number if managed else _caller_phone(runner_args)
    if java_mode():
        from java_history import history
        history().context(_call_sid(runner_args))
    else:
        remember_phone(recordings, _call_sid(runner_args), phone)
    bridge_cls = ElevenLabsAgentBridge if provider == "elevenlabs" else SarvamAgentBridge
    bridge = bridge_cls(
        messages, recorder=recorder, playback_rate=playback_rate, call_log=call_log,
        caller_phone=phone,
        **({"runtime": managed.runtime, "company_name": managed.company_name} if managed else {}),
    )
    bridge._clock = clock

    async def _play_clip_fallback(name: str) -> None:
        from inbound.fallback import play_clip_fallback

        lang = intro.flow.language if hasattr(intro, "flow") else DEFAULT_LANGUAGE
        await play_clip_fallback(
            name,
            clips=CLIPS,
            lang=lang,
            clip_wire=clip_wire,
            bridge=bridge,
            playback_rate=playback_rate,
        )

    async def _handoff_unavailable() -> bool:
        if not INBOUND_FALLBACK_NUMBER:
            return False
        from inbound.fallback import transfer_to_fallback

        lang = intro.flow.language if hasattr(intro, "flow") else DEFAULT_LANGUAGE
        return await transfer_to_fallback(
            fallback_number=INBOUND_FALLBACK_NUMBER,
            call_sid=_call_sid(runner_args),
            clips=CLIPS,
            lang=lang,
            clip_wire=clip_wire,
            bridge=bridge,
            playback_rate=playback_rate,
        )

    async def on_handoff_connect() -> bool:
        """Start the dashboard agent; held audio stays buffered until release."""
        if provider not in ("sarvam", "elevenlabs"):
            messages.append({"role": "system", "content": HANDOFF_NOTE})
            return True
        name = "ElevenLabs" if provider == "elevenlabs" else "Sarvam"
        bridge.handoff = True
        if not await bridge.start_agent(intro.flow.handoff_fields()):
            bridge.discard_audio()
            logger.error(f"{name} agent unavailable; ending the call")
            intro._cancel_handoff_hold_cadence()
            intro._play_gen += 1
            await intro._cut_recording()
            if await _handoff_unavailable():
                intro.outcome = "human_transfer"
                intro.flow.outcome = "human_transfer"
                await on_hangup()
                return False
            intro.outcome = "agent_unavailable"
            intro.flow.outcome = "agent_unavailable"
            if play_recordings:
                await intro.say("agent_down")
            else:
                await _play_clip_fallback("agent_down")
            await on_hangup()
            return False
        intro._cancel_handoff_hold_cadence()
        if intro.playing_clip in ("one_moment", "wait_2", "hold_2"):
            intro._play_gen += 1
            await intro._cut_recording()
        return True

    async def on_handoff_release() -> None:
        if provider in ("sarvam", "elevenlabs"):
            await bridge.release_audio()
        else:
            await task.queue_frames([LLMRunFrame()])

    async def on_handoff():
        if not await on_handoff_connect():
            return
        await on_handoff_release()

    async def on_cancel_agent():
        """Hard exit during CONNECTING tears down the pending agent session."""
        await bridge.stop_agent()

    async def on_hangup():
        close.note("our_hangup", "script or agent ended the call")
        await task.queue_frame(EndFrame())

    async def on_transfer():
        clock.mark("transfer question starting")
        if play_recordings and SARVAM_PRECONNECT and provider in ("sarvam", "elevenlabs"):
            fields = intro.flow.handoff_fields()
            fields["last_state"] = intro.flow.state
            clock.mark("preconnect started")
            bridge.begin_connect(fields, clock)

    def on_yes():
        clock.mark("yes detected")

    def _clip_queued(name: str) -> None:
        if name == "greet" and not intro_written["done"]:
            intro_written["done"] = True
            clock.mark("greet handed to Twilio")

    intro = ScriptedIntro(
        clip_set=CLIPS,
        on_handoff=on_handoff,
        on_handoff_connect=on_handoff_connect,
        on_handoff_release=on_handoff_release,
        on_hangup=on_hangup,
        default_language=DEFAULT_LANGUAGE,
        language_lock="" if LANGUAGE_LOCK == "off" else LANGUAGE_LOCK,
        recorder=recorder,
        playback_rate=playback_rate,
        # After greet starts, ignore a second pickup "hello" briefly.
        opening_guard_seconds=0.0 if browser else 1.5,
        monotonic_pacing=CLIP_PACING == "monotonic",
        barge_in_min_speech_secs=BARGE_IN_MIN_SPEECH_SECS,
        uninterruptible_clips=UNINTERRUPTIBLE_CLIPS,
        on_transfer=on_transfer,
        on_yes=on_yes,
        send_lead_s=TWILIO_SEND_LEAD_S,
        wire=clip_wire,
        on_clip_queued=_clip_queued,
        intent_llm=INTENT_LLM,
        line_router=LINE_ROUTER,
        line_router_max=LINE_ROUTER_MAX,
        silence_timeout=SILENCE_REPROMPT_SECS,
        close=close,
        call_log=call_log,
        script_flow=SCRIPT_FLOW,
        soft_rebuttal=SCRIPT_SOFT_REBUTTAL,
        on_cancel_agent=on_cancel_agent,
        on_handoff_unavailable=_handoff_unavailable,
        call_direction=CALL_DIRECTION,
        handoff_max_wait_s=HANDOFF_MAX_WAIT_S,
        tts_cache_dir=TTS_CACHE,
    )

    from audio_noise_gate import (
        AUDIO_NOISE_FILTER,
        VAD_STT_GATE,
        CallerAudioNoiseFilter,
        VADAwareSTTGate,
    )

    noise_steps = [CallerAudioNoiseFilter()] if AUDIO_NOISE_FILTER else []
    stt_gate_steps = [VADAwareSTTGate()] if VAD_STT_GATE else []

    if provider in ("sarvam", "elevenlabs"):
        # The dashboard voice agent does the talking. Nothing here can speak
        # a local prompt over it. With clips off, the agent is the whole call.
        if play_recordings:
            steps = [
                transport.input(),
                *noise_steps,
                bridge,
                vad,
                *stt_gate_steps,
                stt,
                intro,
                transport.output(),
            ]
        else:
            steps = [transport.input(), *noise_steps, bridge, transport.output()]
    else:
        steps = [
            transport.input(),
            *noise_steps,
            bridge,
            vad,
            *stt_gate_steps,
            stt,
            intro,  # recorded phase; swallows transcripts until handoff
            context_aggregator.user(),
            llm,
            tts,
            transport.output(),
            context_aggregator.assistant(),
        ]
    pipeline = Pipeline(steps)
    bridge.on_agent_ended = on_hangup

    task = PipelineTask(
        pipeline,
        params=PipelineParams(
            audio_in_sample_rate=in_rate,
            audio_out_sample_rate=out_rate,
        ),
    )

    started_at = time.time()
    started_mono = time.monotonic()
    reported = False

    async def finish():
        """Save the call record and send the outcome to n8n once, however the call ended."""
        nonlocal reported
        if reported:
            return
        reported = True
        await teardown_live_agent(intro, bridge, close, drain_s=1.0)
        send_timing.log_summary()
        if clip_wire is not None:
            logger.info(
                f"Clip delivery: {clip_wire.marks_seen} marks echoed by Twilio, "
                f"{clip_wire.marks_missed} never echoed, {clip_wire.clears} clears"
            )
        recording = None
        saved = None
        try:
            saved = await recorder.save()
            recording = saved.name if saved else None
        except Exception:
            logger.exception("Could not save the call recording")

        flow = intro.flow
        dialog_outcome = intro.outcome or outcome_if_hung_up(flow)
        webhook_name, extra = webhook_outcome(dialog_outcome)
        duration = max(0, round(time.monotonic() - started_mono))
        last_state = flow.last_state if flow.finished else flow.state
        ai_transcript = [m for m in messages if m.get("role") in ("user", "assistant")]
        agent_lines = [
            {"role": row["role"], "content": row["text"], "t_ms": row["t_ms"], "at": row["at"]}
            for row in call_log.transcript
            if row.get("source") == "agent"
        ]
        if agent_lines:
            ai_transcript = agent_lines

        # The sidecar keeps our own outcome name. The webhook gets only the
        # seven values the n8n workflow routes. Local files are removed after
        # the Twilio WAV and this JSON are both in the bucket.
        stem = saved.stem if saved else time.strftime("call-%Y%m%d-%H%M%S", time.localtime(started_at))
        call_sid = _call_sid(runner_args)
        folder_id = call_sid or stem
        # The Twilio file can arrive before this record exists. Attach it now
        # if it is already on disk; the callback fills it in otherwise.
        twilio_recording = None if java_mode() else link_pending(recordings, stem, call_sid)
        remote_recording = None
        twilio_path = recordings / f"{call_sid}.wav" if call_sid else None
        if twilio_recording and twilio_path is not None and twilio_path.exists():
            remote_recording = object_key(phone, "twilio.wav", folder_id)
        record = call_log.document(
            outcome=dialog_outcome,
            webhook_outcome=webhook_name,
            language=flow.language,
            last_state=last_state,
            user_phone_number=phone,
            call_direction=CALL_DIRECTION,
            call_sid=call_sid,
            duration_seconds=duration,
            scripted_turns=intro.turns,
            ai_transcript=ai_transcript,
            twilio_send=send_timing.summary(),
            intent_llm={
                "mode": INTENT_LLM,
                "calls": list(intro.intent_llm_stats),
            },
            line_router={
                "mode": LINE_ROUTER,
                "max_plays": LINE_ROUTER_MAX,
                "calls": list(intro.line_router_stats),
            },
            recording=remote_recording,
            recording_started_at=recording_start_for(recordings, call_sid),
            twilio_recording=twilio_recording,
            local_recording=recording,
        )
        if java_mode():
            from java_history import history
            await asyncio.to_thread(history().finish, call_sid, record)
            json_path = None
        else:
            json_path = _write_call_record(recordings, stem, record)
        # Wait for Twilio's file before uploading, so the JSON in the bucket
        # names the recording. The callback uploads and then deletes the copies.
        # If the file is already here, do that now.
        if (
            json_path is not None
            and twilio_path is not None
            and twilio_path.is_file()
            and storage_settings() is not None
        ):
            schedule_upload(
                upload_finished_call, recordings, json_path, twilio_path, phone, folder_id
            )
        elif development_mode() and json_path is not None:
            logger.info("Local recordings mode; left call files on disk")
        await report_to_n8n(
            {
                **extra,
                "outcome": webhook_name,
                "call_direction": CALL_DIRECTION,
                "user_phone_number": phone,
                "call_sid": call_sid,
                "duration_seconds": duration,
                "language": flow.language,
                "last_state": last_state,
                "scripted_turns": intro.turns,
                "ai_transcript": ai_transcript,
                "recording": recording,
                "twilio_recording": twilio_recording,
            }
        )
        if java_mode():
            return
        try:
            from call_store import (
                backfill_scripted_turns,
                on_call_ended,
                repair_call_route_latencies,
            )

            backfill_scripted_turns(
                call_sid,
                intro.turns,
                intent_llm_stats=intro.intent_llm_stats,
            )
            repair_call_route_latencies(
                call_sid,
                intro.turns,
                intent_llm_stats=intro.intent_llm_stats,
            )
            on_call_ended(call_sid)
        except Exception as exc:
            logger.debug(f"call_store end skipped: {exc}")

    @transport.event_handler("on_client_connected")
    async def on_client_connected(transport, client):
        call_sid = _call_sid(runner_args)
        body = _stream_body(runner_args)
        phone = _caller_phone(runner_args)
        call_log.set_dashboard_call_sid(call_sid)
        try:
            from call_store import on_call_connected

            on_call_connected(
                call_sid,
                {
                    "to_number": str(body.get("to_number") or phone),
                    "from_number": str(body.get("from_number") or ""),
                    "customer_name": str(body.get("customer_name") or ("Caller" if CALL_DIRECTION == "inbound" else "there")),
                    "company_name": str(body.get("company_name") or ("" if CALL_DIRECTION == "inbound" else "your team")),
                    "direction": str(body.get("call_direction") or CALL_DIRECTION),
                },
            )
        except Exception as exc:
            logger.debug(f"call_store connect skipped: {exc}")
        if CALL_DIRECTION == "inbound":
            from inbound.startup import begin_inbound_call

            begin_inbound_call(
                intro=intro,
                bridge=bridge,
                clock=clock,
                provider=provider,
                play_recordings=PLAY_RECORDINGS,
            )
        elif play_recordings:
            clock.mark("caller connected; waiting for pickup hello")
            logger.info("Caller connected")
            # Run in the background so this handler doesn't block while clips play.
            asyncio.create_task(intro.start())
        else:
            clock.mark("caller connected; recordings off, voice agent starting")
            logger.info("Caller connected; starting the voice agent directly")
            intro._phase = "ai"
            if provider in ("sarvam", "elevenlabs"):
                # Drop caller audio until the agent socket is up. Do not let it
                # reach a clip that this call is not playing.
                bridge.handoff = True
            asyncio.create_task(intro.begin_without_recordings())

    @transport.event_handler("on_client_disconnected")
    async def on_client_disconnected(transport, client):
        close.note("websocket_disconnect", "the websocket closed")
        logger.info("Caller disconnected")
        await finish()
        await task.cancel()

    clock.mark("pipeline built")
    runner = PipelineRunner(handle_sigint=runner_args.handle_sigint)
    clock.mark("runner starting")
    await runner.run(task)
    await finish()  # covers the bot-initiated hangup path


def _browser_host(argv: list[str]) -> list[str]:
    """Advertise localhost while the server still listens on every interface.

    Pipecat puts --host into the WebSocket URL and uses wss:// for any host
    other than localhost. Docker must bind 0.0.0.0, and wss://0.0.0.0 is not
    a socket a browser can open.
    """
    out: list[str] = []
    i = 0
    while i < len(argv):
        if argv[i] == "--host" and i + 1 < len(argv) and argv[i + 1] in ("0.0.0.0", "::"):
            out.extend(["--host", "localhost"])
            i += 2
            continue
        out.append(argv[i])
        i += 1
    if "--host" not in out:
        out = ["--host", "localhost", *out]
    return out


def serve(*, extra_route_registrars=()) -> None:
    """Configure FastAPI/Pipecat routes, wrap ASGI security gate, and start uvicorn."""
    import uvicorn

    _run = uvicorn.run

    def _bind_all_interfaces(app, host="127.0.0.1", port=8000, **kwargs):
        from server_security import SecurityGateASGI

        if host in ("localhost", "127.0.0.1"):
            host = "0.0.0.0"
        if java_mode():
            kwargs["access_log"] = False
        return _run(SecurityGateASGI(app, outbound=java_mode() and CALL_DIRECTION == "outbound"),
                    host=host, port=port, **kwargs)

    uvicorn.run = _bind_all_interfaces
    sys.argv = [sys.argv[0], *_browser_host(sys.argv[1:])]

    from dashboard_api import register_dashboard_routes
    from pipecat.runner.run import app, main
    from twilio_recording import register_route

    if java_mode():
        from history_signer import start_signer
        import java_history
        java_history.start()
        if CALL_DIRECTION == "outbound":
            from outbound import start
            start_signer(outbound=start(app))
        else:
            start_signer()
    else:
        register_dashboard_routes(app)
    register_route(app)
    for registrar in extra_route_registrars:
        registrar(app)
    main()


if __name__ == "__main__":
    registrars = ()
    if CALL_DIRECTION == "inbound":
        from inbound.dev_bridge import register_dev_bridge_routes
        from inbound.webhook import register_inbound_routes

        registrars = (register_inbound_routes,) if java_mode() else (register_inbound_routes, register_dev_bridge_routes)
    serve(extra_route_registrars=registrars)
