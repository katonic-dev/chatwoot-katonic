"""Chatwoot Agent Bot event bodies, shaped after Chatwoot's source (develop branch):

- message_created: app/models/message.rb#webhook_data merged with {"event": ...}
  by app/listeners/agent_bot_listener.rb
- conversation part: app/presenters/conversations/event_data_presenter.rb#webhook_data
- sender (contact): app/models/contact.rb#webhook_data; (bot): app/models/agent_bot.rb#webhook_data
- conversation_status_changed: conversation webhook_data + event + changed_attributes
"""

from __future__ import annotations

import itertools

_ids = itertools.count(1000)

ACCOUNT = {"id": 1, "name": "Acme Support"}


def conversation(conv_id: int, status: str = "pending") -> dict:
    return {
        "additional_attributes": {"browser": {"browser_name": "Chrome"}, "referer": "https://acme.example/help"},
        "can_reply": True,
        "channel": "Channel::WebWidget",
        "contact_inbox": {"id": 7, "contact_id": 42, "inbox_id": 3, "source_id": "abc-123"},
        "id": conv_id,
        "inbox_id": 3,
        "messages": [],
        "labels": [],
        "meta": {"sender": {"id": 42, "name": "Dana", "type": "contact"}, "assignee": None},
        "status": status,
        "custom_attributes": {},
        "snoozed_until": None,
        "unread_count": 1,
        "first_reply_created_at": None,
        "priority": None,
        "waiting_since": 1765620000,
        "agent_last_seen_at": 0,
        "contact_last_seen_at": 0,
        "last_activity_at": 1765620000,
        "timestamp": 1765620000,
        "created_at": 1765620000,
        "updated_at": 1765620000.1,
        "account": ACCOUNT,
    }


def contact() -> dict:
    return {
        "account": ACCOUNT,
        "additional_attributes": {},
        "avatar": "",
        "custom_attributes": {},
        "email": None,
        "id": 42,
        "identifier": None,
        "name": "Dana",
        "phone_number": "+971500000000",
        "thumbnail": "",
        "blocked": False,
        "contact_type": "visitor",
    }


def message_created(text: str, conv_id: int = 11, *, message_type: str = "incoming",
                    private: bool = False, status: str = "pending", sender: dict | None = None,
                    msg_id: int | None = None) -> dict:
    return {
        "event": "message_created",
        "account": ACCOUNT,
        "additional_attributes": {},
        "content_attributes": {},
        "content_type": "text",
        "content": text,
        "conversation": conversation(conv_id, status),
        "created_at": "2026-12-13T10:00:00.000Z",
        "id": msg_id if msg_id is not None else next(_ids),
        "inbox": {"id": 3, "name": "Website"},
        "message_type": message_type,
        "private": private,
        "sender": sender if sender is not None else contact(),
        "source_id": None,
        "status": "sent",
    }


def bot_sender() -> dict:
    return {"id": 5, "name": "Katonic", "type": "agent_bot"}


def status_changed(conv_id: int, status: str, previous: str = "open") -> dict:
    body = conversation(conv_id, status)
    body.update(event="conversation_status_changed",
                changed_attributes=[{"status": {"current_value": status, "previous_value": previous}}])
    return body
