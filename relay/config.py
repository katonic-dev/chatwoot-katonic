"""Settings, read once from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass, field


def _bool(value: str | None, default: bool) -> bool:
    if value is None or value.strip() == "":
        return default
    return value.strip().lower() in ("1", "true", "yes", "on")


def _float(value: str | None, default: float) -> float:
    try:
        return float(value) if value not in (None, "") else default
    except ValueError:
        return default


def _list(value: str | None, default: list[str]) -> list[str]:
    if value is None:
        return default
    return [item.strip().lower() for item in value.split(",") if item.strip()]


@dataclass
class Settings:
    katonic_url: str = ""
    katonic_api_key: str = ""
    katonic_agent_id: str = ""
    katonic_timeout: float = 120.0
    katonic_verify_tls: bool = True

    chatwoot_url: str = ""
    chatwoot_bot_token: str = ""
    chatwoot_timeout: float = 15.0

    # Shared secret that must appear in the webhook URL path or the X-Webhook-Token header.
    webhook_secret: str = ""
    # The Agent Bot's own secret from Chatwoot; when set, X-Chatwoot-Signature is checked.
    chatwoot_signing_secret: str = ""

    handoff_phrases: list[str] = field(default_factory=lambda: ["human"])
    handoff_message: str = "Connecting you with a member of our team. Please hold on."
    error_message: str = "Sorry, I could not answer that. A member of our team will reply shortly."
    text_only_message: str = "I can only read text messages. Please type your question."

    reply_statuses: list[str] = field(default_factory=lambda: ["pending"])
    reset_on_resolve: bool = True
    session_db: str = ""  # path to a SQLite file; empty keeps sessions in memory only

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> "Settings":
        e = os.environ if env is None else env
        return cls(
            katonic_url=e.get("KATONIC_URL", "").strip(),
            katonic_api_key=e.get("KATONIC_API_KEY", "").strip(),
            katonic_agent_id=e.get("KATONIC_AGENT_ID", "").strip(),
            katonic_timeout=_float(e.get("KATONIC_TIMEOUT"), 120.0),
            katonic_verify_tls=_bool(e.get("KATONIC_VERIFY_TLS"), True),
            chatwoot_url=e.get("CHATWOOT_URL", "").strip(),
            chatwoot_bot_token=e.get("CHATWOOT_BOT_TOKEN", "").strip(),
            chatwoot_timeout=_float(e.get("CHATWOOT_TIMEOUT"), 15.0),
            webhook_secret=e.get("WEBHOOK_SECRET", "").strip(),
            chatwoot_signing_secret=e.get("CHATWOOT_SIGNING_SECRET", "").strip(),
            handoff_phrases=_list(e.get("HANDOFF_PHRASE"), ["human"]),
            handoff_message=e.get("HANDOFF_MESSAGE") or cls.handoff_message,
            error_message=e.get("ERROR_MESSAGE") or cls.error_message,
            text_only_message=e.get("TEXT_ONLY_MESSAGE") or cls.text_only_message,
            reply_statuses=_list(e.get("REPLY_STATUSES"), ["pending"]),
            reset_on_resolve=_bool(e.get("RESET_ON_RESOLVE"), True),
            session_db=e.get("SESSION_DB", "").strip(),
        )

    def missing(self) -> list[str]:
        required = {
            "KATONIC_URL": self.katonic_url,
            "KATONIC_API_KEY": self.katonic_api_key,
            "KATONIC_AGENT_ID": self.katonic_agent_id,
            "CHATWOOT_URL": self.chatwoot_url,
            "CHATWOOT_BOT_TOKEN": self.chatwoot_bot_token,
        }
        return [name for name, value in required.items() if not value]
