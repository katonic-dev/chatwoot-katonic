"""HTTP front of the relay.

Chatwoot waits only a few seconds for a bot webhook (WEBHOOK_TIMEOUT, default 5 s in
lib/webhooks/trigger.rb) and opens the conversation to people if the call fails. An agent
can take longer than that, so the relay answers 200 at once and does the work afterwards.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import os
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request

from . import katonic_client
from .chatwoot_client import ChatwootClient
from .config import Settings
from .handler import Relay
from .sessions import SessionStore

log = logging.getLogger("relay")

SIGNATURE_MAX_AGE = 300  # seconds


def signature_ok(secret: str, timestamp: str | None, signature: str | None, body: bytes,
                 now: float | None = None) -> bool:
    """Check X-Chatwoot-Signature: sha256=HMAC-SHA256(secret, "{timestamp}.{raw body}")."""
    if not timestamp or not signature:
        return False
    try:
        if abs((now or time.time()) - int(timestamp)) > SIGNATURE_MAX_AGE:
            return False
    except ValueError:
        return False
    expected = "sha256=" + hmac.new(secret.encode(), timestamp.encode() + b"." + body,
                                    hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)


def create_app(settings: Settings | None = None, relay: Relay | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    tasks: set[asyncio.Task] = set()
    owned: dict[str, object] = {}

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if app.state.relay is None:
            missing = settings.missing()
            if missing:
                raise RuntimeError("Missing settings: " + ", ".join(missing))
            chatwoot = ChatwootClient(settings.chatwoot_url, settings.chatwoot_bot_token,
                                      timeout=settings.chatwoot_timeout)
            sessions = SessionStore(settings.session_db)
            owned.update(chatwoot=chatwoot, sessions=sessions)
            app.state.relay = Relay(settings, chatwoot, katonic_client.chat, sessions)
        yield
        if tasks:
            await asyncio.wait(tasks, timeout=30)
        if "chatwoot" in owned:
            await owned["chatwoot"].aclose()
            owned["sessions"].close()

    app = FastAPI(title="chatwoot-katonic", lifespan=lifespan, docs_url=None, redoc_url=None)
    app.state.relay = relay
    app.state.tasks = tasks

    async def run(payload: dict) -> None:
        try:
            outcome = await app.state.relay.handle(payload)
            log.info("event %s message %s: %s", payload.get("event"), payload.get("id"), outcome)
        except Exception:  # noqa: BLE001
            log.exception("event %s message %s failed", payload.get("event"), payload.get("id"))

    async def receive(request: Request, token: str | None) -> dict:
        if settings.webhook_secret:
            given = token or request.headers.get("x-webhook-token") or ""
            if not hmac.compare_digest(given.encode(), settings.webhook_secret.encode()):
                raise HTTPException(status_code=401, detail="bad token")
        body = await request.body()
        if settings.chatwoot_signing_secret and not signature_ok(
            settings.chatwoot_signing_secret,
            request.headers.get("x-chatwoot-timestamp"),
            request.headers.get("x-chatwoot-signature"),
            body,
        ):
            raise HTTPException(status_code=401, detail="bad signature")
        try:
            payload = json.loads(body)
        except ValueError:
            raise HTTPException(status_code=400, detail="body is not JSON")
        if not isinstance(payload, dict):
            raise HTTPException(status_code=400, detail="body is not a JSON object")

        decision = app.state.relay.classify(payload)
        if decision.startswith("ignore"):
            return {"status": decision}
        task = asyncio.create_task(run(payload))
        tasks.add(task)
        task.add_done_callback(tasks.discard)
        return {"status": "accepted"}

    @app.post("/webhook")
    async def webhook(request: Request):
        return await receive(request, None)

    @app.post("/webhook/{token}")
    async def webhook_with_token(token: str, request: Request):
        return await receive(request, token)

    @app.get("/healthz")
    async def healthz():
        return {"status": "ok"}

    return app


def main() -> None:
    import uvicorn

    logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"),
                        format="%(asctime)s %(levelname)s %(name)s %(message)s")
    uvicorn.run(create_app(), host=os.environ.get("HOST", "0.0.0.0"),
                port=int(os.environ.get("PORT", "8080")), log_level="warning",
                access_log=False)  # the access log would print the secret in /webhook/{token}


if __name__ == "__main__":
    main()
