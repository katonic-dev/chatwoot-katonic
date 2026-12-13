import pytest

from relay.config import Settings
from relay.handler import Relay
from relay.katonic_client import KatonicError
from relay.sessions import SessionStore
from tests import payloads as p
from tests.fakes import FakeChatwoot, FakeKatonic


def make(katonic=None, chatwoot=None, sessions=None, **overrides):
    settings = Settings(katonic_url="https://k.example", katonic_api_key="k", katonic_agent_id="a",
                        chatwoot_url="https://cw.example", chatwoot_bot_token="t", **overrides)
    chatwoot = chatwoot or FakeChatwoot()
    katonic = katonic or FakeKatonic()
    return Relay(settings, chatwoot, katonic, sessions or SessionStore()), chatwoot, katonic


# ---------- event filter ----------

@pytest.mark.parametrize("payload, expected", [
    (p.message_created("hi"), "reply"),
    (p.message_created("hi", message_type="outgoing"), "ignore:not incoming"),
    (p.message_created("hi", message_type="template"), "ignore:not incoming"),
    (p.message_created("note", private=True), "ignore:private note"),
    (p.message_created("hi", sender=p.bot_sender()), "ignore:not from contact"),
    (p.message_created("hi", status="open"), "ignore:conversation is open"),
    (p.message_created("hi", status="resolved"), "ignore:conversation is resolved"),
    ({**p.message_created("hi"), "event": "message_updated"}, "ignore:event message_updated"),
    ({"event": "webwidget_triggered"}, "ignore:event webwidget_triggered"),
    (p.status_changed(11, "open", "pending"), "ignore:conversation_status_changed"),
    (p.status_changed(11, "resolved"), "reset"),
])
def test_classify(payload, expected):
    relay, _, _ = make()
    assert relay.classify(payload) == expected


async def test_ignored_events_make_no_calls():
    relay, cw, kat = make()
    for payload in (p.message_created("x", message_type="outgoing"), p.message_created("x", private=True),
                    p.message_created("x", status="open"), p.message_created("x", sender=p.bot_sender())):
        assert (await relay.handle(payload)).startswith("ignore")
    assert cw.calls == [] and kat.calls == []


async def test_reply_posts_answer_to_same_conversation():
    relay, cw, kat = make()
    assert await relay.handle(p.message_created("What are your hours?", conv_id=21)) == "replied"
    assert cw.calls == [("message", 1, 21, "[s1] heard 1: What are your hours?")]
    assert kat.calls[0]["agent_id"] == "a" and kat.calls[0]["session_id"] is None


async def test_duplicate_delivery_is_answered_once():
    relay, cw, _ = make()
    payload = p.message_created("hi", msg_id=555)
    assert await relay.handle(payload) == "replied"
    assert await relay.handle(payload) == "ignore:duplicate delivery"
    assert len(cw.messages()) == 1


async def test_reply_statuses_can_include_open():
    relay, cw, _ = make(reply_statuses=["pending", "open"])
    assert await relay.handle(p.message_created("hi", status="open")) == "replied"


# ---------- session mapping ----------

async def test_one_session_per_conversation():
    relay, cw, kat = make()
    await relay.handle(p.message_created("first", conv_id=1))
    await relay.handle(p.message_created("second", conv_id=1))
    await relay.handle(p.message_created("other", conv_id=2))
    assert [c["session_id"] for c in kat.calls] == [None, "s1", None]
    assert cw.messages(1)[-1] == "[s1] heard 2: second"
    assert cw.messages(2) == ["[s2] heard 1: other"]


async def test_resolve_forgets_session():
    relay, _, kat = make()
    await relay.handle(p.message_created("first", conv_id=1))
    assert await relay.handle(p.status_changed(1, "resolved")) == "reset"
    await relay.handle(p.message_created("again", conv_id=1))
    assert kat.calls[-1]["session_id"] is None


async def test_sqlite_store_survives_restart(tmp_path):
    db = str(tmp_path / "sessions.db")
    store = SessionStore(db)
    relay, _, kat = make(sessions=store)
    await relay.handle(p.message_created("first", conv_id=9))
    store.close()

    relay2, _, kat2 = make(katonic=kat, sessions=SessionStore(db))
    await relay2.handle(p.message_created("after restart", conv_id=9))
    assert kat.calls[-1]["session_id"] == "s1"


# ---------- handoff ----------

@pytest.mark.parametrize("text", ["human", "Human please", "can I talk to a HUMAN?"])
async def test_handoff_phrase(text):
    relay, cw, kat = make()
    assert await relay.handle(p.message_created(text, conv_id=5)) == "handoff:phrase"
    assert kat.calls == []
    assert cw.calls == [("message", 1, 5, relay.s.handoff_message), ("status", 1, 5, "open")]


async def test_handoff_phrase_is_whole_word_and_configurable():
    relay, cw, _ = make(handoff_phrases=["agent", "talk to someone"])
    assert await relay.handle(p.message_created("is this humane?")) == "replied"
    assert await relay.handle(p.message_created("I want to talk to someone", conv_id=6)) == "handoff:phrase"
    assert ("status", 1, 6, "open") in cw.calls


@pytest.mark.parametrize("status", [401, 403, 404, 429, 500])
async def test_katonic_error_hands_off(status):
    relay, cw, _ = make(katonic=FakeKatonic(KatonicError("no", status=status)))
    assert await relay.handle(p.message_created("hi", conv_id=8)) == f"handoff:error {status}"
    assert cw.calls == [("message", 1, 8, relay.s.error_message), ("status", 1, 8, "open")]


async def test_timeout_hands_off():
    relay, cw, _ = make(katonic=FakeKatonic(KatonicError("Katonic did not answer in time")))
    assert await relay.handle(p.message_created("hi", conv_id=8)) == "handoff:error"
    assert cw.statuses() == [(8, "open")]


async def test_handoff_still_opens_when_notice_fails():
    relay, cw, _ = make(chatwoot=FakeChatwoot(fail_send=True), katonic=FakeKatonic(KatonicError("x", status=404)))
    await relay.handle(p.message_created("hi", conv_id=8))
    assert cw.statuses() == [(8, "open")]


async def test_empty_text_gets_text_only_notice():
    relay, cw, kat = make()
    assert await relay.handle(p.message_created("", conv_id=3)) == "text only notice"
    assert kat.calls == [] and cw.messages() == [relay.s.text_only_message]
