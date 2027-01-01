"""Encrypted SQLite storage. Titles, notes and log text are sealed; dates and
flags stay readable so the scheduler can query them."""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from .crypto import Vault, load_key

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS tasks(id INTEGER PRIMARY KEY AUTOINCREMENT, title BLOB NOT NULL, notes BLOB,
  due REAL, priority INTEGER NOT NULL DEFAULT 1, repeat TEXT NOT NULL DEFAULT '', created REAL NOT NULL,
  done REAL, reminded REAL, snoozed REAL);
CREATE TABLE IF NOT EXISTS timers(id INTEGER PRIMARY KEY AUTOINCREMENT, label BLOB, fires REAL NOT NULL, fired INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS memories(id INTEGER PRIMARY KEY AUTOINCREMENT, text BLOB NOT NULL, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS moves(id INTEGER PRIMARY KEY AUTOINCREMENT, title BLOB NOT NULL, pairs BLOB NOT NULL, created REAL NOT NULL, undone INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS learned(id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, k BLOB NOT NULL, body BLOB NOT NULL, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS habits(id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, body BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS talk(id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, body BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS allowed(id INTEGER PRIMARY KEY AUTOINCREMENT, k BLOB NOT NULL, title BLOB NOT NULL, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS log(n INTEGER PRIMARY KEY, ts REAL NOT NULL, body BLOB NOT NULL, mac TEXT NOT NULL);
"""
REPEATS = ("", "daily", "weekdays", "weekly", "monthly")


@dataclass
class Task:
    id: int
    title: str
    notes: str
    due: float | None
    priority: int
    repeat: str
    done: float | None
    reminded: float | None
    snoozed: float | None = None  # when to remind again, for a repeating task whose own time must not move


def next_due(due: datetime, repeat: str, now: datetime) -> datetime:
    step = due
    while step <= now or step == due:
        if repeat == "daily":
            step += timedelta(days=1)
        elif repeat == "weekdays":
            step += timedelta(days=1)
            while step.weekday() > 4:
                step += timedelta(days=1)
        elif repeat == "weekly":
            step += timedelta(days=7)
        else:
            year, month = (step.year + 1, 1) if step.month == 12 else (step.year, step.month + 1)
            day = due.day
            while True:  # 31 January is followed by 28 or 29 February
                try:
                    step = step.replace(year=year, month=month, day=day)
                    break
                except ValueError:
                    day -= 1
    return step


def last_due(due: datetime, repeat: str, now: datetime) -> datetime:
    """The latest time a repeating task has come round by now, or its own time if the next one is still ahead."""
    latest = due
    while (step := next_due(due, repeat, latest)) <= now:
        latest = step
    return latest


class Store:
    def __init__(self, data_dir: Path):
        path = data_dir / "friday.db"
        fresh = not path.exists()
        self.key, self.key_place = load_key(data_dir, may_create=fresh)
        self.vault = Vault(self.key)
        self._lock = threading.RLock()
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA synchronous=NORMAL")
        self._db.executescript(SCHEMA)
        if "snoozed" not in [r["name"] for r in self._rows("PRAGMA table_info(tasks)")]:  # a list made before repeating tasks could be snoozed
            self._run("ALTER TABLE tasks ADD COLUMN snoozed REAL")
        if fresh:
            self.set_meta("check", self.vault.seal("friday", "check").hex())
        elif (check := self.get_meta("check")) is not None:
            self.vault.open(bytes.fromhex(check), "check")  # wrong key: stop here

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def _run(self, sql: str, *args) -> sqlite3.Cursor:
        with self._lock:
            return self._db.execute(sql, args)

    def _rows(self, sql: str, *args) -> list[sqlite3.Row]:
        with self._lock:
            return self._db.execute(sql, args).fetchall()

    def get_meta(self, k: str) -> str | None:
        rows = self._rows("SELECT v FROM meta WHERE k=?", k)
        return rows[0]["v"] if rows else None

    def set_meta(self, k: str, v: str) -> None:
        self._run("INSERT INTO meta VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", k, v)

    # Tasks
    def _task(self, r: sqlite3.Row) -> Task:
        return Task(r["id"], self.vault.open(r["title"], "task"),
                    self.vault.open(r["notes"], "task") if r["notes"] else "",
                    r["due"], r["priority"], r["repeat"], r["done"], r["reminded"], r["snoozed"])

    def add_task(self, title: str, due: datetime | None, priority: int = 1, repeat: str = "", notes: str = "") -> Task:
        cur = self._run("INSERT INTO tasks(title,notes,due,priority,repeat,created) VALUES(?,?,?,?,?,?)",
                        self.vault.seal(title, "task"), self.vault.seal(notes, "task") if notes else None,
                        due.timestamp() if due else None, priority, repeat, time.time())
        return self.task(cur.lastrowid)  # type: ignore[return-value]

    def task(self, task_id: int) -> Task | None:
        rows = self._rows("SELECT * FROM tasks WHERE id=?", task_id)
        return self._task(rows[0]) if rows else None

    def open_tasks(self) -> list[Task]:
        return [self._task(r) for r in self._rows(
            "SELECT * FROM tasks WHERE done IS NULL ORDER BY due IS NULL, due, priority DESC, id")]

    def done_tasks(self, since: float) -> list[Task]:
        return [self._task(r) for r in self._rows("SELECT * FROM tasks WHERE done>=? ORDER BY done DESC", since)]

    def update_task(self, task_id: int, **changes) -> None:
        for name, value in changes.items():
            if name in ("title", "notes"):
                value = self.vault.seal(value, "task") if value else None
            elif name not in ("due", "priority", "repeat", "done", "reminded", "snoozed"):
                raise ValueError(name)
            self._run(f"UPDATE tasks SET {name}=? WHERE id=?", value, task_id)

    def complete_task(self, task: Task) -> Task | None:
        """Mark done. A repeating task creates its next copy, which is returned."""
        self.update_task(task.id, done=time.time())
        if task.repeat and task.due:
            due = next_due(datetime.fromtimestamp(task.due), task.repeat, datetime.now())
            return self.add_task(task.title, due, task.priority, task.repeat, task.notes)
        return None

    def delete_task(self, task_id: int) -> None:
        self._run("DELETE FROM tasks WHERE id=?", task_id)

    # Timers
    def add_timer(self, label: str, fires: float) -> int:
        return self._run("INSERT INTO timers(label,fires) VALUES(?,?)", self.vault.seal(label, "timer"), fires).lastrowid

    def timers(self) -> list[dict]:
        return [{"id": r["id"], "label": self.vault.open(r["label"], "timer"), "fires": r["fires"]}
                for r in self._rows("SELECT * FROM timers WHERE fired=0 ORDER BY fires")]

    def end_timer(self, timer_id: int) -> None:
        self._run("UPDATE timers SET fired=1 WHERE id=?", timer_id)

    # Memories
    def remember(self, text: str) -> int:
        return self._run("INSERT INTO memories(text,created) VALUES(?,?)",
                         self.vault.seal(text, "memory"), time.time()).lastrowid

    def memories(self) -> list[dict]:
        return [{"id": r["id"], "text": self.vault.open(r["text"], "memory")}
                for r in self._rows("SELECT * FROM memories ORDER BY id")]

    def forget(self, memory_id: int) -> bool:
        return self._run("DELETE FROM memories WHERE id=?", memory_id).rowcount > 0

    # Small sealed values: online keys and the owner's voice print
    def keep(self, name: str, value: str) -> None:
        self.set_meta(f"sealed:{name}", self.vault.seal(value, f"value:{name}").hex())

    def kept(self, name: str) -> str:
        value = self.get_meta(f"sealed:{name}")
        return self.vault.open(bytes.fromhex(value), f"value:{name}") if value else ""

    def drop(self, name: str) -> None:
        self._run("DELETE FROM meta WHERE k=?", f"sealed:{name}")

    # Standing permissions, given by saying "yes, always"
    def allow(self, key: str, title: str) -> None:
        if not self.is_allowed(key):
            self._run("INSERT INTO allowed(k,title,created) VALUES(?,?,?)", self.vault.seal(key, "allowed"), self.vault.seal(title, "allowed"), time.time())

    def allowed(self) -> list[dict]:
        return [{"id": r["id"], "key": self.vault.open(r["k"], "allowed"), "title": self.vault.open(r["title"], "allowed")} for r in self._rows("SELECT * FROM allowed ORDER BY id")]

    def is_allowed(self, key: str) -> bool:
        return any(a["key"] == key for a in self.allowed())

    def disallow(self, item_id: int | None = None) -> None:
        self._run("DELETE FROM allowed") if item_id is None else self._run("DELETE FROM allowed WHERE id=?", item_id)

    # What she has learned (see learning.py)
    def learn(self, kind: str, key: str, body: dict) -> int:
        return self._run("INSERT INTO learned(kind,k,body,created) VALUES(?,?,?,?)", kind, self.vault.seal(key, "learned"),
                         self.vault.seal(json.dumps(body, ensure_ascii=False), "learned"), time.time()).lastrowid

    def learned(self, kind: str) -> list[dict]:
        return [{"id": r["id"], "key": self.vault.open(r["k"], "learned"), "body": json.loads(self.vault.open(r["body"], "learned")), "created": r["created"]}
                for r in self._rows("SELECT * FROM learned WHERE kind=? ORDER BY id", kind)]

    def unlearn(self, item_id: int) -> None:
        self._run("DELETE FROM learned WHERE id=?", item_id)

    def add_habit(self, body: dict, forget_before: float) -> None:
        self._run("INSERT INTO habits(ts,body) VALUES(?,?)", time.time(), self.vault.seal(json.dumps(body, ensure_ascii=False), "habit"))
        self._run("DELETE FROM habits WHERE ts<?", forget_before)

    def habits(self) -> list[tuple[float, dict]]:
        return [(r["ts"], json.loads(self.vault.open(r["body"], "habit"))) for r in self._rows("SELECT * FROM habits ORDER BY ts")]

    def drop_habits(self, title: str) -> None:
        for r in self._rows("SELECT * FROM habits"):
            if json.loads(self.vault.open(r["body"], "habit"))["title"] == title:
                self._run("DELETE FROM habits WHERE id=?", r["id"])

    # What you two said lately (see recent.py)
    def add_talk(self, body: dict, keep: int, forget_before: float) -> int:
        added = self._run("INSERT INTO talk(ts,body) VALUES(?,?)", time.time(), self.vault.seal(json.dumps(body, ensure_ascii=False), "talk")).lastrowid
        self._run("DELETE FROM talk WHERE ts<? OR id<=(SELECT id FROM talk ORDER BY id DESC LIMIT 1 OFFSET ?)", forget_before, keep)
        return added

    def talks(self) -> list[tuple[int, float, dict]]:
        return [(r["id"], r["ts"], json.loads(self.vault.open(r["body"], "talk"))) for r in self._rows("SELECT * FROM talk ORDER BY id")]

    def drop_talks(self, ids: list[int]) -> None:
        for one in ids:
            self._run("DELETE FROM talk WHERE id=?", one)

    # File moves, so they can be undone
    def record_moves(self, title: str, pairs: list[tuple[str, str]]) -> None:
        self._run("INSERT INTO moves(title,pairs,created) VALUES(?,?,?)", self.vault.seal(title, "moves"),
                  self.vault.seal(json.dumps(pairs), "moves"), time.time())

    def last_moves(self) -> dict | None:
        rows = self._rows("SELECT * FROM moves WHERE undone=0 ORDER BY id DESC LIMIT 1")
        if not rows:
            return None
        r = rows[0]
        return {"id": r["id"], "title": self.vault.open(r["title"], "moves"),
                "pairs": json.loads(self.vault.open(r["pairs"], "moves"))}

    def mark_undone(self, move_id: int) -> None:
        self._run("UPDATE moves SET undone=1 WHERE id=?", move_id)

    # Activity log: each entry's seal covers the one before it.
    def log(self, **entry) -> None:
        with self._lock:
            last = self._rows("SELECT n, mac FROM log ORDER BY n DESC LIMIT 1")
            n, prev = (last[0]["n"] + 1, last[0]["mac"]) if last else (1, "start")
            ts = time.time()
            body = self.vault.seal(json.dumps(entry, ensure_ascii=False), f"log{n}")
            mac = self.vault.mac(f"{n}|{ts!r}|{prev}|".encode() + body)
            self._run("INSERT INTO log VALUES(?,?,?,?)", n, ts, body, mac)
            self.set_meta("log_head", f"{n}:{self.vault.mac(f'head|{n}|{mac}'.encode())}")

    def read_log(self, limit: int = 100) -> list[dict]:
        return [{"n": r["n"], "ts": r["ts"], **json.loads(self.vault.open(r["body"], f"log{r['n']}"))}
                for r in self._rows("SELECT * FROM log ORDER BY n DESC LIMIT ?", limit)]

    LOG_KEEP, LOG_DAYS = 4000, 120

    def tidy(self) -> None:
        """Once a day, so she never grows: the oldest of the activity log, timers long over and moves nobody undoes any more.
        The seal of the last entry that goes is kept and signed, so the rest can still be checked."""
        now = time.time()
        with self._lock:
            self._run("BEGIN IMMEDIATE")
            try:
                last = self._rows("SELECT MAX(n) AS n FROM log")[0]["n"] or 0
                gone = self._rows("SELECT n, mac FROM log WHERE n<=? OR ts<? AND n<? ORDER BY n DESC LIMIT 1", last - self.LOG_KEEP, now - self.LOG_DAYS * 86400, last)
                if gone:
                    n, mac = gone[0]["n"], gone[0]["mac"]
                    self._run("DELETE FROM log WHERE n<=?", n)
                    self.set_meta("log_base", f"{n}:{mac}:{self.vault.mac(f'base|{n}|{mac}'.encode())}")
                self._run("DELETE FROM timers WHERE fired=1 AND fires<?", now - 7 * 86400)
                self._run("DELETE FROM moves WHERE created<?", now - 60 * 86400)
                self._run("DELETE FROM learned WHERE kind='refused' AND created<?", now - 30 * 86400)
                self._run("COMMIT")
            except Exception:
                self._run("ROLLBACK")
                raise
            if self._rows("PRAGMA freelist_count")[0][0] * self._rows("PRAGMA page_size")[0][0] > 500_000:
                self._run("VACUUM")
            self._run("PRAGMA wal_checkpoint(TRUNCATE)")

    def verify_log(self) -> tuple[bool, str]:
        prev, first, mac = "start", 0, ""
        if base := self.get_meta("log_base"):
            n, _, rest = base.partition(":")
            prev, _, seal = rest.partition(":")
            if not n.isdigit() or seal != self.vault.mac(f"base|{n}|{prev}".encode()):
                return False, "The record of what was cleared away was changed."
            first = int(n)
        count = first
        for r in self._rows("SELECT * FROM log ORDER BY n"):
            count += 1
            mac = self.vault.mac(f"{r['n']}|{r['ts']!r}|{prev}|".encode() + r["body"])
            if r["n"] != count or mac != r["mac"]:
                return False, f"Entry {count} was changed or removed."
            prev = mac
        head = self.get_meta("log_head")
        expected = f"{count}:{self.vault.mac(f'head|{count}|{mac}'.encode())}" if count else None
        if head != expected:
            return False, "The newest entries were removed."
        return True, f"All {count - first} entries are intact."
