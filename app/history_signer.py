"""Private Java-to-worker listener, separate from Twilio's public ASGI app."""

import hmac
import os
import re
import threading
from uuid import UUID

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from pydantic import BaseModel, Field
import uvicorn

import recording_store


class Playback(BaseModel):
    tenantId: UUID
    agentId: UUID
    callId: UUID
    recordingSid: str
    bucket: str
    key: str
    expiresIn: int = Field(ge=1, le=300)


def signing_app(token: str, *, outbound=None) -> FastAPI:
    if len(token) < 32 or token == os.getenv("JAVA_SERVICE_TOKEN"):
        raise ValueError("Configure an independent JAVA_DISPATCH_TOKEN of at least 32 characters")
    app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None)

    def authorize(request: Request, authorization: str = Header(default="")):
        if request.headers.get("origin") or not hmac.compare_digest(authorization.encode(), ("Bearer " + token).encode()):
            raise HTTPException(401)

    if outbound is not None:
        from outbound import register_dispatch_route
        register_dispatch_route(app, authorize, outbound)
        return app

    @app.post("/internal/playback", dependencies=[Depends(authorize)])
    def sign(body: Playback):
        settings = recording_store.s3_playback_settings()
        if not settings:
            raise HTTPException(503)
        expected = (f"tenants/{body.tenantId}/agents/{body.agentId}/calls/{body.callId}"
                    f"/recordings/{body.recordingSid}.wav")
        if (not re.fullmatch(r"RE[0-9a-fA-F]{32}", body.recordingSid)
                or body.key != expected or body.bucket != settings["bucket"]):
            raise HTTPException(403)
        try:
            url = recording_store._client(settings).generate_presigned_url(
                "get_object", Params={"Bucket": body.bucket, "Key": expected}, ExpiresIn=body.expiresIn)
        except Exception:
            raise HTTPException(503) from None
        return {"url": url, "expiresIn": body.expiresIn}

    return app


def start_signer(*, outbound=None):
    app = signing_app(os.environ["JAVA_DISPATCH_TOKEN"], outbound=outbound)
    config = uvicorn.Config(app, host=os.getenv("HISTORY_SIGNER_HOST", "127.0.0.1"),
                            port=int(os.getenv("HISTORY_SIGNER_PORT", "7861")), access_log=False)
    server = uvicorn.Server(config)
    listener = config.bind_socket()
    threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True, name="playback-signer").start()
