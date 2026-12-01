"""目錄監控（directory monitor）告警介面骨架。

TODO（待實際的目錄監控程式/工具確定後實作）：
  1. 選定監控機制，例如 Linux `inotify`（可用 `pyinotify`/`watchdog` 套件）、
     Windows `ReadDirectoryChangesW`，或既有的檔案完整性監控工具（FIM）
     輸出事件後再由本 adapter 讀取（例如讀取其事件 log 檔/訊息佇列）。
  2. 在 `collect()` 內，對每筆「路徑被新增/修改/刪除」事件：
     a. 用 `is_p0_path()` 判斷該路徑是否屬於設定檔 `adapters.directory_monitor.p0_paths`
        清單中的高優先路徑。
     b. P0 路徑 -> SEVERITY_URGENT（立即寄送，不受 digest 間隔限制）；
        其餘受監控路徑 -> SEVERITY_NORMAL（走 digest）。
     c. 跟 inventory_diff 一樣，記錄水位避免重複通知（例如已處理到的事件
        序號或時間戳）。
  3. 範例（僅示意）：

       alerts = []
       for event in fetch_new_fs_events(since=watermark):
           severity = SEVERITY_URGENT if is_p0_path(event.path, p0_paths) else SEVERITY_NORMAL
           alerts.append(Alert(
               source_type=SOURCE_DIRECTORY_MONITOR,
               host=event.hostname,
               severity=severity,
               summary=f"{event.path} 發生 {event.change_type}",
               detail={"path": event.path, "change_type": event.change_type},
           ))

本次只實作 `is_p0_path()` 這個會被單元測試覆蓋的工具函式；`collect()`
本身是骨架，預設回傳空清單。
"""
from __future__ import annotations

import logging
import posixpath

from ..models import Alert
from ..store import AlertStore
from .base import Adapter

logger = logging.getLogger(__name__)


def is_p0_path(path: str, p0_paths: list[str]) -> bool:
    """判斷 `path` 是否等於或位於 `p0_paths` 清單中任一前綴路徑之下。

    - 比較前會正規化路徑分隔符（`\\` 與 `/` 皆視為路徑分隔符，方便同時
      比對 Linux 與 Windows 的路徑設定），但不做大小寫轉換，避免在
      區分大小寫的 Linux 檔案系統上誤判。
    - 例如 p0_paths=["/etc"] 時，"/etc/passwd" 與 "/etc" 本身都算 P0，
      但 "/etc2/passwd" 不算。
    """
    norm_path = posixpath.normpath(path.replace("\\", "/"))
    for p0 in p0_paths:
        norm_p0 = posixpath.normpath(p0.replace("\\", "/"))
        if norm_path == norm_p0 or norm_path.startswith(norm_p0.rstrip("/") + "/"):
            return True
    return False


class DirectoryMonitorAdapter(Adapter):
    source_type = "directory_monitor"

    def __init__(self, extra_config: dict | None = None):
        self.extra_config = extra_config or {}
        self.p0_paths: list[str] = list(self.extra_config.get("p0_paths", []))

    def collect(self, store: AlertStore) -> list[Alert]:
        logger.info(
            "directory_monitor adapter 尚未實作對接（監控程式尚未確定），"
            "本次 collect() 不產生任何告警。"
        )
        return []
