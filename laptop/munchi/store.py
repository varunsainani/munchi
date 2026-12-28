"""Daily memory, the udhaar ledger and alarms, kept in one local SQLite file."""

from __future__ import annotations

import json
import sqlite3
import time
from datetime import datetime, timedelta
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks (
  id INTEGER PRIMARY KEY, at REAL NOT NULL, heard TEXT NOT NULL,
  action TEXT NOT NULL, args TEXT NOT NULL, ok INTEGER NOT NULL, result TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS ledger (
  id INTEGER PRIMARY KEY, at REAL NOT NULL, person TEXT NOT NULL COLLATE NOCASE,
  amount INTEGER NOT NULL, note TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS alarms (
  id INTEGER PRIMARY KEY, due REAL NOT NULL, kind TEXT NOT NULL, label TEXT NOT NULL, done INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS notes (id INTEGER PRIMARY KEY, at REAL NOT NULL, words TEXT NOT NULL);
"""


class Store:
    def __init__(self, path: Path | str):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    # Daily memory

    def remember(self, heard: str, action: str, args: dict, ok: bool, result: str) -> None:
        with self.db:
            self.db.execute(
                "INSERT INTO tasks (at, heard, action, args, ok, result) VALUES (?, ?, ?, ?, ?, ?)",
                (time.time(), heard, action, json.dumps(args, ensure_ascii=False), ok, result),
            )

    def day(self, days_ago: int = 0) -> list[sqlite3.Row]:
        start = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=days_ago)
        end = start + timedelta(days=1)
        return self.db.execute(
            "SELECT * FROM tasks WHERE at >= ? AND at < ? ORDER BY at", (start.timestamp(), end.timestamp())
        ).fetchall()

    def latest(self, limit: int = 40) -> list[sqlite3.Row]:
        return self.db.execute("SELECT * FROM tasks ORDER BY at DESC, id DESC LIMIT ?", (limit,)).fetchall()

    def recent(self, limit: int = 30) -> list[dict]:
        rows = self.db.execute("SELECT * FROM tasks ORDER BY at DESC LIMIT ?", (limit,)).fetchall()
        return [{"at": int(r["at"] * 1000), "heard": r["heard"], "ok": bool(r["ok"]), "result": r["result"]} for r in rows]

    # Notes

    def note(self, words: str) -> int:
        with self.db:
            return self.db.execute("INSERT INTO notes (at, words) VALUES (?, ?)", (time.time(), words)).lastrowid

    def forget_note(self, note: int) -> None:
        with self.db:
            self.db.execute("DELETE FROM notes WHERE id = ?", (note,))

    def notes(self) -> list[sqlite3.Row]:
        """Newest first."""
        return self.db.execute("SELECT * FROM notes ORDER BY at DESC, id DESC").fetchall()

    # Ledger. A positive amount means the person owes the owner.

    def owe(self, person: str, amount: int, note: str = "") -> int:
        with self.db:
            row = self.db.execute(
                "INSERT INTO ledger (at, person, amount, note) VALUES (?, ?, ?, ?)", (time.time(), person, amount, note)
            )
        return row.lastrowid

    def forget_entry(self, entry: int) -> None:
        with self.db:
            self.db.execute("DELETE FROM ledger WHERE id = ?", (entry,))

    def balance(self, person: str) -> int:
        return self.db.execute("SELECT COALESCE(SUM(amount), 0) FROM ledger WHERE person = ?", (person,)).fetchone()[0]

    def balances(self) -> list[tuple[str, int]]:
        rows = self.db.execute(
            "SELECT person, SUM(amount) AS total FROM ledger GROUP BY person HAVING total != 0 ORDER BY total DESC"
        )
        return [(r["person"], r["total"]) for r in rows]

    # Alarms, timers and reminders

    def add_alarm(self, due: float, kind: str, label: str) -> int:
        with self.db:
            return self.db.execute("INSERT INTO alarms (due, kind, label) VALUES (?, ?, ?)", (due, kind, label)).lastrowid

    def drop_alarm(self, alarm: int) -> None:
        with self.db:
            self.db.execute("UPDATE alarms SET done = 1 WHERE id = ?", (alarm,))

    def due_alarms(self) -> list[sqlite3.Row]:
        return self.db.execute("SELECT * FROM alarms WHERE done = 0 AND due <= ? ORDER BY due", (time.time(),)).fetchall()

    def waiting_alarms(self) -> list[sqlite3.Row]:
        return self.db.execute("SELECT * FROM alarms WHERE done = 0 ORDER BY due").fetchall()
