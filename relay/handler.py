"""Decide what to do with one Chatwoot Agent Bot event, and do it.

Payload shapes follow Chatwoot's source (develop branch):
- app/listeners/agent_bot_listener.rb  - which events reach a bot
- app/models/message.rb#webhook_data   - message_created body: event, id, content,
  message_type ("incoming"/"outgoing"/"template"), private, sender, conversation, account
- app/presenters/conversations/event_data_presenter.rb#webhook_data - conversation body:
  id (the display id used in API paths), status ("open"/"resolved"/"pending"/"snoozed")
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections import OrderedDict
from typing import Any, Awaitable, Callable, Protocol

from .config import Settings
from .katonic_client import KatonicError, KatonicReply
from .sessions import SessionStore

log = logging.getLogger("relay")

KatonicChat = Callable[..., Awaitable[KatonicReply]]


class ChatwootAPI(Protocol):
    async def send_message(self, account_id, conversation_id, content: str) -> None: ...
    async def set_status(self, account_id, conversation_id, status: str) -> None: ...


def _phrase_pattern(phrases: list[str]) -> re.Pattern | None:
    if not phrases:
        return None
    return re.compile(r"\b(" + "|".join(re.escape(p) for p in phrases) + r")\b", re.IGNORECASE)


class Relay:
    def __init__(self, settings: Settings, chatwoot: ChatwootAPI, katonic_chat: KatonicChat,
                 sessions: SessionStore):
        self.s = settings
        self.chatwoot = chatwoot
        self.katonic_chat = katonic_chat
        self.sessions = sessions
        self._handoff = _phrase_pattern(settings.handoff_phrases)
        self._locks: dict[str, asyncio.Lock] = {}
        self._seen: OrderedDict[str, None] = OrderedDict()  # recent message ids, against retries

    # ---------- filtering ----------

    def classify(self, payload: dict[str, Any]) -> str:
        """Return 'reply', 'reset', or 'ignore:<reason>'."""
        event = payload.get("event")
        if event in ("conversation_resolved", "conversation_status_changed"):
            if self.s.reset_on_resolve and payload.get("status") == "resolved":
                return "reset"
            return f"ignore:{event}"
        if event != "message_created":
            return f"ignore:event {event}"
        if payload.get("message_type") not in ("incoming", 0):
            return "ignore:not incoming"
        if payload.get("private"):
            return "ignore:private note"
        sender = payload.get("sender") or {}
        if sender.get("type") in ("agent_bot", "user"):
            return "ignore:not from contact"
        conversation = payload.get("conversation") or {}
        status = str(conversation.get("status") or "").lower()
        if status not in self.s.reply_statuses:
            return f"ignore:conversation is {status or 'unknown'}"
        if conversation.get("id") is None or (payload.get("account") or {}).get("id") is None:
            return "ignore:no conversation or account id"
        return "reply"

    def _first_time(self, payload: dict[str, Any]) -> bool:
        msg_id = payload.get("id")
        if msg_id is None:
            return True
        key = f"{(payload.get('account') or {}).get('id')}:{msg_id}"
        if key in self._seen:
            return False
        self._seen[key] = None
        while len(self._seen) > 2000:
            self._seen.popitem(last=False)
        return True

    # ---------- actions ----------

    async def handle(self, payload: dict[str, Any]) -> str:
        decision = self.classify(payload)
        if decision == "reset":
            account_id = (payload.get("account") or {}).get("id")
            self.sessions.forget(SessionStore.key(account_id, payload.get("id")))
            return "reset"
        if decision != "reply":
            return decision
        if not self._first_time(payload):
            return "ignore:duplicate delivery"

        account_id = payload["account"]["id"]
        conversation_id = payload["conversation"]["id"]
        key = SessionStore.key(account_id, conversation_id)
        lock = self._locks.setdefault(key, asyncio.Lock())
        async with lock:  # one turn at a time per conversation, so replies stay in order
            return await self._turn(account_id, conversation_id, key, payload)

    async def _turn(self, account_id, conversation_id, key: str, payload: dict[str, Any]) -> str:
        text = (payload.get("content") or "").strip()
        if not text:
            await self.chatwoot.send_message(account_id, conversation_id, self.s.text_only_message)
            return "text only notice"

        if self._handoff and self._handoff.search(text):
            await self._hand_off(account_id, conversation_id, self.s.handoff_message)
            return "handoff:phrase"

        try:
            reply = await self.katonic_chat(
                base_url=self.s.katonic_url,
                api_key=self.s.katonic_api_key,
                agent_id=self.s.katonic_agent_id,
                text=text,
                session_id=self.sessions.get(key),
                timeout=self.s.katonic_timeout,
                verify_tls=self.s.katonic_verify_tls,
            )
        except KatonicError as exc:
            log.warning("conversation %s: %s; handing off", key, exc)
            await self._hand_off(account_id, conversation_id, self.s.error_message)
            return f"handoff:error {exc.status or ''}".rstrip()

        if reply.session_id:
            self.sessions.set(key, reply.session_id)
        if not reply.text.strip():
            await self._hand_off(account_id, conversation_id, self.s.error_message)
            return "handoff:empty answer"

        await self.chatwoot.send_message(account_id, conversation_id, reply.text)
        return "replied (guardrail)" if reply.blocked else "replied"

    async def _hand_off(self, account_id, conversation_id, message: str) -> None:
        # Open the conversation even if the notice could not be posted, so a person still sees it.
        if message:
            try:
                await self.chatwoot.send_message(account_id, conversation_id, message)
            except Exception as exc:  # noqa: BLE001
                log.warning("could not post the handoff notice: %s", exc)
        await self.chatwoot.set_status(account_id, conversation_id, "open")
