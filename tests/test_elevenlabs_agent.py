"""ElevenLabs server messages, without a network call."""

from elevenlabs_agent import is_ulaw, output_sample_rate, server_event


def test_events():
    audio = server_event({
        "type": "audio",
        "audio_event": {"audio_base_64": "aGk=", "event_id": 1},
    })
    assert audio == {"kind": "audio", "audio_b64": "aGk="}

    user = server_event({
        "type": "user_transcript",
        "user_transcription_event": {"user_transcript": "Why should I?"},
    })
    assert user["kind"] == "user" and user["text"] == "Why should I?"

    agent = server_event({
        "type": "agent_response",
        "agent_response_event": {"agent_response": "Here is why."},
    })
    assert agent["kind"] == "agent" and agent["text"] == "Here is why."

    ping = server_event({"type": "ping", "ping_event": {"event_id": 7, "ping_ms": 20}})
    assert ping == {"kind": "ping", "event_id": 7}

    assert server_event({"type": "interruption", "interruption_event": {}})["kind"] == "interruption"
    assert server_event({"type": "conversation_ended"})["kind"] == "end"
    assert server_event({
        "type": "agent_tool_response",
        "agent_tool_response": {"tool_name": "end_call", "tool_call_id": "1", "is_error": False},
    })["kind"] == "end"
    client_end = server_event({
        "type": "client_tool_call",
        "client_tool_call": {"tool_name": "end_call", "tool_call_id": "1"},
    })
    assert client_end["kind"] == "end" and client_end["tool_call_id"] == "1"
    assert server_event({
        "type": "agent_tool_response",
        "agent_tool_response": {"tool_name": "other_tool", "is_error": False},
    })["kind"] == "other"

    ready = server_event({
        "type": "conversation_initiation_metadata",
        "conversation_initiation_metadata_event": {
            "conversation_id": "conv_1",
            "agent_output_audio_format": "pcm_16000",
            "user_input_audio_format": "pcm_16000",
        },
    })
    assert ready["kind"] == "ready"
    assert ready["output_format"] == "pcm_16000"
    assert output_sample_rate(ready["output_format"]) == 16000
    assert output_sample_rate("pcm_8000") == 8000
    assert output_sample_rate("ulaw_8000") == 8000
    assert is_ulaw("ulaw_8000")
    assert not is_ulaw("pcm_16000")
    print("elevenlabs events ok")


if __name__ == "__main__":
    test_events()
