"""GLPI 資料庫唯讀存取：讀 `glpi_logs` 偵測組態異動。

刻意把「DB 查詢」(`fetch_new_log_rows` / `fetch_computer_names`，需要真正連線)
與「資料轉換」(`build_alerts_from_log_rows`，純函式)分開，
後者才是最值得單元測試覆蓋的核心邏輯，不需要真的連 MariaDB 就能測。

只執行 SELECT，不會也不應該對 GLPI 的資料表做任何寫入。
"""
from __future__ import annotations

import re
from typing import Any

from .models import SOURCE_INVENTORY_DIFF, SEVERITY_NORMAL, Alert

_FULL_TIMESTAMP_RE = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$")


def _looks_like_full_timestamp(value: Any) -> bool:
    """判斷值是否為完整的 `YYYY-MM-DD HH:MM:SS` 時間戳記格式。

    用來偵測「最後連線時間」之類幾乎每次 inventory 都會變、對組態異動
    通知沒有價值的欄位。`None` 或非字串一律視為不符合。
    """
    if not isinstance(value, str):
        return False
    return bool(_FULL_TIMESTAMP_RE.match(value.strip()))


def _parse_software_upgrade(new_value: Any) -> tuple[str, str, str] | None:
    """嘗試把 Software `itemtype_link` 的 new_value 解析成 (套件名稱, 舊版本, 新版本)。

    GLPI 對「版本升級」的紀錄方式是 `old_value=''`，把新舊版本字串塞進
    同一個 `new_value` 欄位，格式為 `<套件名稱> - <舊版本> -> <新版本>`，
    容易被誤判成「全新安裝」。

    用最後一個 ` -> ` 切出新版本，再用剩餘字串裡最後一個 ` - ` 切出
    套件名稱與舊版本。套件名稱本身可能含有連字號/數字（例如
    `linux-headers-6.8.0-151`、`google-chrome-stable`），但這些連字號前後
    沒有空白，不會跟作為分隔符的 ` - `/` -> `（前後皆有空白）搞混。
    不符合這個格式（例如字串裡剛好含有 `->` 但不是版本格式）就回傳
    `None`，呼叫端會視為一般的「全新安裝」。
    """
    if not isinstance(new_value, str) or " -> " not in new_value:
        return None
    prefix, _, new_version = new_value.rpartition(" -> ")
    if " - " not in prefix:
        return None
    name, _, old_version = prefix.rpartition(" - ")
    name = name.strip()
    old_version = old_version.strip()
    new_version = new_version.strip()
    if not name or not old_version or not new_version:
        return None
    return name, old_version, new_version


try:  # pragma: no cover - 匯入失敗只在真的要連線時才會造成問題
    import pymysql
    import pymysql.cursors
except ImportError:  # pragma: no cover
    pymysql = None


def connect(db_config) -> "pymysql.connections.Connection":
    """建立唯讀連線。db_config 是 config.GlpiDbConfig。"""
    if pymysql is None:
        raise RuntimeError("需要 PyMySQL 套件才能連線 GLPI 資料庫，請先 `pip install -r requirements.txt`")
    return pymysql.connect(
        host=db_config.host,
        port=db_config.port,
        user=db_config.user,
        password=db_config.password,
        database=db_config.database,
        cursorclass=pymysql.cursors.DictCursor,
        charset="utf8mb4",
    )


def fetch_new_log_rows(conn, since_id: int, itemtypes: list[str]) -> list[dict[str, Any]]:
    """撈出 `glpi_logs.id > since_id` 且 itemtype 在監控清單內的列，依 id 遞增排序。"""
    if not itemtypes:
        return []
    placeholders = ",".join(["%s"] * len(itemtypes))
    sql = f"""
        SELECT id, itemtype, items_id, itemtype_link, linked_action, user_name,
               date_mod, id_search_option, old_value, new_value, old_id, new_id
        FROM glpi_logs
        WHERE id > %s AND itemtype IN ({placeholders})
        ORDER BY id ASC
    """
    with conn.cursor() as cur:
        cur.execute(sql, [since_id, *itemtypes])
        return list(cur.fetchall())


def fetch_computer_names(conn, computer_ids: list[int]) -> dict[int, str]:
    """把 `glpi_computers.id` 轉成主機名稱，找不到的 id 不會出現在回傳的 dict 中。"""
    computer_ids = sorted(set(computer_ids))
    if not computer_ids:
        return {}
    placeholders = ",".join(["%s"] * len(computer_ids))
    sql = f"SELECT id, name FROM glpi_computers WHERE id IN ({placeholders})"
    with conn.cursor() as cur:
        cur.execute(sql, computer_ids)
        return {row["id"]: row["name"] for row in cur.fetchall()}


