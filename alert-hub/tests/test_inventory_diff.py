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

# 一筆 DeviceNetworkCard 雜訊列，模擬同一次 digest 裡短時間內多次
# 新增/移除交替（VPN 虛擬網卡、睡眠喚醒造成）。
NETWORK_CARD_NOISE_ROW = {
    "id": 23,
    "itemtype": "Computer",
    "items_id": 1,
    "itemtype_link": "DeviceNetworkCard",
    "linked_action": 0,
    "user_name": None,
    "date_mod": "2026-11-20 21:00:00",
    "id_search_option": 0,
    "old_value": "",
    "new_value": "網路卡 項目 (1)",
    "old_id": None,
    "new_id": None,
}

# 一筆 DeviceSoundCard 雜訊列，模擬同一個實體音效裝置因語系翻譯不同
# （英文/中文裝置名稱）而被記錄成新增/移除交替。
SOUND_CARD_NOISE_ROW = {
    "id": 24,
    "itemtype": "Computer",
    "items_id": 1,
    "itemtype_link": "DeviceSoundCard",
    "linked_action": 0,
    "user_name": None,
    "date_mod": "2026-11-20 22:00:00",
    "id_search_option": 0,
    "old_value": "High Definition Audio Device (2)",
    "new_value": "High Definition Audio 裝置 (1)",
    "old_id": None,
    "new_id": None,
}

# 一筆「欄位」(itemtype_link 為空) 的時間戳記雜訊，例如「最後連線時間」。
TIMESTAMP_NOISE_ROW = {
    "id": 14,
    "itemtype": "Computer",
    "items_id": 1,
    "itemtype_link": None,
    "linked_action": 0,
    "user_name": None,
    "date_mod": "2026-11-20 12:00:00",
    "id_search_option": 9999,
    "old_value": "2026-11-30 13:29:28",
    "new_value": "2026-12-01 14:05:27",
    "old_id": None,
    "new_id": None,
}

# 只有 old_value 是時間戳記、new_value 不是，不應被誤判為雜訊。
PARTIAL_TIMESTAMP_ROW_OLD = {
    "id": 15,
    "itemtype": "Computer",
    "items_id": 1,
    "itemtype_link": None,
    "linked_action": 0,
    "user_name": None,
    "date_mod": "2026-11-20 13:00:00",
    "id_search_option": 1,
    "old_value": "2026-11-30 13:29:28",
    "new_value": "march/admin",
    "old_id": None,
    "new_id": None,
}

# 只有 new_value 是時間戳記、old_value 不是，不應被誤判為雜訊。
PARTIAL_TIMESTAMP_ROW_NEW = {
    "id": 16,
    "itemtype": "Computer",
    "items_id": 1,
    "itemtype_link": None,
    "linked_action": 0,
    "user_name": None,
    "date_mod": "2026-11-20 14:00:00",
    "id_search_option": 1,
    "old_value": "march",
    "new_value": "2026-12-01 14:05:27",
    "old_id": None,
    "new_id": None,
}

# 「最後登入使用者」之類的欄位，用 id_search_option 排除清單過濾。
LAST_USER_ROW = {
    "id": 17,
    "itemtype": "Computer",
    "items_id": 1,
    "itemtype_link": None,
    "linked_action": 0,
    "user_name": None,
    "date_mod": "2026-11-20 15:00:00",
    "id_search_option": 42,
    "old_value": "march",
    "new_value": "march/admin",
    "old_id": None,
    "new_id": None,
}

# Software itemtype_link：純新增安裝（old_value 為空，new_value 不是版本升級格式）。
SOFTWARE_INSTALL_ROW = {
    "id": 18,
    "itemtype": "Computer",
    "items_id": 1,
    "itemtype_link": "Software",
    "linked_action": 0,
    "user_name": None,
    "date_mod": "2026-11-20 16:00:00",
    "id_search_option": 160,
    "old_value": "",
    "new_value": "tree - 2.1.1-2",
    "old_id": None,
    "new_id": None,
}

# Software itemtype_link：純移除（new_value 為空）。
SOFTWARE_UNINSTALL_ROW = {
    "id": 19,
    "itemtype": "Computer",
    "items_id": 1,
    "itemtype_link": "Software",
    "linked_action": 0,
    "user_name": None,
    "date_mod": "2026-11-20 17:00:00",
    "id_search_option": 160,
    "old_value": "tree - 2.1.1-2",
    "new_value": "",
    "old_id": None,
    "new_id": None,
}

# Software itemtype_link：版本升級，套件名稱不含連字號。
SOFTWARE_UPGRADE_ROW_LIBC6 = {
    "id": 20,
    "itemtype": "Computer",
    "items_id": 1,
    "itemtype_link": "Software",
    "linked_action": 0,
    "user_name": None,
    "date_mod": "2026-11-20 18:00:00",
    "id_search_option": 160,
    "old_value": "",
    "new_value": "libc6 - 2.39-0ubuntu8.9 -> 2.39-0ubuntu8.12",
    "old_id": None,
    "new_id": None,
}

