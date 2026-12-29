"""Mock Twilio while exercising the real outbound routes and persistent journal."""

import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient

from history_signer import signing_app
from java_history import History
from outbound import DispatchRequest, Outbound, register_callbacks
from twilio_recording import request_signature

SID = "CA" + "a" * 32
ACCOUNT = "AC" + "b" * 32
TOKEN = "test-dispatch-01234567890123456789"


class OutboundTest(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, TWILIO_ACCOUNT_SID=ACCOUNT, TWILIO_AUTH_TOKEN="fake",
                         TWILIO_PUBLIC_URL="https://testserver", VOICE_WORKER_ID="outbound-test",
                         ELEVENLABS_API_KEY="mock-provider-key", ELEVENLABS_AGENT_ID="unrelated-agent")
        env.start()
        self.addCleanup(env.stop)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name)
        self.api = Mock()
        self.journal = History(self.path, self.api)
        self.worker = Outbound(self.journal)
        self.body = dict(callId=str(uuid4()), tenantId=str(uuid4()), agentId=str(uuid4()), workerId="outbound-test",
                         from_number="+12025550100", to_number="+12025550101", customer_name="Test",
                         runtime=dict(provider="ELEVENLABS", providerAgentId="agent_a", voiceId="voice_a",
                                      language="en", openingMessage="Hello", systemPrompt="Help the caller"))
        self.dispatch = TestClient(signing_app(TOKEN, outbound=self.worker))
        self.headers = {"Authorization": "Bearer " + TOKEN}
        public = FastAPI()
        register_callbacks(public, self.worker)
        self.public = TestClient(public)

    def callback(self, kind="status", signed=True, **fields):
        url = f"/twilio/outbound/{self.body['callId']}/{kind}"
        params = dict(AccountSid=ACCOUNT, CallSid=SID, **fields)
        sig = request_signature("https://testserver" + url, params, "fake") if signed else "wrong"
        return self.public.post(url, data=params, headers={"X-Twilio-Signature": sig})

    def updates(self):
        while self.journal.drain_one():
            pass
        return [entry.args[1] for entry in self.api.update.call_args_list]

    def test_outbound_listener_only_accepts_dispatch_with_runtime_credentials(self):
        for path in ("/internal/agents/provision", "/internal/playback"):
            self.assertEqual(self.dispatch.post(path, json=self.body, headers=self.headers).status_code, 404)
        with patch.dict(os.environ, ELEVENLABS_API_KEY=""):
            self.assertEqual(self.dispatch.post("/dialout", json=self.body, headers=self.headers).status_code, 503)
        self.assertFalse(self.worker.dispatch_one())

    def test_managed_greeting_has_agent_and_company_for_each_call(self):
        body = dict(self.body, company_name="Example Ltd",
                    runtime=dict(self.body["runtime"], agentName="Text",
                                 openingMessage="Hello, this is {{agent_name}} from {{company_name}}."))
        call = DispatchRequest(**body)
        self.assertEqual(call.runtime.greeting_variables(call.company_name),
                         {"agent_name": "Text", "company_name": "Example Ltd"})
        self.assertEqual(call.runtime.greeting_variables(None),
                         {"agent_name": "Text", "company_name": "your team"})
        old_call = DispatchRequest(**self.body)
        self.assertEqual(old_call.runtime.greeting_variables(None)["agent_name"], "your assistant")

    def test_two_calls_resolve_separate_agent_ids_after_restart(self):
        from agent_runtime import conversation_id
        other = dict(self.body, callId=str(uuid4()), agentId=str(uuid4()),
                     runtime=dict(self.body["runtime"], providerAgentId="agent_b", voiceId="voice_b"))
        sid_b = "CA" + "d" * 32
        for body in (self.body, other):
            self.worker.reserve(DispatchRequest(**body))
        with patch("outbound.create_twilio_call", side_effect=[SimpleNamespace(sid=SID), SimpleNamespace(sid=sid_b)]):
            self.worker.dispatch_one()
            self.worker.dispatch_one()
        restarted = Outbound(History(self.path, self.api))
        self.assertEqual(conversation_id(restarted.for_call(SID).runtime), "agent_a")
        self.assertEqual(conversation_id(restarted.for_call(sid_b).runtime), "agent_b")
        self.assertEqual(restarted.for_call(sid_b).runtime.voiceId, "voice_b")
        self.assertEqual(os.environ["ELEVENLABS_AGENT_ID"], "unrelated-agent")

    def test_dispatch_auth_and_durable_dedup(self):
        self.assertEqual(self.dispatch.post("/dialout", json=self.body).status_code, 401)
        self.assertEqual(self.dispatch.post("/dialout", json=self.body,
                                           headers={**self.headers, "Origin": "http://localhost"}).status_code, 401)
        self.assertEqual(self.dispatch.post("/dialout", json=self.body, headers=self.headers).status_code, 202)
        changed = dict(self.body, to_number="+12025550130")
        self.assertEqual(self.dispatch.post("/dialout", json=changed, headers=self.headers).status_code, 409)
        self.assertEqual(self.public.post("/dialout", json=self.body, headers=self.headers).status_code, 404)

        restarted = Outbound(History(self.path, self.api))
        with patch("outbound.create_twilio_call", return_value=SimpleNamespace(sid=SID)) as create:
            self.assertTrue(restarted.dispatch_one())
            restarted.reserve(DispatchRequest(**self.body))
            self.assertFalse(restarted.dispatch_one())
        create.assert_called_once()
        self.assertIn('/recording"', create.call_args.args[4])
        self.assertEqual(self.journal.context(SID).call_id, self.body["callId"])
        self.assertEqual(self.updates(), [{"status": "IN_PROGRESS"}, {"callSid": SID}])

    def test_wallet_limit_is_passed_to_twilio(self):
        call = DispatchRequest(**dict(self.body, maxDurationSeconds=75))
        self.worker.reserve(call)
        with patch("outbound.create_twilio_call", return_value=SimpleNamespace(sid=SID)) as create:
            self.assertTrue(self.worker.dispatch_one())
        self.assertEqual(create.call_args.kwargs["time_limit"], 75)

    def test_signed_callbacks_before_provider_response(self):
        self.worker.reserve(DispatchRequest(**self.body))

        def early_callback(*args, **kwargs):
            self.assertEqual(self.callback(signed=False, CallStatus="ringing").status_code, 403)
            for seq, raw in enumerate(("ringing", "in-progress", "completed"), 1):
                for _ in range(2):
                    self.assertEqual(self.callback(CallStatus=raw, SequenceNumber=str(seq)).status_code, 204)
            return SimpleNamespace(sid=SID)

        with patch("outbound.create_twilio_call", side_effect=early_callback):
            self.assertTrue(self.worker.dispatch_one())
        self.assertEqual([item["status"] for item in self.updates() if "status" in item],
                         ["IN_PROGRESS", "RINGING", "CONNECTED", "COMPLETED"])

    def test_ambiguous_request_never_redials_and_later_callback_recovers(self):
        self.worker.reserve(DispatchRequest(**self.body))
        with patch("outbound.create_twilio_call", side_effect=TimeoutError) as create:
            self.assertTrue(self.worker.dispatch_one())
            restarted = Outbound(History(self.path, self.api))
            restarted.reserve(DispatchRequest(**self.body))
            self.assertFalse(restarted.dispatch_one())
        create.assert_called_once()
        self.assertEqual(self.callback(CallStatus="busy", SequenceNumber="1").status_code, 204)
        updates = self.updates()
        self.assertIn({"failureReason": "TWILIO_DISPATCH_UNCONFIRMED"}, updates)
        self.assertEqual(updates[-1]["status"], "BUSY")

    def test_terminal_status_mappings(self):
        self.worker.reserve(DispatchRequest(**self.body))
        with patch("outbound.create_twilio_call", return_value=SimpleNamespace(sid=SID)):
            self.worker.dispatch_one()
        for seq, status in enumerate(("failed", "canceled", "no-answer", "busy"), 1):
            self.assertEqual(self.callback(CallStatus=status, SequenceNumber=str(seq)).status_code, 204)
        self.assertEqual([item["status"] for item in self.updates() if "providerSequence" in item],
                         ["FAILED", "CANCELED", "NO_ANSWER", "BUSY"])


if __name__ == "__main__":
    unittest.main()