def build_alerts_from_log_rows(
    rows: list[dict[str, Any]],
    computer_names: dict[int, str],
    excluded_itemtype_links: list[str] | None = None,
    exclude_timestamp_only_changes: bool = False,
    excluded_id_search_options: list[int] | None = None,
) -> list[Alert]:
    """純函式：把 glpi_logs 的原始列轉成統一的 Alert 格式。可離線單元測試。

    目前只處理 itemtype == 'Computer' 的列（watched_itemtypes 預設即為
    ["Computer"]），host 會用 glpi_computers.name；找不到名稱時退回
    `Computer#<id>` 避免遺失這筆告警。

    三個過濾條件彼此獨立，任一命中即過濾掉該列：
    - `excluded_itemtype_links`：濾掉特定 `itemtype_link`（例如預設的
      `Item_Process`：GLPI-Agent 每次 inventory 回報的行程快照，幾乎每次
      都變動，對組態異動通知沒有價值）。清單為空/未提供時不過濾。
    - `exclude_timestamp_only_changes`：當 old_value/new_value 都是完整的
      `YYYY-MM-DD HH:MM:SS` 時間戳記格式時過濾掉（通常是「最後連線時間」
      等必然每次都變的欄位，對異動通知沒有價值）。
    - `excluded_id_search_options`：濾掉特定 `id_search_option`（GLPI 的
      搜尋選項編號依版本/環境可能不同，無法寫死猜測預設值，需自行從
      `detail.glpi_log_id` 查出要排除的編號）。

    `itemtype_link == 'Software'` 的列會額外做版本異動正規化（見
    `_parse_software_upgrade`），把 `change_type` 分類為
    `install`/`uninstall`/`upgrade`/`other`，`detail` 會同時保留原始未解析
    的 `raw_old_value`/`raw_new_value`。這只是解析既有欄位、新增分類，
    不是過濾條件，不會增減告警筆數。
    """
    excluded = set(excluded_itemtype_links or [])
    excluded_search_options = set(excluded_id_search_options or [])
    alerts: list[Alert] = []
    for row in rows:
        if row.get("itemtype_link") in excluded:
            continue
        if row.get("id_search_option") in excluded_search_options:
            continue
        if exclude_timestamp_only_changes and _looks_like_full_timestamp(
            row.get("old_value")
        ) and _looks_like_full_timestamp(row.get("new_value")):
            continue
        items_id = row["items_id"]
        if row["itemtype"] == "Computer":
            host = computer_names.get(items_id, f"Computer#{items_id}")
        else:
            host = f"{row['itemtype']}#{items_id}"

        field = row.get("itemtype_link") or "欄位"
        raw_old_value = row.get("old_value")
        raw_new_value = row.get("new_value")
        old_value = raw_old_value
        new_value = raw_new_value
        change_type = None

        if row.get("itemtype_link") == "Software":
            if raw_new_value == "":
                change_type = "uninstall"
            elif raw_old_value == "":
                parsed = _parse_software_upgrade(raw_new_value)
                if parsed:
                    pkg_name, parsed_old, parsed_new = parsed
                    change_type = "upgrade"
                    field = pkg_name
                    old_value = parsed_old
                    new_value = parsed_new
                else:
                    change_type = "install"
            else:
                change_type = "other"

        summary = f"{host} 的 {field} 由 '{old_value}' 變更為 '{new_value}'"

        alerts.append(
            Alert(
                source_type=SOURCE_INVENTORY_DIFF,
                host=host,
                severity=SEVERITY_NORMAL,
                summary=summary,
                detail={
                    "glpi_log_id": row["id"],
                    "itemtype": row["itemtype"],
                    "items_id": items_id,
                    "itemtype_link": row.get("itemtype_link"),
                    "linked_action": row.get("linked_action"),
                    "user_name": row.get("user_name"),
                    "date_mod": str(row.get("date_mod")) if row.get("date_mod") else None,
                    "old_value": old_value,
                    "new_value": new_value,
                    "change_type": change_type,
                    "raw_old_value": raw_old_value,
                    "raw_new_value": raw_new_value,
                },
            )
        )
    return alerts


def compute_new_watermark(rows: list[dict[str, Any]], previous: int) -> int:
    """純函式：依這批 rows 算出新的水位（glpi_logs.id 最大值），沒有新 rows 就維持原值。"""
    if not rows:
        return previous
    return max(previous, max(r["id"] for r in rows))
