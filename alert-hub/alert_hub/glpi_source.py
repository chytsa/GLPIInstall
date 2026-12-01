"""GLPI 資料庫唯讀存取：讀 `glpi_logs` 偵測組態異動。

刻意把「DB 查詢」(`fetch_new_log_rows` / `fetch_computer_names`，需要真正連線)
與「資料轉換」(`build_alerts_from_log_rows`，純函式)分開，
後者才是最值得單元測試覆蓋的核心邏輯，不需要真的連 MariaDB 就能測。

只執行 SELECT，不會也不應該對 GLPI 的資料表做任何寫入。
"""
from __future__ import annotations

from typing import Any

from .models import SOURCE_INVENTORY_DIFF, SEVERITY_NORMAL, Alert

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
) -> list[Alert]:
    """純函式：把 glpi_logs 的原始列轉成統一的 Alert 格式。可離線單元測試。

    目前只處理 itemtype == 'Computer' 的列（watched_itemtypes 預設即為
    ["Computer"]），host 會用 glpi_computers.name；找不到名稱時退回
    `Computer#<id>` 避免遺失這筆告警。

    `excluded_itemtype_links` 用來濾掉特定 `itemtype_link`（例如預設的
    `Item_Process`：GLPI-Agent 每次 inventory 回報的行程快照，幾乎每次都
    變動，對組態異動通知沒有價值）。清單為空/未提供時不過濾任何東西。
    """
    excluded = set(excluded_itemtype_links or [])
    alerts: list[Alert] = []
    for row in rows:
        if row.get("itemtype_link") in excluded:
            continue
        items_id = row["items_id"]
        if row["itemtype"] == "Computer":
            host = computer_names.get(items_id, f"Computer#{items_id}")
        else:
            host = f"{row['itemtype']}#{items_id}"

        field = row.get("itemtype_link") or "欄位"
        old_value = row.get("old_value")
        new_value = row.get("new_value")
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
                },
            )
        )
    return alerts


def compute_new_watermark(rows: list[dict[str, Any]], previous: int) -> int:
    """純函式：依這批 rows 算出新的水位（glpi_logs.id 最大值），沒有新 rows 就維持原值。"""
    if not rows:
        return previous
    return max(previous, max(r["id"] for r in rows))
