"""A fake Chatwoot API recorder and a fake Katonic agent."""

from __future__ import annotations

from relay.katonic_client import KatonicError, KatonicReply


class FakeChatwoot:
    def __init__(self, fail_send: bool = False):
        self.calls: list[tuple] = []
        self.fail_send = fail_send

    async def send_message(self, account_id, conversation_id, content):
        if self.fail_send:
            raise RuntimeError("chatwoot down")
        self.calls.append(("message", account_id, conversation_id, content))

    async def set_status(self, account_id, conversation_id, status):
        self.calls.append(("status", account_id, conversation_id, status))

    def messages(self, conversation_id=None):
        return [c[3] for c in self.calls if c[0] == "message" and conversation_id in (None, c[2])]

    def statuses(self):
        return [(c[2], c[3]) for c in self.calls if c[0] == "status"]


class FakeKatonic:
    """Remembers what was said per session, so tests can see which session a turn used."""

    def __init__(self, fail_with: KatonicError | None = None):
        self.fail_with = fail_with
        self.history: dict[str, list[str]] = {}
        self.calls: list[dict] = []

    async def __call__(self, *, text, session_id=None, **kwargs):
        self.calls.append({"text": text, "session_id": session_id, **kwargs})
        if self.fail_with:
            raise self.fail_with
        sid = session_id or f"s{len(self.history) + 1}"
        self.history.setdefault(sid, []).append(text)
        return KatonicReply(text=f"[{sid}] heard {len(self.history[sid])}: {text}",
                            session_id=sid, blocked=False, guardrail=None)
