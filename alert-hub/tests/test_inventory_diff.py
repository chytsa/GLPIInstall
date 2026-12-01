import unittest

import _pathfix  # noqa: F401

from alert_hub.glpi_source import (
    build_alerts_from_log_rows,
    compute_new_watermark,
    fetch_new_log_rows,
)


class FakeCursor:
    def __init__(self, rows):
        self._rows = rows
        self._result = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params):
        since_id = params[0]
        itemtypes = params[1:]
        self._result = [
            r for r in self._rows if r["id"] > since_id and r["itemtype"] in itemtypes
        ]
        self._result.sort(key=lambda r: r["id"])

    def fetchall(self):
        return self._result


class FakeConn:
    def __init__(self, rows):
        self._rows = rows

    def cursor(self):
        return FakeCursor(self._rows)


SAMPLE_ROWS = [
    {
        "id": 10,
        "itemtype": "Computer",
        "items_id": 1,
        "itemtype_link": "memory",
        "linked_action": 0,
        "user_name": None,
        "date_mod": "2026-11-20 08:00:00",
        "id_search_option": 0,
        "old_value": "8192",
        "new_value": "16384",
        "old_id": None,
        "new_id": None,
    },
    {
        "id": 11,
        "itemtype": "Computer",
        "items_id": 2,
        "itemtype_link": "os_version",
        "linked_action": 0,
        "user_name": None,
        "date_mod": "2026-11-20 09:00:00",
        "id_search_option": 0,
        "old_value": "22.04",
        "new_value": "24.04",
        "old_id": None,
        "new_id": None,
    },
    {
        "id": 12,
        "itemtype": "Software",
        "items_id": 99,
        "itemtype_link": "version",
        "linked_action": 0,
        "user_name": None,
        "date_mod": "2026-11-20 10:00:00",
        "id_search_option": 0,
        "old_value": "1.0",
        "new_value": "1.1",
        "old_id": None,
        "new_id": None,
    },
]

# 另外準備一筆 Item_Process 雜訊列，獨立於 SAMPLE_ROWS 之外，
# 避免影響既有 fetch_new_log_rows 相關測試的筆數斷言。
PROCESS_NOISE_ROW = {
    "id": 13,
    "itemtype": "Computer",
    "items_id": 1,
    "itemtype_link": "Item_Process",
    "linked_action": 0,
    "user_name": None,
    "date_mod": "2026-11-20 11:00:00",
    "id_search_option": 0,
    "old_value": "",
    "new_value": "N/A (1636)",
    "old_id": None,
    "new_id": None,
}


class InventoryDiffDetectorTests(unittest.TestCase):
    def test_only_fetches_rows_after_watermark(self):
        conn = FakeConn(SAMPLE_ROWS)
        rows = fetch_new_log_rows(conn, since_id=10, itemtypes=["Computer", "Software"])
        self.assertEqual([r["id"] for r in rows], [11, 12])

    def test_itemtype_filter_applies(self):
        conn = FakeConn(SAMPLE_ROWS)
        rows = fetch_new_log_rows(conn, since_id=0, itemtypes=["Computer"])
        self.assertEqual([r["id"] for r in rows], [10, 11])

    def test_build_alerts_uses_computer_name_and_falls_back(self):
        rows = [r for r in SAMPLE_ROWS if r["itemtype"] == "Computer"]
        alerts = build_alerts_from_log_rows(rows, computer_names={1: "desktop-01"})
        self.assertEqual(len(alerts), 2)
        self.assertEqual(alerts[0].host, "desktop-01")
        self.assertIn("desktop-01", alerts[0].summary)
        # items_id=2 沒有在 computer_names 裡，應該退回 Computer#2 而不是整筆遺失
        self.assertEqual(alerts[1].host, "Computer#2")
        self.assertEqual(alerts[1].detail["glpi_log_id"], 11)

    def test_watermark_advances_to_max_id_seen(self):
        rows = fetch_new_log_rows(FakeConn(SAMPLE_ROWS), since_id=0, itemtypes=["Computer"])
        new_watermark = compute_new_watermark(rows, previous=0)
        self.assertEqual(new_watermark, 11)

    def test_watermark_unchanged_when_no_new_rows(self):
        new_watermark = compute_new_watermark([], previous=42)
        self.assertEqual(new_watermark, 42)

    def test_default_excluded_itemtype_links_filters_item_process(self):
        rows = [r for r in SAMPLE_ROWS if r["itemtype"] == "Computer"] + [PROCESS_NOISE_ROW]
        alerts = build_alerts_from_log_rows(
            rows, computer_names={1: "desktop-01"}, excluded_itemtype_links=["Item_Process"]
        )
        self.assertEqual([a.detail["glpi_log_id"] for a in alerts], [10, 11])

    def test_empty_excluded_itemtype_links_filters_nothing(self):
        rows = [r for r in SAMPLE_ROWS if r["itemtype"] == "Computer"] + [PROCESS_NOISE_ROW]
        alerts = build_alerts_from_log_rows(rows, computer_names={1: "desktop-01"}, excluded_itemtype_links=[])
        self.assertEqual([a.detail["glpi_log_id"] for a in alerts], [10, 11, 13])
        # 沒傳 excluded_itemtype_links（None）也應該視為不過濾
        alerts_default_arg = build_alerts_from_log_rows(rows, computer_names={1: "desktop-01"})
        self.assertEqual([a.detail["glpi_log_id"] for a in alerts_default_arg], [10, 11, 13])

    def test_unrelated_itemtype_links_are_kept(self):
        rows = [r for r in SAMPLE_ROWS if r["itemtype"] == "Computer"] + [PROCESS_NOISE_ROW]
        alerts = build_alerts_from_log_rows(
            rows, computer_names={1: "desktop-01"}, excluded_itemtype_links=["Item_Process"]
        )
        kept_links = [a.detail["itemtype_link"] for a in alerts]
        self.assertIn("memory", kept_links)
        self.assertIn("os_version", kept_links)
        self.assertNotIn("Item_Process", kept_links)


if __name__ == "__main__":
    unittest.main()
