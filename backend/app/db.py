"""SQLite storage for videos (assets), their versions and references."""
from __future__ import annotations

import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

SCHEMA = """
CREATE TABLE IF NOT EXISTS assets (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    prompt TEXT NOT NULL,
    negative TEXT,
    pack_id TEXT NOT NULL,
    look TEXT,
    shape TEXT,
    width INTEGER, height INTEGER, frames INTEGER, fps INTEGER,
    seed INTEGER, steps INTEGER, cfg REAL,
    sound_mode TEXT, sound_prompt TEXT,
    reference_id TEXT,
    status TEXT NOT NULL,            -- queued | running | done | failed | cancelled
    error TEXT,
    favorite INTEGER NOT NULL DEFAULT 0,
    render_seconds REAL, peak_vram REAL, peak_ram REAL, max_temp REAL,
    created_at TEXT NOT NULL,
    finished_at TEXT,
    deleted_at TEXT
);
CREATE TABLE IF NOT EXISTS versions (
    id TEXT PRIMARY KEY,
    asset_id TEXT NOT NULL REFERENCES assets(id),
    label TEXT NOT NULL,             -- original | with_sound
    path TEXT NOT NULL,              -- relative to the library folder
    thumb TEXT,
    has_audio INTEGER NOT NULL DEFAULT 0,
    duration REAL,
    is_main INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS refs (
    id TEXT PRIMARY KEY,
    sha256 TEXT UNIQUE NOT NULL,
    path TEXT NOT NULL,
    name TEXT,
    kind TEXT,
    created_at TEXT NOT NULL
);
CREATE VIRTUAL TABLE IF NOT EXISTS assets_fts USING fts5(asset_id UNINDEXED, title, prompt);
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_id() -> str:
    return uuid.uuid4().hex[:12]


class Database:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.executescript(SCHEMA)
            # Anything left running from a crash is marked failed on startup.
            self._conn.execute(
                "UPDATE assets SET status='failed', error='The app closed during this render.' "
                "WHERE status IN ('queued','running')"
            )
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # -- helpers -------------------------------------------------------------
    def _exec(self, sql: str, args: Iterable[Any] = ()) -> sqlite3.Cursor:
        with self._lock:
            cur = self._conn.execute(sql, tuple(args))
            self._conn.commit()
            return cur

    def _all(self, sql: str, args: Iterable[Any] = ()) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self._conn.execute(sql, tuple(args)).fetchall()]

    def _one(self, sql: str, args: Iterable[Any] = ()) -> dict | None:
        rows = self._all(sql, args)
        return rows[0] if rows else None

    # -- assets --------------------------------------------------------------
    def create_asset(self, **fields: Any) -> dict:
        fields.setdefault("id", new_id())
        fields.setdefault("created_at", now())
        fields.setdefault("status", "queued")
        cols = ", ".join(fields)
        marks = ", ".join("?" for _ in fields)
        self._exec(f"INSERT INTO assets ({cols}) VALUES ({marks})", fields.values())
        self._exec(
            "INSERT INTO assets_fts (asset_id, title, prompt) VALUES (?, ?, ?)",
            (fields["id"], fields.get("title", ""), fields.get("prompt", "")),
        )
        return self.get_asset(fields["id"])  # type: ignore[return-value]

    def update_asset(self, asset_id: str, **fields: Any) -> dict | None:
        if fields:
            sets = ", ".join(f"{k}=?" for k in fields)
            self._exec(f"UPDATE assets SET {sets} WHERE id=?", [*fields.values(), asset_id])
            if "title" in fields:
                self._exec("UPDATE assets_fts SET title=? WHERE asset_id=?", (fields["title"], asset_id))
        return self.get_asset(asset_id)

    def get_asset(self, asset_id: str) -> dict | None:
        asset = self._one("SELECT * FROM assets WHERE id=?", (asset_id,))
        if asset:
            asset["versions"] = self.versions(asset_id)
        return asset

    def list_assets(self, query: str = "", flt: str = "all", limit: int = 200,
                    statuses: tuple[str, ...] = ("done",)) -> list[dict]:
        where = ["a.deleted_at IS NULL", f"a.status IN ({','.join('?' for _ in statuses)})"]
        args: list[Any] = list(statuses)
        if flt == "fav":
            where.append("a.favorite=1")
        sql = "SELECT a.* FROM assets a"
        if query.strip():
            sql += " JOIN assets_fts f ON f.asset_id = a.id"
            where.append("assets_fts MATCH ?")
            args.append(_fts_query(query))
        sql += " WHERE " + " AND ".join(where) + " ORDER BY a.created_at DESC LIMIT ?"
        args.append(limit)
        assets = self._all(sql, args)
        for a in assets:
            a["versions"] = self.versions(a["id"])
            a["has_audio"] = any(v["has_audio"] for v in a["versions"])
        if flt == "sound":
            assets = [a for a in assets if a["has_audio"]]
        elif flt == "silent":
            assets = [a for a in assets if not a["has_audio"]]
        return assets

    def counts(self) -> dict:
        assets = self.list_assets(limit=100000)
        return {
            "all": len(assets),
            "sound": sum(1 for a in assets if a["has_audio"]),
            "silent": sum(1 for a in assets if not a["has_audio"]),
            "fav": sum(1 for a in assets if a["favorite"]),
        }

    # -- versions ------------------------------------------------------------
    def add_version(self, asset_id: str, label: str, path: str, thumb: str | None,
                    has_audio: bool, duration: float | None, make_main: bool = True) -> dict:
        vid = new_id()
        if make_main:
            self._exec("UPDATE versions SET is_main=0 WHERE asset_id=?", (asset_id,))
        self._exec(
            "INSERT INTO versions (id, asset_id, label, path, thumb, has_audio, duration, is_main, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (vid, asset_id, label, path, thumb, int(has_audio), duration, int(make_main), now()),
        )
        return self._one("SELECT * FROM versions WHERE id=?", (vid,))  # type: ignore[return-value]

    def versions(self, asset_id: str) -> list[dict]:
        return self._all("SELECT * FROM versions WHERE asset_id=? ORDER BY created_at", (asset_id,))

    # -- references ----------------------------------------------------------
    def add_reference(self, sha256: str, path: str, name: str, kind: str) -> dict:
        existing = self._one("SELECT * FROM refs WHERE sha256=?", (sha256,))
        if existing:
            return existing
        rid = new_id()
        self._exec(
            "INSERT INTO refs (id, sha256, path, name, kind, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (rid, sha256, path, name, kind, now()),
        )
        return self._one("SELECT * FROM refs WHERE id=?", (rid,))  # type: ignore[return-value]

    def get_reference(self, ref_id: str) -> dict | None:
        return self._one("SELECT * FROM refs WHERE id=?", (ref_id,))

    def list_references(self) -> list[dict]:
        return self._all("SELECT * FROM refs ORDER BY created_at DESC")


def _fts_query(text: str) -> str:
    """Turn free text into a safe FTS5 prefix query: 'boat sun' -> '"boat"* "sun"*'."""
    words = [w.replace('"', "") for w in text.split() if w.strip('"')]
    return " ".join(f'"{w}"*' for w in words) or '""'
