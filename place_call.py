"""Place an outbound Twilio call that streams audio into the Pipecat agent.

Prefer the dashboard or POST /dialout on the running agent (Chandra-server).
This CLI remains for scripts and uses inline TwiML when DIALOUT_API_URL is unset.

Usage:
    python place_call.py +919870560334 your-tunnel-host.trycloudflare.com

Reads TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN and TWILIO_FROM_NUMBER from
ensue-voice/.env (or the environment). Uses only the standard library unless
DIALOUT_API_URL is set (then POST /dialout).
"""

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

ENV_FILE = Path(__file__).resolve().parent / ".env"
E164 = re.compile(r"^\+[1-9]\d{6,14}$")
HOST = re.compile(r"^[A-Za-z0-9.-]+(?::\d+)?$")


def load_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def twiml_for(host: str, to_number: str) -> str:
    # The agent reads user_phone_number for the call record and the webhook.
    # <Start><Recording> runs during the stream. Twilio records what the phone
    # played and posts the file to /twilio/recording when the call ends.
    safe_host = html.escape(host, quote=True)
    safe_number = html.escape(to_number, quote=True)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        "<Response>\n"
        "  <Start>\n"
        '    <Recording channels="dual" trim="do-not-trim"\n'
        f'               recordingStatusCallback="https://{safe_host}/twilio/recording"\n'
        '               recordingStatusCallbackEvent="completed" />\n'
        "  </Start>\n"
        "  <Connect>\n"
        f'    <Stream url="wss://{safe_host}/ws">\n'
        f'      <Parameter name="user_phone_number" value="{safe_number}" />\n'
        "    </Stream>\n"
        "  </Connect>\n"
        "</Response>"
    )


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print("usage: python place_call.py +E164_NUMBER HOST", file=sys.stderr)
        return 2

    to_number, host = argv[1].strip(), argv[2].strip()
    host = host.removeprefix("https://").removeprefix("wss://").rstrip("/")
    if not E164.match(to_number):
        print("The callee must be E.164, for example +919870560334", file=sys.stderr)
        return 2
    if not HOST.match(host):
        print("HOST must be a bare hostname, for example abc.trycloudflare.com", file=sys.stderr)
        return 2

    env = {**load_env(ENV_FILE), **os.environ}
    sid = env.get("TWILIO_ACCOUNT_SID", "")
    token = env.get("TWILIO_AUTH_TOKEN", "")
    from_number = env.get("TWILIO_FROM_NUMBER", "")
    if not (sid and token and from_number):
        print("Set TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN and TWILIO_FROM_NUMBER in .env", file=sys.stderr)
        return 2
    if not E164.match(from_number):
        print("TWILIO_FROM_NUMBER must be E.164, for example +17402674070", file=sys.stderr)
        return 2

    dialout_api = env.get("DIALOUT_API_URL", "").strip().rstrip("/")
    if dialout_api:
        payload = json.dumps(
            {
                "to_number": to_number,
                "customer_name": "there",
                "company_name": "your team",
            }
        ).encode()
        req = urllib.request.Request(
            f"{dialout_api}/dialout",
            data=payload,
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = json.loads(resp.read().decode())
        except urllib.error.HTTPError as err:
            print(f"Dial-out API refused: HTTP {err.code}", file=sys.stderr)
            print(err.read().decode(errors="replace"), file=sys.stderr)
            return 1
        print(f"Call {data.get('call_sid', '?')} via {dialout_api}")
        return 0

    body = urllib.parse.urlencode(
        {"To": to_number, "From": from_number, "Twiml": twiml_for(host, to_number)}
    ).encode()
    url = f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Calls.json"
    auth = base64.b64encode(f"{sid}:{token}".encode()).decode()
    request = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={
            "Authorization": f"Basic {auth}",
            "Content-Type": "application/x-www-form-urlencoded",
        },
    )

    try:
        with urllib.request.urlopen(request, timeout=30) as resp:
            text = resp.read().decode()
    except urllib.error.HTTPError as err:
        print(f"Twilio refused the call: HTTP {err.code}", file=sys.stderr)
        print(err.read().decode(errors="replace"), file=sys.stderr)
        return 1
    except urllib.error.URLError as err:
        print(f"Could not reach Twilio: {err.reason}", file=sys.stderr)
        return 1

    call_sid = re.search(r'"sid":\s*"(CA[^"]+)"', text)
    status = re.search(r'"status":\s*"([^"]+)"', text)
    print(f"Call {call_sid.group(1) if call_sid else '?'} status: {status.group(1) if status else '?'}")
    print(f"Streaming to wss://{host}/ws")
    print(f"Twilio will save its own recording via https://{host}/twilio/recording")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
