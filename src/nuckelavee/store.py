from __future__ import annotations

import os
import secrets
import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional


@dataclass
class OAuthTokenRecord:
    access_token: str
    refresh_token: str
    client_id: str
    expires_at: int


@dataclass
class STCallbackRecord:
    connector_token: str
    callback_access_token: str
    callback_refresh_token: str
    expires_at: int
    oauth_token_url: str
    state_callback_url: str


class SQLiteStore:
    """Persistent SQLite storage for OAuth2 tokens and SmartThings proactive callback credentials."""

    def __init__(self, db_path: str | Path):
        self.db_path = str(db_path)
        if self.db_path != ":memory:":
            parent = os.path.dirname(os.path.abspath(self.db_path))
            if parent:
                os.makedirs(parent, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock, self._conn:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS oauth_codes (
                    code TEXT PRIMARY KEY,
                    client_id TEXT NOT NULL,
                    redirect_uri TEXT NOT NULL,
                    expires_at INTEGER NOT NULL
                );

                CREATE TABLE IF NOT EXISTS oauth_tokens (
                    access_token TEXT PRIMARY KEY,
                    refresh_token TEXT UNIQUE NOT NULL,
                    client_id TEXT NOT NULL,
                    expires_at INTEGER NOT NULL,
                    created_at INTEGER NOT NULL
                );

                CREATE TABLE IF NOT EXISTS st_callbacks (
                    connector_token TEXT PRIMARY KEY,
                    callback_access_token TEXT NOT NULL,
                    callback_refresh_token TEXT NOT NULL,
                    expires_at INTEGER NOT NULL,
                    oauth_token_url TEXT NOT NULL,
                    state_callback_url TEXT NOT NULL,
                    updated_at INTEGER NOT NULL
                );
                """
            )

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def create_auth_code(self, client_id: str, redirect_uri: str, ttl_sec: int = 300) -> str:
        code = secrets.token_urlsafe(32)
        now = int(time.time())
        with self._lock, self._conn:
            self._conn.execute("DELETE FROM oauth_codes WHERE expires_at < ?", (now,))
            self._conn.execute(
                "INSERT INTO oauth_codes (code, client_id, redirect_uri, expires_at) VALUES (?, ?, ?, ?)",
                (code, client_id, redirect_uri, now + ttl_sec),
            )
        return code

    def consume_auth_code(self, code: str, client_id: str, redirect_uri: str) -> bool:
        now = int(time.time())
        with self._lock, self._conn:
            row = self._conn.execute(
                "SELECT client_id, redirect_uri, expires_at FROM oauth_codes WHERE code = ?",
                (code,),
            ).fetchone()
            self._conn.execute("DELETE FROM oauth_codes WHERE code = ?", (code,))
            if not row:
                return False
            if row["expires_at"] < now:
                return False
            if row["client_id"] != client_id:
                return False
            if redirect_uri and row["redirect_uri"] != redirect_uri:
                return False
            return True

    def issue_oauth_tokens(
        self, client_id: str, ttl_sec: int = 30 * 24 * 3600
    ) -> OAuthTokenRecord:
        now = int(time.time())
        access_token = secrets.token_urlsafe(36)
        refresh_token = secrets.token_urlsafe(36)
        expires_at = now + ttl_sec
        with self._lock, self._conn:
            self._conn.execute(
                """
                INSERT INTO oauth_tokens (access_token, refresh_token, client_id, expires_at, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (access_token, refresh_token, client_id, expires_at, now),
            )
        return OAuthTokenRecord(
            access_token=access_token,
            refresh_token=refresh_token,
            client_id=client_id,
            expires_at=expires_at,
        )

    def refresh_oauth_tokens(
        self, refresh_token: str, client_id: str, ttl_sec: int = 30 * 24 * 3600
    ) -> Optional[OAuthTokenRecord]:
        with self._lock, self._conn:
            row = self._conn.execute(
                "SELECT access_token, client_id FROM oauth_tokens WHERE refresh_token = ?",
                (refresh_token,),
            ).fetchone()
            if not row or row["client_id"] != client_id:
                return None
            old_access = row["access_token"]
            new_rec = self.issue_oauth_tokens(client_id=client_id, ttl_sec=ttl_sec)
            # Re-point any active SmartThings callback subscription to the new connector token
            self._conn.execute(
                "UPDATE st_callbacks SET connector_token = ? WHERE connector_token = ?",
                (new_rec.access_token, old_access),
            )
            self._conn.execute("DELETE FROM oauth_tokens WHERE access_token = ?", (old_access,))
            return new_rec

    def validate_access_token(self, access_token: str) -> str:
        """Return 'ok', 'expired', or 'invalid'."""
        if not access_token:
            return "invalid"
        now = int(time.time())
        with self._lock:
            row = self._conn.execute(
                "SELECT expires_at FROM oauth_tokens WHERE access_token = ?",
                (access_token,),
            ).fetchone()
            if not row:
                return "invalid"
            if row["expires_at"] < now:
                return "expired"
            return "ok"

    def revoke_by_access_token(self, access_token: str) -> None:
        with self._lock, self._conn:
            self._conn.execute("DELETE FROM st_callbacks WHERE connector_token = ?", (access_token,))
            self._conn.execute("DELETE FROM oauth_tokens WHERE access_token = ?", (access_token,))

    def upsert_st_callback(self, rec: STCallbackRecord) -> None:
        now = int(time.time())
        with self._lock, self._conn:
            self._conn.execute(
                """
                INSERT INTO st_callbacks (
                    connector_token, callback_access_token, callback_refresh_token,
                    expires_at, oauth_token_url, state_callback_url, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(connector_token) DO UPDATE SET
                    callback_access_token = excluded.callback_access_token,
                    callback_refresh_token = excluded.callback_refresh_token,
                    expires_at = excluded.expires_at,
                    oauth_token_url = excluded.oauth_token_url,
                    state_callback_url = excluded.state_callback_url,
                    updated_at = excluded.updated_at
                """,
                (
                    rec.connector_token,
                    rec.callback_access_token,
                    rec.callback_refresh_token,
                    rec.expires_at,
                    rec.oauth_token_url,
                    rec.state_callback_url,
                    now,
                ),
            )

    def list_st_callbacks(self) -> List[STCallbackRecord]:
        with self._lock:
            rows = self._conn.execute("SELECT * FROM st_callbacks").fetchall()
            return [
                STCallbackRecord(
                    connector_token=r["connector_token"],
                    callback_access_token=r["callback_access_token"],
                    callback_refresh_token=r["callback_refresh_token"],
                    expires_at=int(r["expires_at"]),
                    oauth_token_url=r["oauth_token_url"],
                    state_callback_url=r["state_callback_url"],
                )
                for r in rows
            ]

    def delete_st_callback(self, connector_token: str) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                "DELETE FROM st_callbacks WHERE connector_token = ?",
                (connector_token,),
            )
