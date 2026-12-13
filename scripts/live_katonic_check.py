"""Live check of the Katonic half, with Chatwoot faked.

Posts Chatwoot-shaped webhook bodies to the relay's real HTTP app (in-process), which calls
the real Katonic API. Chatwoot's API is replaced by a recorder behind the real ChatwootClient.

    py -3 scripts/live_katonic_check.py --env PATH_TO_ENV_FILE --agent AGENT_ID

The env file needs KATONIC_BASE_URL (or KATONIC_URL) and KATONIC_API_KEY. The key is
never printed.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from relay import katonic_client  # noqa: E402
from relay.app import create_app  # noqa: E402
from relay.chatwoot_client import ChatwootClient  # noqa: E402
from relay.config import Settings  # noqa: E402
from relay.handler import Relay  # noqa: E402
from relay.sessions import SessionStore  # noqa: E402
from tests import payloads as p  # noqa: E402


def read_env(path: str) -> dict[str, str]:
    values = {}
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            values[k.strip()] = v.strip().strip('"').strip("'")
    return values


class Recorder:
    def __init__(self):
        self.calls = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append((request.url.path, json.loads(request.content)))
        return httpx.Response(200, json={"id": len(self.calls)})

    def for_conv(self, conv_id):
        return [(path.rsplit("/", 1)[1], body) for path, body in self.calls
                if f"/conversations/{conv_id}/" in path]


async def run(env_file: str, agent_id: str) -> int:
    env = read_env(env_file)
    url = env.get("KATONIC_BASE_URL") or env.get("KATONIC_URL")
    key = env.get("KATONIC_API_KEY")
    if not url or not key:
        print("env file lacks KATONIC_BASE_URL/KATONIC_API_KEY")
        return 2

    async def send(agent: str, events: list[dict]):
        settings = Settings(katonic_url=url, katonic_api_key=key, katonic_agent_id=agent,
                            chatwoot_url="https://chatwoot.invalid", chatwoot_bot_token="fake")
        rec = Recorder()
        chatwoot = ChatwootClient(settings.chatwoot_url, "fake", transport=httpx.MockTransport(rec))
        relay = Relay(settings, chatwoot, katonic_client.chat, SessionStore())
        app = create_app(settings, relay)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://relay") as c:
            for event in events:
                r = await c.post("/webhook", json=event)
                print(f"  POST /webhook conv {event['conversation']['id']} -> {r.status_code} {r.json()}")
                await asyncio.gather(*list(app.state.tasks))  # let each turn finish before the next
        await chatwoot.aclose()
        return rec, relay

    failures = 0
    print("1+2) memory within a conversation, none across conversations")
    rec, relay = await send(agent_id, [
        p.message_created("I am researching content trends about solar panels in Dubai.", conv_id=101),
        p.message_created("Which topic did I say I am researching? Answer in one short sentence.", conv_id=101),
        p.message_created("Which topic did I say I am researching? Answer in one short sentence.", conv_id=202),
    ])
    a = [b["content"] for kind, b in rec.for_conv(101) if kind == "messages"]
    b = [b["content"] for kind, b in rec.for_conv(202) if kind == "messages"]
    for i, text in enumerate(a, 1):
        print(f"  conv 101 reply {i}: {text[:200]!r}")
    for text in b:
        print(f"  conv 202 reply 1: {text[:200]!r}")
    sid_a = relay.sessions.get(SessionStore.key(1, 101))
    sid_b = relay.sessions.get(SessionStore.key(1, 202))
    print(f"  sessions differ: {bool(sid_a and sid_b and sid_a != sid_b)}")
    ok_memory = len(a) == 2 and "solar" in a[1].lower()
    ok_isolated = len(b) == 1 and "solar" not in b[0].lower()
    print(f"  CHECK memory kept in conv 101: {'PASS' if ok_memory else 'FAIL'}")
    print(f"  CHECK conv 202 does not know it: {'PASS' if ok_isolated else 'FAIL'}")
    failures += (not ok_memory) + (not ok_isolated)

    print("3) wrong agent id -> handoff")
    rec, _ = await send("00000000-0000-0000-0000-000000000000",
                        [p.message_created("Hello?", conv_id=303)])
    calls = rec.for_conv(303)
    for kind, body in calls:
        print(f"  chatwoot {kind}: {body}")
    ok_handoff = calls and calls[-1] == ("toggle_status", {"status": "open"})
    print(f"  CHECK handoff to a person: {'PASS' if ok_handoff else 'FAIL'}")
    failures += not ok_handoff
    return 1 if failures else 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--env", required=True)
    ap.add_argument("--agent", required=True)
    args = ap.parse_args()
    import logging
    logging.basicConfig(level=logging.INFO, format="  log %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # keeps request lines out of the output
    sys.exit(asyncio.run(run(args.env, args.agent)))
