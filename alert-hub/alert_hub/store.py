"""alert-hub 自己的狀態儲存（SQLite）。

三張表：
  alerts              告警佇列本體。`dispatched_at IS NULL` 即代表「尚未寄出、待處理」，
                       這本身就是 digest/urgent 的水位，不需要額外的時間戳水位，
                       可避免時區/時鐘漂移造成重複寄送或漏寄。
  source_watermarks    各 adapter 來源讀取進度（例如 inventory_diff 記錄
                       最後處理到的 glpi_logs.id），避免重複讀取來源資料。
  digest_watermarks    每個收件群組上次成功寄出 digest 的時間，用來判斷
                       「距離上次 digest 是否已達設定的間隔」。
"""
from __future__ import annotations

import datetime
import sqlite3
from pathlib import Path
from typing import Iterable

from .models import Alert

SCHEMA = """
CREATE TABLE IF NOT EXISTS alerts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_type TEXT NOT NULL,
    host TEXT NOT NULL,
    severity TEXT NOT NULL,
    summary TEXT NOT NULL,
    detail TEXT NOT NULL,
    created_at TEXT NOT NULL,
    dispatched_at TEXT,
    dispatch_channel TEXT
);
CREATE INDEX IF NOT EXISTS idx_alerts_pending
    ON alerts (severity, dispatched_at);

CREATE TABLE IF NOT EXISTS source_watermarks (
    source_type TEXT PRIMARY KEY,
    last_cursor TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS digest_watermarks (
    recipient_group TEXT PRIMARY KEY,
    last_sent_at TEXT NOT NULL
);
"""


def _utcnow_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


class AlertStore:
    """包住一個 sqlite3 連線，提供告警佇列與水位的存取方法。"""

    def __init__(self, db_path: str | Path):
        self.db_path = str(db_path)
        if self.db_path != ":memory:":
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.db_path)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.init_schema()

    def init_schema(self) -> None:
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> "AlertStore":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # ------------------------------------------------------------------
    # 告警佇列
    # ------------------------------------------------------------------
    def add_alert(self, alert: Alert) -> int:
        cur = self.conn.execute(
            """
            INSERT INTO alerts (source_type, host, severity, summary, detail, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                alert.source_type,
                alert.host,
                alert.severity,
                alert.summary,
                alert.detail_json(),
                alert.created_at or _utcnow_iso(),
            ),
        )
        self.conn.commit()
        return cur.lastrowid

    def add_alerts(self, alerts: Iterable[Alert]) -> list[int]:
        return [self.add_alert(a) for a in alerts]

    def get_pending_alerts(self, severity: str) -> list[Alert]:
        """撈出指定嚴重度、尚未派送（`dispatched_at IS NULL`）的告警，依 id 排序。"""
        rows = self.conn.execute(
            "SELECT * FROM alerts WHERE severity = ? AND dispatched_at IS NULL ORDER BY id",
            (severity,),
        ).fetchall()
        return [Alert.from_row(dict(r)) for r in rows]

    def mark_dispatched(self, alert_ids: Iterable[int], channel: str) -> None:
        ids = list(alert_ids)
        if not ids:
            return
        now = _utcnow_iso()
        placeholders = ",".join("?" for _ in ids)
        self.conn.execute(
            f"""
            UPDATE alerts SET dispatched_at = ?, dispatch_channel = ?
            WHERE id IN ({placeholders})
            """,
            [now, channel, *ids],
        )
        self.conn.commit()

    # ------------------------------------------------------------------
    # 來源讀取水位（例如 inventory_diff 最後處理到的 glpi_logs.id）
    # ------------------------------------------------------------------
    def get_source_watermark(self, source_type: str) -> str | None:
        row = self.conn.execute(
            "SELECT last_cursor FROM source_watermarks WHERE source_type = ?",
            (source_type,),
        ).fetchone()
        return row["last_cursor"] if row else None

    def set_source_watermark(self, source_type: str, cursor: str) -> None:
        self.conn.execute(
            """
            INSERT INTO source_watermarks (source_type, last_cursor, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(source_type) DO UPDATE SET
                last_cursor = excluded.last_cursor,
                updated_at = excluded.updated_at
            """,
            (source_type, cursor, _utcnow_iso()),
        )
        self.conn.commit()

    # ------------------------------------------------------------------
    # Digest 群組水位（判斷「距離上次寄出是否已達間隔」）
    # ------------------------------------------------------------------
    def get_digest_last_sent(self, recipient_group: str) -> datetime.datetime | None:
        row = self.conn.execute(
            "SELECT last_sent_at FROM digest_watermarks WHERE recipient_group = ?",
            (recipient_group,),
        ).fetchone()
        if not row:
            return None
        return datetime.datetime.fromisoformat(row["last_sent_at"])

    def set_digest_last_sent(self, recipient_group: str, when: datetime.datetime | None = None) -> None:
        when = when or datetime.datetime.now(datetime.timezone.utc)
        self.conn.execute(
            """
            INSERT INTO digest_watermarks (recipient_group, last_sent_at)
            VALUES (?, ?)
            ON CONFLICT(recipient_group) DO UPDATE SET last_sent_at = excluded.last_sent_at
            """,
            (recipient_group, when.isoformat()),
        )
        self.conn.commit()
