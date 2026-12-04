"""首页桌面（/desk）反馈的持久化仓库。

首页分拣台自己的反馈表保存在 ``triage.sqlite3``，与工作台模块仓库
（``workbench.sqlite3`` 里的 modules JSON）分开。这里集中负责建表、
旧库迁移（反馈时间 / 复核时间）和读写，路由与领域服务不直接拼 SQL。
"""
from __future__ import annotations

import os
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

DEFAULT_DB = "runtime/triage.sqlite3"


def db_path() -> Path:
    path = Path(os.environ.get("TRIAGE_DB", DEFAULT_DB))
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def now_text() -> str:
    """统一使用 UTC 的 ``YYYY-MM-DD HH:MM:SS`` 时间文本。"""
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def connect() -> sqlite3.Connection:
    db = sqlite3.connect(db_path(), timeout=10)
    db.row_factory = sqlite3.Row
    db.execute(
        "CREATE TABLE IF NOT EXISTS feedback ("
        "id INTEGER PRIMARY KEY, text TEXT NOT NULL, suggested TEXT, score REAL, "
        "example TEXT, reviewed TEXT, created_at TEXT, reviewed_at TEXT)"
    )
    # 兼容早期只有六列的反馈表：补齐时间列，并给历史反馈回填反馈时间。
    columns = {row["name"] for row in db.execute("PRAGMA table_info(feedback)")}
    timestamp = now_text()
    if "created_at" not in columns:
        db.execute("ALTER TABLE feedback ADD COLUMN created_at TEXT")
    if "reviewed_at" not in columns:
        db.execute("ALTER TABLE feedback ADD COLUMN reviewed_at TEXT")
    db.execute(
        "UPDATE feedback SET created_at=? WHERE created_at IS NULL OR created_at = ''",
        (timestamp,),
    )
    db.commit()
    return db


def create_feedback(
    text: str,
    suggested: str | None,
    score: float,
    example: str | None,
) -> dict[str, Any]:
    with closing(connect()) as db, db:
        cursor = db.execute(
            "INSERT INTO feedback(text, suggested, score, example, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (text, suggested, score, example, now_text()),
        )
        row = db.execute(
            "SELECT * FROM feedback WHERE id=?", (cursor.lastrowid,)
        ).fetchone()
        return dict(row)


def get_feedback(feedback_id: int) -> dict[str, Any] | None:
    with closing(connect()) as db:
        row = db.execute(
            "SELECT * FROM feedback WHERE id=?", (int(feedback_id),)
        ).fetchone()
        return dict(row) if row is not None else None


def list_feedback(limit: int = 25) -> list[dict[str, Any]]:
    with closing(connect()) as db:
        rows = db.execute(
            "SELECT * FROM feedback ORDER BY id DESC LIMIT ?", (int(limit),)
        ).fetchall()
        return [dict(row) for row in rows]


def save_review(feedback_id: int, label: str) -> dict[str, Any] | None:
    with closing(connect()) as db, db:
        cursor = db.execute(
            "UPDATE feedback SET reviewed=?, reviewed_at=? WHERE id=?",
            (label, now_text(), int(feedback_id)),
        )
        if cursor.rowcount == 0:
            return None
        row = db.execute(
            "SELECT * FROM feedback WHERE id=?", (int(feedback_id),)
        ).fetchone()
        return dict(row) if row is not None else None
