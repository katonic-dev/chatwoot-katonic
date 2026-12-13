"""Map each Chatwoot conversation to one Katonic session_id.

Kept in memory; when a SQLite path is given the map is also written there so a
restart keeps each conversation's context.
"""

from __future__ import annotations

import sqlite3
import threading


class SessionStore:
    def __init__(self, db_path: str = ""):
        self._mem: dict[str, str] = {}
        self._lock = threading.Lock()
        self._db: sqlite3.Connection | None = None
        if db_path:
            self._db = sqlite3.connect(db_path, check_same_thread=False)
            self._db.execute(
                "CREATE TABLE IF NOT EXISTS sessions (conversation TEXT PRIMARY KEY, session_id TEXT NOT NULL)"
            )
            self._db.commit()
            for key, sid in self._db.execute("SELECT conversation, session_id FROM sessions"):
                self._mem[key] = sid

    @staticmethod
    def key(account_id, conversation_id) -> str:
        return f"{account_id}:{conversation_id}"

    def get(self, key: str) -> str | None:
        return self._mem.get(key)

    def set(self, key: str, session_id: str) -> None:
        with self._lock:
            if self._mem.get(key) == session_id:
                return
            self._mem[key] = session_id
            if self._db is not None:
                self._db.execute(
                    "INSERT INTO sessions (conversation, session_id) VALUES (?, ?) "
                    "ON CONFLICT(conversation) DO UPDATE SET session_id = excluded.session_id",
                    (key, session_id),
                )
                self._db.commit()

    def forget(self, key: str) -> None:
        with self._lock:
            self._mem.pop(key, None)
            if self._db is not None:
                self._db.execute("DELETE FROM sessions WHERE conversation = ?", (key,))
                self._db.commit()

    def close(self) -> None:
        if self._db is not None:
            self._db.close()
            self._db = None
