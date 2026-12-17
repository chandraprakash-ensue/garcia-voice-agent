"""Inbound fallback helpers: clip playback without ScriptedIntro and Twilio <Dial> transfer."""

from __future__ import annotations

import asyncio
import html
import os

from loguru import logger


async def play_clip_fallback(
    name: str,
    *,
    clips,
    lang: str,
    clip_wire,
    bridge,
    playback_rate: int,
) -> None:
    """Play a clip directly when ScriptedIntro is absent from Pipeline (PLAY_RECORDINGS=false)."""
    from pipecat.frames.frames import OutputAudioRawFrame

    pcm = clips.get(name, lang)
    if pcm is None:
        return
    if clip_wire is not None:
        ulaw = clips.get_ulaw(name, lang)
        if ulaw:
            ticket = await clip_wire.queue(name, ulaw, lambda: False)
            if ticket is not None:
                await clip_wire.wait_played(ticket, lambda: False, lambda: asyncio.sleep(0))
                return
    await bridge.push_frame(OutputAudioRawFrame(audio=pcm, sample_rate=playback_rate, num_channels=1))
    await asyncio.sleep(len(pcm) / (playback_rate * 2) + 0.2)


async def transfer_to_fallback(
    *,
    fallback_number: str,
    call_sid: str,
    clips,
    lang: str,
    clip_wire,
    bridge,
    playback_rate: int,
) -> bool:
    """Redirect an active Twilio call to INBOUND_FALLBACK_NUMBER via <Dial> when configured."""
    target = fallback_number.strip()
    if not target:
        return False
    sid = os.getenv("TWILIO_ACCOUNT_SID", "").strip()
    token = os.getenv("TWILIO_AUTH_TOKEN", "").strip()
    if not (call_sid and sid and token):
        return False
    from twilio.rest import Client as TwilioClient

    try:
        await play_clip_fallback(
            "transferring",
            clips=clips,
            lang=lang,
            clip_wire=clip_wire,
            bridge=bridge,
            playback_rate=playback_rate,
        )
        safe_num = html.escape(target, quote=True)
        twiml = f'<?xml version="1.0" encoding="UTF-8"?><Response><Dial>{safe_num}</Dial></Response>'
        await asyncio.to_thread(lambda: TwilioClient(sid, token).calls(call_sid).update(twiml=twiml))
        logger.info(f"Transferred call_sid={call_sid} to fallback {target}")
        return True
    except Exception:
        logger.exception("Twilio fallback transfer failed")
        return False