# Software itemtype_link：版本升級，套件名稱本身含連字號。
SOFTWARE_UPGRADE_ROW_CHROME = {
    "id": 21,
    "itemtype": "Computer",
    "items_id": 1,
    "itemtype_link": "Software",
    "linked_action": 0,
    "user_name": None,
    "date_mod": "2026-11-20 19:00:00",
    "id_search_option": 160,
    "old_value": "",
    "new_value": "google-chrome-stable - 157.0.8103.50-1 -> 157.0.8103.78-1",
    "old_id": None,
    "new_id": None,
}

# Software itemtype_link：版本升級，套件名稱本身含數字/連字號版本字樣。
SOFTWARE_UPGRADE_ROW_LINUX_HEADERS = {
    "id": 22,
    "itemtype": "Computer",
    "items_id": 1,
    "itemtype_link": "Software",
    "linked_action": 0,
    "user_name": None,
    "date_mod": "2026-11-20 20:00:00",
    "id_search_option": 160,
    "old_value": "",
    "new_value": "linux-headers-6.8.0-151 - 6.8.0-151.151 -> 6.8.0-152.152",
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

    def test_default_excluded_itemtype_links_filters_device_network_card(self):
        rows = [r for r in SAMPLE_ROWS if r["itemtype"] == "Computer"] + [NETWORK_CARD_NOISE_ROW]
        alerts = build_alerts_from_log_rows(
            rows,
            computer_names={1: "desktop-01"},
            excluded_itemtype_links=["Item_Process", "Item_Environment", "DeviceNetworkCard"],
        )
        self.assertEqual([a.detail["glpi_log_id"] for a in alerts], [10, 11])

    def test_default_excluded_itemtype_links_filters_device_sound_card(self):
        rows = [r for r in SAMPLE_ROWS if r["itemtype"] == "Computer"] + [SOUND_CARD_NOISE_ROW]
        alerts = build_alerts_from_log_rows(
            rows,
            computer_names={1: "desktop-01"},
            excluded_itemtype_links=[
                "Item_Process",
                "Item_Environment",
                "DeviceNetworkCard",
                "DeviceSoundCard",
            ],
        )
        self.assertEqual([a.detail["glpi_log_id"] for a in alerts], [10, 11])

    def test_exclude_timestamp_only_changes_filters_full_timestamp_pair(self):
        rows = [TIMESTAMP_NOISE_ROW]
        alerts = build_alerts_from_log_rows(
            rows, computer_names={1: "desktop-01"}, exclude_timestamp_only_changes=True
        )
        self.assertEqual(alerts, [])

    def test_exclude_timestamp_only_changes_disabled_keeps_row(self):
        rows = [TIMESTAMP_NOISE_ROW]
        alerts = build_alerts_from_log_rows(
            rows, computer_names={1: "desktop-01"}, exclude_timestamp_only_changes=False
        )
        self.assertEqual([a.detail["glpi_log_id"] for a in alerts], [14])

    def test_exclude_timestamp_only_changes_does_not_misfire_on_partial_match(self):
        rows = [PARTIAL_TIMESTAMP_ROW_OLD, PARTIAL_TIMESTAMP_ROW_NEW]
        alerts = build_alerts_from_log_rows(
            rows, computer_names={1: "desktop-01"}, exclude_timestamp_only_changes=True
        )
        self.assertEqual([a.detail["glpi_log_id"] for a in alerts], [15, 16])

    def test_excluded_id_search_options_filters_matching_rows(self):
        rows = [LAST_USER_ROW, PARTIAL_TIMESTAMP_ROW_NEW]
        alerts = build_alerts_from_log_rows(
            rows, computer_names={1: "desktop-01"}, excluded_id_search_options=[42]
        )
        self.assertEqual([a.detail["glpi_log_id"] for a in alerts], [16])

    def test_excluded_id_search_options_does_not_affect_other_rows(self):
        rows = [LAST_USER_ROW, PARTIAL_TIMESTAMP_ROW_NEW]
        alerts = build_alerts_from_log_rows(
            rows, computer_names={1: "desktop-01"}, excluded_id_search_options=[9999]
        )
        self.assertEqual(
            sorted(a.detail["glpi_log_id"] for a in alerts), [16, 17]
        )

    def test_all_three_filters_are_independent_and_combine(self):
        rows = [
            PROCESS_NOISE_ROW,
            TIMESTAMP_NOISE_ROW,
            LAST_USER_ROW,
            PARTIAL_TIMESTAMP_ROW_NEW,
        ]
        alerts = build_alerts_from_log_rows(
            rows,
            computer_names={1: "desktop-01"},
            excluded_itemtype_links=["Item_Process"],
            exclude_timestamp_only_changes=True,
            excluded_id_search_options=[42],
        )
        # 只有 PARTIAL_TIMESTAMP_ROW_NEW (id=16) 應該存活，其他三筆各自
        # 因為 itemtype_link / 時間戳記 / id_search_option 被過濾掉。
        self.assertEqual([a.detail["glpi_log_id"] for a in alerts], [16])

    def test_software_pure_install_keeps_existing_behavior(self):
        row = dict(SOFTWARE_INSTALL_ROW)
        alerts = build_alerts_from_log_rows([row], computer_names={1: "desktop-01"})
        self.assertEqual(len(alerts), 1)
        detail = alerts[0].detail
        self.assertEqual(detail["change_type"], "install")
        self.assertEqual(detail["old_value"], "")
        self.assertEqual(detail["new_value"], "tree - 2.1.1-2")
        self.assertEqual(detail["raw_old_value"], "")
        self.assertEqual(detail["raw_new_value"], "tree - 2.1.1-2")
        self.assertIn("tree - 2.1.1-2", alerts[0].summary)

    def test_software_pure_uninstall_keeps_existing_behavior(self):
        row = dict(SOFTWARE_UNINSTALL_ROW)
        alerts = build_alerts_from_log_rows([row], computer_names={1: "desktop-01"})
        self.assertEqual(len(alerts), 1)
        detail = alerts[0].detail
        self.assertEqual(detail["change_type"], "uninstall")
        self.assertEqual(detail["old_value"], "tree - 2.1.1-2")
        self.assertEqual(detail["new_value"], "")
        self.assertEqual(detail["raw_old_value"], "tree - 2.1.1-2")
        self.assertEqual(detail["raw_new_value"], "")

    def test_software_upgrade_libc6_is_parsed(self):
        row = dict(SOFTWARE_UPGRADE_ROW_LIBC6)
        alerts = build_alerts_from_log_rows([row], computer_names={1: "desktop-01"})
        detail = alerts[0].detail
        self.assertEqual(detail["change_type"], "upgrade")
        self.assertEqual(detail["old_value"], "2.39-0ubuntu8.9")
        self.assertEqual(detail["new_value"], "2.39-0ubuntu8.12")
        self.assertEqual(detail["raw_old_value"], "")
        self.assertEqual(
            detail["raw_new_value"], "libc6 - 2.39-0ubuntu8.9 -> 2.39-0ubuntu8.12"
        )
        self.assertIn("libc6", alerts[0].summary)
        self.assertIn("'2.39-0ubuntu8.9'", alerts[0].summary)
        self.assertIn("'2.39-0ubuntu8.12'", alerts[0].summary)

    def test_software_upgrade_google_chrome_is_parsed(self):
        row = dict(SOFTWARE_UPGRADE_ROW_CHROME)
        alerts = build_alerts_from_log_rows([row], computer_names={1: "desktop-01"})
        detail = alerts[0].detail
        self.assertEqual(detail["change_type"], "upgrade")
        self.assertEqual(detail["old_value"], "157.0.8103.50-1")
        self.assertEqual(detail["new_value"], "157.0.8103.78-1")
        self.assertIn("google-chrome-stable", alerts[0].summary)

    def test_software_upgrade_linux_headers_is_parsed(self):
        row = dict(SOFTWARE_UPGRADE_ROW_LINUX_HEADERS)
        alerts = build_alerts_from_log_rows([row], computer_names={1: "desktop-01"})
        detail = alerts[0].detail
        self.assertEqual(detail["change_type"], "upgrade")
        self.assertEqual(detail["old_value"], "6.8.0-151.151")
        self.assertEqual(detail["new_value"], "6.8.0-152.152")
        self.assertIn("linux-headers-6.8.0-151", alerts[0].summary)

    def test_non_software_itemtype_link_unaffected_by_change_type(self):
        rows = [r for r in SAMPLE_ROWS if r["itemtype"] == "Computer"]
        alerts = build_alerts_from_log_rows(rows, computer_names={1: "desktop-01"})
        for alert in alerts:
            self.assertIsNone(alert.detail["change_type"])
            self.assertEqual(alert.detail["raw_old_value"], alert.detail["old_value"])
            self.assertEqual(alert.detail["raw_new_value"], alert.detail["new_value"])

    def test_software_new_value_with_arrow_like_text_not_misparsed_as_upgrade(self):
        # new_value 剛好含有 "->" 字樣，但不是「名稱 - 舊版 -> 新版」格式
        # （缺少可切出名稱/舊版的 " - "），不應該被誤判成 upgrade。
        row = dict(SOFTWARE_INSTALL_ROW)
        row["new_value"] = "custom-tool -> enabled"
        alerts = build_alerts_from_log_rows([row], computer_names={1: "desktop-01"})
        detail = alerts[0].detail
        self.assertEqual(detail["change_type"], "install")
        self.assertEqual(detail["new_value"], "custom-tool -> enabled")


if __name__ == "__main__":
    unittest.main()
