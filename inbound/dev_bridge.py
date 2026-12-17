"""Dev-only test helper: ring a developer phone and bridge to the US inbound number.

Because callers outside the US/Canada (e.g., from +91 in India) often cannot
dial +1 8xx toll-free numbers directly, this helper initiates an outbound Twilio
call from your existing Twilio US local number (`From`) to your personal phone
(`To`), and on answer executes `<Dial callerId=...><Number>+18xx...</Number></Dial>`
to connect you straight into your inbound Twilio voice agent.

CLI usage (from ensue-voice/):
    python -m inbound.dev_bridge +919870560334 +18005550100 --from +17402674070
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import html
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Callable

from fastapi import Depends, HTTPException
from loguru import logger
from pydantic import BaseModel

_INBOUND_DIR = Path(__file__).resolve().parent
_PROJECT_ROOT = _INBOUND_DIR.parent
_APP_DIR = _PROJECT_ROOT / "app"
for _p in (str(_PROJECT_ROOT), str(_APP_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from dashboard_api import require_admin  # noqa: E402
from inbound.config import runtime_environment  # noqa: E402

E164_RE = re.compile(r"^\+[1-9]\d{6,14}$")
DEFAULT_ANNOUNCE = "Connecting you to the inbound voice agent."


class DevBridgeRequest(BaseModel):
    phone_number: str
    target_number: str | None = None
    from_number: str | None = None
    announce: str = DEFAULT_ANNOUNCE


class DevBridgeResponse(BaseModel):
    call_sid: str
    status: str
    to_number: str
    from_number: str
    target_number: str


def dev_bridge_enabled() -> bool:
    """Enable the Indian-phone test bridge only in development mode.

    Controlled by ENVIRONMENT / ENVIROMENT (`development` vs `production`). An
    explicit ENABLE_DEV_BRIDGE=false disables it even in development; an
    explicit ENABLE_DEV_BRIDGE=true allows enabling in custom setups.
    """
    override = os.getenv("ENABLE_DEV_BRIDGE", "").strip().lower()
    if override in ("0", "false", "no", "off"):
        return False
    if override in ("1", "true", "yes", "on"):
        return True
    return runtime_environment() == "development"


def _load_env_files() -> None:
    try:
        from dotenv import load_dotenv
    except Exception:
        return
    for env_file in (_INBOUND_DIR / ".env", _PROJECT_ROOT / ".env.inbound", _PROJECT_ROOT / ".env"):
        if env_file.is_file():
            load_dotenv(env_file, override=False)


def build_bridge_twiml(
    target_number: str,
    *,
    caller_id: str = "",
    announce: str = DEFAULT_ANNOUNCE,
) -> str:
    """Return TwiML that bridges the answered leg to `target_number`."""
    target = target_number.strip()
    if not E164_RE.match(target):
        raise ValueError(f"target_number must be E.164 (e.g. +18005550100), got {target_number!r}")

    safe_target = html.escape(target, quote=True)
    dial_attrs = 'answerOnBridge="true"'
    if caller_id.strip():
        cid = caller_id.strip()
        if not E164_RE.match(cid):
            raise ValueError(f"caller_id / from_number must be E.164, got {caller_id!r}")
        dial_attrs = f'callerId="{html.escape(cid, quote=True)}" {dial_attrs}'

    say_block = ""
    cue = announce.strip()
    if cue:
        say_block = f"  <Say>{html.escape(cue)}</Say>\n"

    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        "<Response>\n"
        f"{say_block}"
        f"  <Dial {dial_attrs}>\n"
        f"    <Number>{safe_target}</Number>\n"
        "  </Dial>\n"
        "</Response>"
    )


def _default_from_number() -> str:
    for env_key in ("DEV_BRIDGE_FROM_NUMBER", "TWILIO_FROM_NUMBER"):
        val = os.getenv(env_key, "").strip()
        if val:
            return val
    return ""


def _default_target_number() -> str:
    for env_key in ("TWILIO_INBOUND_NUMBER", "INBOUND_TEST_TARGET_NUMBER"):
        val = os.getenv(env_key, "").strip()
        if val:
            return val
    return ""


def _post_twilio_call(account_sid: str, auth_token: str, form: dict[str, str]) -> dict[str, object]:
    url = f"https://api.twilio.com/2010-04-01/Accounts/{urllib.parse.quote(account_sid)}/Calls.json"
    body = urllib.parse.urlencode(form).encode("utf-8")
    auth = base64.b64encode(f"{account_sid}:{auth_token}".encode("utf-8")).decode("ascii")
    req = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={
            "Authorization": f"Basic {auth}",
            "Content-Type": "application/x-www-form-urlencoded",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        detail = err.read().decode(errors="replace")
        raise RuntimeError(f"Twilio API HTTP {err.code}: {detail}") from err
    except urllib.error.URLError as err:
        raise RuntimeError(f"Could not reach Twilio API: {err.reason}") from err


def place_dev_bridge_call(
    *,
    phone_number: str,
    target_number: str = "",
    from_number: str = "",
    announce: str = DEFAULT_ANNOUNCE,
    account_sid: str = "",
    auth_token: str = "",
    post_fn: Callable[[str, str, dict[str, str]], dict[str, object]] | None = None,
) -> dict[str, str]:
    """Call `phone_number` from `from_number` and bridge on answer to `target_number`."""
    if not dev_bridge_enabled():
        raise RuntimeError(
            "Inbound dev bridge is disabled when ENVIRONMENT=production. "
            "Call your inbound number directly, or set ENVIRONMENT=development for dev bridge testing."
        )

    to_num = phone_number.strip()
    if not E164_RE.match(to_num):
        raise ValueError(f"phone_number must be E.164 (e.g. +919870560334), got {phone_number!r}")

    target_num = (target_number or _default_target_number()).strip()
    if not target_num:
        raise ValueError("Pass target_number or set TWILIO_INBOUND_NUMBER / INBOUND_TEST_TARGET_NUMBER")
    if not E164_RE.match(target_num):
        raise ValueError(f"target_number must be E.164 (e.g. +18005550100), got {target_num!r}")

    from_num = (from_number or _default_from_number()).strip()
    if not from_num:
        raise ValueError("Pass from_number or set DEV_BRIDGE_FROM_NUMBER / TWILIO_FROM_NUMBER (US local DID)")
    if not E164_RE.match(from_num):
        raise ValueError(f"from_number must be E.164 (e.g. +17402674070), got {from_num!r}")

    if target_num == from_num:
        logger.warning(
            f"Dev bridge target_number matches from_number ({from_num}); "
            "using two distinct Twilio numbers (US local -> US toll-free) is recommended."
        )

    sid = (account_sid or os.getenv("TWILIO_ACCOUNT_SID", "")).strip()
    token = (auth_token or os.getenv("TWILIO_AUTH_TOKEN", "")).strip()
    if not (sid and token):
        raise ValueError("Missing TWILIO_ACCOUNT_SID or TWILIO_AUTH_TOKEN")

    twiml = build_bridge_twiml(target_num, caller_id=from_num, announce=announce)
    sender = post_fn or _post_twilio_call
    data = sender(sid, token, {"To": to_num, "From": from_num, "Twiml": twiml})

    call_sid = str(data.get("sid") or "")
    status = str(data.get("status") or "queued")
    logger.info(
        f"Dev bridge call initiated call_sid={call_sid} phone={to_num} from={from_num} target={target_num}"
    )
    return {
        "call_sid": call_sid,
        "status": status,
        "to_number": to_num,
        "from_number": from_num,
        "target_number": target_num,
    }


def register_dev_bridge_routes(app) -> None:
    """Register POST /dev/inbound-bridge only when ENABLE_DEV_BRIDGE=true."""
    if not dev_bridge_enabled():
        return

    @app.post("/dev/inbound-bridge", response_model=DevBridgeResponse)
    async def trigger_dev_bridge(
        payload: DevBridgeRequest,
        _: None = Depends(require_admin),
    ) -> DevBridgeResponse:
        try:
            res = await asyncio.to_thread(
                place_dev_bridge_call,
                phone_number=payload.phone_number,
                target_number=payload.target_number or "",
                from_number=payload.from_number or "",
                announce=payload.announce,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            logger.exception("Dev bridge call failed")
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        return DevBridgeResponse(**res)


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m inbound.dev_bridge",
        description="Call your phone from a Twilio US local number and bridge on answer to your US toll-free/inbound number.",
    )
    parser.add_argument("phone_number", help="Your phone number to ring in E.164 format (e.g. +919870560334)")
    parser.add_argument(
        "target_number",
        nargs="?",
        default="",
        help="Destination Twilio US toll-free or local inbound number in E.164 (default: TWILIO_INBOUND_NUMBER)",
    )
    parser.add_argument(
        "--from",
        dest="from_number",
        default="",
        help="Caller ID Twilio US local number in E.164 (default: DEV_BRIDGE_FROM_NUMBER or TWILIO_FROM_NUMBER)",
    )
    parser.add_argument(
        "--prompt",
        default=DEFAULT_ANNOUNCE,
        help="Short spoken prompt before <Dial> connects (ignored with --no-prompt)",
    )
    parser.add_argument(
        "--no-prompt",
        action="store_true",
        help="Skip the spoken cue and connect immediately on answer",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    _load_env_files()
    args = _parse_args(argv)
    announce = "" if args.no_prompt else args.prompt
    try:
        res = place_dev_bridge_call(
            phone_number=args.phone_number,
            target_number=args.target_number,
            from_number=args.from_number,
            announce=announce,
        )
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    print(f"Call {res['call_sid'] or '?'} status: {res['status']}")
    print(f"Ringing {res['to_number']} from {res['from_number']}")
    print(f"On answer -> bridging to inbound number {res['target_number']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
