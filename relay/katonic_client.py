"""Minimal client for the Katonic public chat endpoint.

    POST {base_url}/public/v1/chat
    Authorization: Bearer <Katonic API key>
    {"agent_id": "...", "messages": [{"role": "user", "content": "..."}],
     "session_id": "<optional, continues a conversation>"}
  -> {"message": {"role": "assistant", "content": "..."}, "session_id": "...",
      "blocked": false, "guardrail": {...}}
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import httpx


class KatonicError(Exception):
    def __init__(self, message: str, *, status: int | None = None, retryable: bool = False):
        super().__init__(message)
        self.status = status
        self.retryable = retryable


@dataclass
class KatonicReply:
    text: str
    session_id: str | None
    blocked: bool
    guardrail: dict[str, Any] | None


def _detail(resp: httpx.Response) -> str:
    """Pull a readable reason out of an error body without echoing the whole body."""
    try:
        body = resp.json()
    except ValueError:
        return (resp.text or "").strip()[:300]
    if isinstance(body, dict):
        for key in ("detail", "message", "error"):
            value = body.get(key)
            if isinstance(value, dict):
                value = value.get("message") or value.get("code")
            if value:
                return str(value)[:300]
    return str(body)[:300]


async def chat(
    *,
    base_url: str,
    api_key: str,
    agent_id: str,
    text: str,
    session_id: str | None = None,
    timeout: float = 120.0,
    verify_tls: bool = True,
) -> KatonicReply:
    base = (base_url or "").strip().rstrip("/")
    if not base.startswith(("http://", "https://")):
        raise KatonicError("Katonic URL must start with http:// or https://")
    if not api_key:
        raise KatonicError("Katonic API key is not set")
    if not agent_id:
        raise KatonicError("Katonic agent ID is not set")

    body: dict[str, Any] = {
        "agent_id": agent_id.strip(),
        "messages": [{"role": "user", "content": text}],
    }
    if session_id:
        body["session_id"] = session_id

    try:
        async with httpx.AsyncClient(timeout=timeout, verify=verify_tls) as client:
            resp = await client.post(
                f"{base}/public/v1/chat",
                json=body,
                headers={"Authorization": f"Bearer {api_key.strip()}"},
            )
    except httpx.TimeoutException as exc:
        raise KatonicError("Katonic did not answer in time", retryable=True) from exc
    except httpx.HTTPError as exc:
        raise KatonicError(f"Could not reach Katonic: {type(exc).__name__}", retryable=True) from exc

    if resp.status_code >= 400:
        raise KatonicError(
            f"Katonic refused the call ({resp.status_code}): {_detail(resp)}",
            status=resp.status_code,
            retryable=resp.status_code in (409, 429, 502, 503, 504),
        )

    try:
        data = resp.json()
    except ValueError as exc:
        raise KatonicError("Katonic returned a reply that is not JSON") from exc

    message = data.get("message") if isinstance(data, dict) else None
    content = (message or {}).get("content") if isinstance(message, dict) else None
    return KatonicReply(
        text=content or "",
        session_id=data.get("session_id"),
        blocked=bool(data.get("blocked")),
        guardrail=data.get("guardrail") if isinstance(data.get("guardrail"), dict) else None,
    )
