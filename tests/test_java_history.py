import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, Mock, AsyncMock
from uuid import uuid4

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient
import java_history
from java_history import History, progress
from java_api import JavaApi, Identity, DeliveryError
from inbound.webhook import register_inbound_routes
from twilio_recording import request_signature, register_route
from history_signer import signing_app

SID = "CA" + "a"*32
ACCOUNT = "AC" + "b"*32
REC = "RE" + "c"*32


class HistoryTest(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, CALL_HISTORY_MODE="java", TWILIO_ACCOUNT_SID=ACCOUNT,
                         TWILIO_AUTH_TOKEN="test", TWILIO_PUBLIC_URL="https://testserver")
        env.start()
        self.addCleanup(env.stop)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name)
        self.api = Mock()
        self.call = Identity(str(uuid4()), str(uuid4()), str(uuid4()), SID)
        self.api.register.return_value = self.call
        self.history = History(self.path, self.api)
        self.history.remember(self.call)
        instance = patch.object(java_history, "_instance", self.history)
        instance.start()
        self.addCleanup(instance.stop)

    def test_client(self):
        attempts = []
        def handler(req):
            self.assertEqual(req.headers["authorization"], "Bearer test")
            self.assertEqual(req.url.path, "/api/v1/internal/calls")
            attempts.append(req.content)
            if len(attempts) < 3:
                raise httpx.ConnectTimeout("timeout")
            return httpx.Response(403)
        api = JavaApi("http://test", "test", "worker", transport=httpx.MockTransport(handler))
        with self.assertRaises(DeliveryError) as err:
            api.register(dict(CallSid=SID, AccountSid=ACCOUNT, To="+1234"))
        self.assertEqual(err.exception.status, 403)
        self.assertEqual(len(set(attempts)), 1)
        self.assertEqual(len(attempts), 3)

    def test_callbacks(self):
        app = FastAPI()
        register_inbound_routes(app)
        register_route(app, self.path)
        client = TestClient(app)
        data = dict(AccountSid=ACCOUNT, CallSid=SID, To="+1234", From="anonymous")
        for path in ["/twilio/inbound", "/twilio/status", "/twilio/status"]:
            if path.endswith("status"):
                data.update(CallStatus="busy", SequenceNumber="2")
            self.assertEqual(client.post(path, data=data).status_code, 403)
            headers = {"X-Twilio-Signature": request_signature("https://testserver"+path, data, "test")}
            self.assertTrue(client.post(path, data=data, headers=headers).is_success)
        self.history.drain_one()
        self.assertFalse(self.history.drain_one())
        self.assertEqual(self.api.update.call_args.args[1]["status"], "BUSY")
        for key, expected in [("no-answer","NO_ANSWER"),("failed","FAILED"),("canceled","CANCELED"),
                              ("in-progress","CONNECTED"),("completed","COMPLETED")]:
            self.assertEqual(progress({"CallStatus":key})["status"],expected)

    def test_restart(self):
        self.history.turn({"call_sid":SID,"interrupted":True})
        self.history.line(SID,"agent","Hello",1)
        restarted = History(self.path,self.api)
        restarted.line(SID,"user","Hi",2)
        while restarted.drain_one():
            pass
        self.assertTrue(self.api.turn.call_args.args[2]["interrupted"])
        self.assertEqual([c.args[1] for c in self.api.line.call_args_list],[1,2])

    def test_recovery_and_signing(self):
        fields = dict(CallSid=SID, AccountSid=ACCOUNT, RecordingSid=REC, RecordingStatus="completed",
                      RecordingUrl=f"https://api.twilio.com/2010-04-01/Accounts/{ACCOUNT}/Recordings/{REC}")
        self.history.recording(fields)
        self.history.recording(fields)
        self.history.finish(SID, {"transcript":[]})
        self.api.recording.return_value = {"status":"PENDING"}
        storage = Mock()
        storage.put_object.side_effect = [OSError(),None,None]
        config = {"bucket":"private"}
        with patch("recording_store.storage_settings", return_value=config), patch("recording_store._client", return_value=storage), patch("twilio_recording.download_wav",new=AsyncMock(return_value=b"RIFF")):
            self.history.drain_one()
            self.assertTrue(list(self.path.glob("*.wav")))
            recovered = History(self.path,self.api)
            while recovered.drain_one():
                pass
        self.assertFalse(list(self.path.glob("*.wav")))
        self.assertEqual(self.api.archive.call_args.args[2],self.call.root+"/call.json")
        key = self.call.root+"/recordings/"+REC+".wav"
        self.assertEqual(self.api.recording.call_args.args[2]["storageKey"],key)
        client = TestClient(signing_app("x"*40))
        body = dict(tenantId=self.call.tenant_id,agentId=self.call.agent_id,callId=self.call.call_id,
                    recordingSid=REC,bucket="private",key=key,expiresIn=90)
        self.assertEqual(client.post("/internal/playback",json=body).status_code,401)
        headers={"Authorization":"Bearer "+"x"*40}
        with patch("recording_store.s3_playback_settings",return_value=config),patch("recording_store._client",return_value=storage):
            storage.generate_presigned_url.return_value="https://example.test/private"
            self.assertEqual(client.post("/internal/playback",json=body,headers=headers).status_code,200)
            body["key"]="wrong"
            self.assertEqual(client.post("/internal/playback",json=body,headers=headers).status_code,403)


if __name__ == "__main__":
    unittest.main()
