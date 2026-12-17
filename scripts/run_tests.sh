#!/bin/sh
# Every test suite, inside the container:
#   docker compose run --rm -v "${PWD}:/work" -w /work agent sh scripts/run_tests.sh
cd "$(dirname "$0")/.." || exit 1
export PYTHONPATH="$PWD:$PWD/app${PYTHONPATH:+:$PYTHONPATH}"
status=0
for t in test_call_recorder test_call_log test_recording_store test_twilio_recording test_script_flow test_clip_wire test_intent_llm test_elevenlabs_agent test_dialog test_priority_dialog \
         test_send_timing test_send_schedule test_send_lead_stall \
         test_startup_delay test_sarvam_audio test_call_timing \
         test_script_voice test_sarvam_tts test_tts_clip_set test_flow_v4 \
         inbound_agent/test_twiml_and_auth inbound_agent/test_call_startup inbound_agent/test_dev_bridge; do
  echo "== $t"
  mkdir -p "$(dirname "/tmp/$t.log")"
  if ! python -W ignore "tests/$t.py" > "/tmp/$t.log" 2>&1; then
    status=1
    echo "FAILED"
    tail -n 30 "/tmp/$t.log"
  else
    grep -v -e 'Pipecat 1.15' -e SCTP -e ALLOW_MISSING_HI -e '^hi/' "/tmp/$t.log"
  fi
done
exit $status
