"""The two Chatwoot API calls the relay needs, made with the Agent Bot's access token.

Create a message:  POST /api/v1/accounts/{account_id}/conversations/{conversation_id}/messages
Change status:     POST /api/v1/accounts/{account_id}/conversations/{conversation_id}/toggle_status
(https://developers.chatwoot.com/api-reference/messages/create-new-message,
 https://developers.chatwoot.com/api-reference/conversations/toggle-status)
"""

from __future__ import annotations

import httpx


class ChatwootError(Exception):
    pass


class ChatwootClient:
    def __init__(self, base_url: str, bot_token: str, *, timeout: float = 15.0,
                 transport: httpx.AsyncBaseTransport | None = None):
        self._base = base_url.strip().rstrip("/")
        self._client = httpx.AsyncClient(
            timeout=timeout,
            transport=transport,
            # api_access_token works on every Chatwoot release that has Agent Bots;
            # newer releases also accept Authorization: Bearer.
            headers={"api_access_token": bot_token, "Accept": "application/json"},
        )

    def _conv(self, account_id: int | str, conversation_id: int | str) -> str:
        return f"{self._base}/api/v1/accounts/{account_id}/conversations/{conversation_id}"

    async def _post(self, url: str, body: dict) -> None:
        try:
            resp = await self._client.post(url, json=body)
        except httpx.HTTPError as exc:
            raise ChatwootError(f"Could not reach Chatwoot: {type(exc).__name__}") from exc
        if resp.status_code >= 400:
            raise ChatwootError(f"Chatwoot refused the call ({resp.status_code})")

    async def send_message(self, account_id, conversation_id, content: str) -> None:
        await self._post(
            f"{self._conv(account_id, conversation_id)}/messages",
            {"content": content, "message_type": "outgoing", "private": False},
        )

    async def set_status(self, account_id, conversation_id, status: str) -> None:
        await self._post(f"{self._conv(account_id, conversation_id)}/toggle_status", {"status": status})

    async def aclose(self) -> None:
        await self._client.aclose()
