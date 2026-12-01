"""統一的告警資料結構。

所有來源（組態異動 / EDR / 目錄監控）最終都要轉換成這個格式，
再丟進 store.py 的佇列，後續的 digest/urgent 派送邏輯完全不關心
告警原始來源是什麼。
"""
from __future__ import annotations

import dataclasses
import json
from typing import Any

# 告警來源類型
SOURCE_INVENTORY_DIFF = "inventory_diff"
SOURCE_EDR = "edr"
SOURCE_DIRECTORY_MONITOR = "directory_monitor"

# 嚴重度：urgent 會跳過 digest 週期限制、立即寄送
SEVERITY_NORMAL = "normal"
SEVERITY_URGENT = "urgent"

# 派送管道
CHANNEL_DIGEST = "digest"
CHANNEL_IMMEDIATE = "immediate"


@dataclasses.dataclass
class Alert:
    """單筆告警（尚未寫入 store 之前，id/created_at/dispatched_at 可能是 None）。"""

    source_type: str
    host: str
    severity: str
    summary: str
    detail: dict[str, Any]
    id: int | None = None
    created_at: str | None = None
    dispatched_at: str | None = None
    dispatch_channel: str | None = None

    def detail_json(self) -> str:
        return json.dumps(self.detail, ensure_ascii=False, sort_keys=True)

    @staticmethod
    def from_row(row: dict) -> "Alert":
        """從 store.py 查出的 sqlite row(dict) 還原成 Alert 物件。"""
        detail = row.get("detail")
        if isinstance(detail, str):
            detail = json.loads(detail) if detail else {}
        return Alert(
            id=row.get("id"),
            source_type=row["source_type"],
            host=row["host"],
            severity=row["severity"],
            summary=row["summary"],
            detail=detail or {},
            created_at=row.get("created_at"),
            dispatched_at=row.get("dispatched_at"),
            dispatch_channel=row.get("dispatch_channel"),
        )
