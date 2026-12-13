import asyncio
import hashlib
import hmac
import json
import time

import httpx
import pytest

from relay.app import create_app, signature_ok
from relay.config import Settings
from relay.handler import Relay
from relay.sessions import SessionStore
from tests import payloads as p
from tests.fakes import FakeChatwoot, FakeKatonic


def build(**overrides):
    settings = Settings(katonic_url="https://k.example", katonic_api_key="k", katonic_agent_id="a",
                        chatwoot_url="https://cw.example", chatwoot_bot_token="t", **overrides)
    cw, kat = FakeChatwoot(), FakeKatonic()
    app = create_app(settings, Relay(settings, cw, kat, SessionStore()))
    client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://relay")
    return app, client, cw


async def drain(app):
    if app.state.tasks:
        await asyncio.gather(*list(app.state.tasks))


async def test_accepts_and_answers_in_background():
    app, client, cw = build()
    r = await client.post("/webhook", json=p.message_created("hello", conv_id=4))
    assert r.status_code == 200 and r.json() == {"status": "accepted"}
    await drain(app)
    assert cw.messages(4) == ["[s1] heard 1: hello"]


async def test_ignored_event_returns_reason():
    app, client, cw = build()
    r = await client.post("/webhook", json=p.message_created("hi", message_type="outgoing"))
    assert r.json() == {"status": "ignore:not incoming"}
    await drain(app)
    assert cw.calls == []


async def test_secret_in_path_or_header():
    app, client, cw = build(webhook_secret="s3cret")
    body = p.message_created("hi")
    assert (await client.post("/webhook", json=body)).status_code == 401
    assert (await client.post("/webhook/wrong", json=body)).status_code == 401
    assert (await client.post("/webhook/s3cret", json=p.message_created("a"))).status_code == 200
    r = await client.post("/webhook", json=p.message_created("b"), headers={"X-Webhook-Token": "s3cret"})
    assert r.status_code == 200
    await drain(app)


async def test_chatwoot_signature_checked():
    app, client, cw = build(chatwoot_signing_secret="botsecret")
    body = json.dumps(p.message_created("hi")).encode()
    ts = str(int(time.time()))
    sig = "sha256=" + hmac.new(b"botsecret", ts.encode() + b"." + body, hashlib.sha256).hexdigest()
    ok = await client.post("/webhook", content=body, headers={
        "Content-Type": "application/json", "X-Chatwoot-Timestamp": ts, "X-Chatwoot-Signature": sig})
    assert ok.status_code == 200
    bad = await client.post("/webhook", content=body, headers={
        "Content-Type": "application/json", "X-Chatwoot-Timestamp": ts, "X-Chatwoot-Signature": "sha256=00"})
    assert bad.status_code == 401
    await drain(app)


def test_signature_rejects_old_timestamp():
    body = b"{}"
    ts = "1000"
    sig = "sha256=" + hmac.new(b"x", b"1000.{}", hashlib.sha256).hexdigest()
    assert signature_ok("x", ts, sig, body, now=1000)
    assert not signature_ok("x", ts, sig, body, now=1000 + 301)


async def test_bad_json_is_400():
    app, client, _ = build()
    r = await client.post("/webhook", content=b"not json", headers={"Content-Type": "application/json"})
    assert r.status_code == 400


def test_settings_from_env():
    s = Settings.from_env({"HANDOFF_PHRASE": "Human, Talk to someone", "KATONIC_TIMEOUT": "30",
                           "REPLY_STATUSES": "pending,open"})
    assert s.handoff_phrases == ["human", "talk to someone"]
    assert s.katonic_timeout == 30.0 and s.reply_statuses == ["pending", "open"]
    assert "KATONIC_API_KEY" in s.missing()


async def test_chatwoot_client_request_shape():
    from relay.chatwoot_client import ChatwootClient, ChatwootError
    seen = []

    def handler(request: httpx.Request):
        seen.append((request.method, request.url.path, request.headers.get("api_access_token"),
                     json.loads(request.content)))
        return httpx.Response(200 if len(seen) < 3 else 401, json={})

    cw = ChatwootClient("https://cw.example/", "bot-token", transport=httpx.MockTransport(handler))
    await cw.send_message(1, 11, "hello")
    await cw.set_status(1, 11, "open")
    with pytest.raises(ChatwootError):
        await cw.send_message(1, 11, "x")
    await cw.aclose()
    assert seen[0] == ("POST", "/api/v1/accounts/1/conversations/11/messages", "bot-token",
                       {"content": "hello", "message_type": "outgoing", "private": False})
    assert seen[1] == ("POST", "/api/v1/accounts/1/conversations/11/toggle_status", "bot-token",
                       {"status": "open"})
