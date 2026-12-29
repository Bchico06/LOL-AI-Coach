"""Lightweight SQLite persistence for match and coaching advice history."""

from __future__ import annotations

import sqlite3
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from backend.domain.advice import CoachingAdvice


class CoachDatabase:
    """Thread-safe SQLite store for match sessions and emitted advice logs."""

    def __init__(self, db_path: str | Path = "logs/coach_history.db") -> None:
        """Open (or create) the SQLite database and initialize schema."""
        self._db_path = str(db_path)
        self._lock = threading.Lock()
        if self._db_path != ":memory:":
            Path(self._db_path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(
            self._db_path,
            check_same_thread=False,
        )
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        """Create database tables if they do not yet exist."""
        with self._lock:
            self._conn.executescript("""
                CREATE TABLE IF NOT EXISTS matches (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    started_at TEXT NOT NULL,
                    ended_at TEXT,
                    champion TEXT DEFAULT '',
                    game_mode TEXT DEFAULT ''
                );

                CREATE TABLE IF NOT EXISTS advice_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    match_id INTEGER,
                    advice_id TEXT NOT NULL,
                    rule_id TEXT NOT NULL,
                    category TEXT NOT NULL,
                    priority INTEGER NOT NULL,
                    source TEXT NOT NULL,
                    message TEXT NOT NULL,
                    game_time REAL NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (match_id) REFERENCES matches(id)
                );
                """)
            self._conn.commit()

    def start_match(self, champion: str = "", game_mode: str = "") -> int:
        """Insert a new match session record and return its primary key."""
        now = datetime.now(UTC).isoformat()
        with self._lock:
            cursor = self._conn.execute(
                "INSERT INTO matches (started_at, champion, game_mode) "
                "VALUES (?, ?, ?)",
                (now, champion, game_mode),
            )
            self._conn.commit()
            return int(cursor.lastrowid or 0)

    def end_match(self, match_id: int) -> None:
        """Mark a match session as finished."""
        now = datetime.now(UTC).isoformat()
        with self._lock:
            self._conn.execute(
                "UPDATE matches SET ended_at = ? WHERE id = ?",
                (now, match_id),
            )
            self._conn.commit()

    def record_advice(
        self,
        advice: CoachingAdvice,
        match_id: int | None = None,
    ) -> None:
        """Persist an emitted :class:`CoachingAdvice` row."""
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO advice_history (
                    match_id, advice_id, rule_id, category, priority,
                    source, message, game_time, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    match_id,
                    advice.advice_id,
                    advice.rule_id,
                    advice.category.value,
                    int(advice.priority),
                    advice.source,
                    advice.message,
                    advice.game_time,
                    advice.created_at.isoformat(),
                ),
            )
            self._conn.commit()

    def list_recent_advice(self, limit: int = 20) -> list[dict[str, Any]]:
        """Return the most recent persisted advice rows (newest first)."""
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT advice_id, rule_id, category, priority, source,
                       message, game_time, created_at
                FROM advice_history
                ORDER BY id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [dict(row) for row in rows]

    def close(self) -> None:
        """Close the SQLite connection."""
        with self._lock:
            self._conn.close()
