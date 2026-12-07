import unittest

import _pathfix  # noqa: F401

from alert_hub.config import parse_config
from alert_hub.dispatcher import dedupe_alerts_by_host_summary, dispatch_digest, dispatch_urgent
from alert_hub.models import SOURCE_INVENTORY_DIFF, SEVERITY_NORMAL, SEVERITY_URGENT, Alert
from alert_hub.store import AlertStore


class FakeMailer:
    def __init__(self):
        self.sent = []  # list of (to_addrs, subject, body)

    def send(self, to_addrs, subject, body):
        self.sent.append((list(to_addrs), subject, body))


def make_config(interval_hours=24):
    return parse_config(
        {
            "glpi_db": {
                "host": "localhost",
                "database": "glpi",
                "user": "ro",
                "password": "x",
            },
            "digest": {"interval_hours": interval_hours},
            "recipients": {
                "default": ["it-admin@example.com"],
                "by_severity": {"urgent": ["security-team@example.com"]},
            },
            "smtp": {"host": "smtp.local", "from_address": "alert-hub@example.com"},
        }
    )


def make_alert(host, summary, severity=SEVERITY_NORMAL):
    return Alert(
        source_type=SOURCE_INVENTORY_DIFF,
        host=host,
        severity=severity,
        summary=summary,
        detail={},
    )


class DedupeAlertsByHostSummaryTests(unittest.TestCase):
    def test_keeps_first_occurrence_of_duplicate_host_summary(self):
        alerts = [
            make_alert("host-a", "軟體 Edge Update 由 '1.0' 變更為 '1.1'"),
            make_alert("host-a", "軟體 Edge Update 由 '1.0' 變更為 '1.1'"),
            make_alert("host-a", "軟體 Edge Update 由 '1.0' 變更為 '1.1'"),
        ]
        deduped = dedupe_alerts_by_host_summary(alerts)
        self.assertEqual(len(deduped), 1)
        self.assertIs(deduped[0], alerts[0])

    def test_different_hosts_with_same_summary_are_not_merged(self):
        alerts = [
            make_alert("host-a", "軟體 Edge Update 由 '1.0' 變更為 '1.1'"),
            make_alert("host-b", "軟體 Edge Update 由 '1.0' 變更為 '1.1'"),
        ]
        deduped = dedupe_alerts_by_host_summary(alerts)
        self.assertEqual(len(deduped), 2)

    def test_same_host_with_different_summary_are_not_merged(self):
        alerts = [
            make_alert("host-a", "軟體 Edge Update 由 '1.0' 變更為 '1.1'"),
            make_alert("host-a", "軟體 rsyslog 由 '8.1' 變更為 '8.2'"),
        ]
        deduped = dedupe_alerts_by_host_summary(alerts)
        self.assertEqual(len(deduped), 2)

    def test_empty_list_returns_empty_list(self):
        self.assertEqual(dedupe_alerts_by_host_summary([]), [])


class DigestDispatchDedupeTests(unittest.TestCase):
    def test_duplicate_alerts_collapse_to_one_line_in_digest_body(self):
        store = AlertStore(":memory:")
        config = make_config()
        mailer = FakeMailer()
        summary = "軟體 Microsoft Edge Update 由 '1.3.319.43' 變更為 '1.3.323.19'"
        store.add_alert(make_alert("DESKTOP-9747BJ3", summary))
        store.add_alert(make_alert("DESKTOP-9747BJ3", summary))
        store.add_alert(make_alert("DESKTOP-9747BJ3", summary))

        sent = dispatch_digest(store, config, mailer)

        # 回傳/記錄的寄出筆數應該對應信件實際出現的筆數（去重後），
        # 但三筆重複的告警仍全部標記為已處理，不會留到下一輪。
        self.assertEqual(sent, 1)
        self.assertEqual(len(mailer.sent), 1)
        _, subject, body = mailer.sent[0]
        self.assertIn("1 筆", subject)
        self.assertEqual(body.count(summary), 1)
        # 重複的告警都應該被標記為已寄送，不會留在待處理清單裡又在下一輪重新出現。
        self.assertEqual(store.get_pending_alerts(SEVERITY_NORMAL), [])

    def test_non_duplicate_alerts_all_appear(self):
        store = AlertStore(":memory:")
        config = make_config()
        mailer = FakeMailer()
        store.add_alert(make_alert("host-a", "軟體 rsyslog 由 '8.1' 變更為 '8.2'"))
        store.add_alert(make_alert("host-b", "軟體 rsyslog 由 '8.1' 變更為 '8.2'"))

        sent = dispatch_digest(store, config, mailer)

        self.assertEqual(sent, 2)
        _, subject, body = mailer.sent[0]
        self.assertIn("2 筆", subject)
        self.assertIn("host-a", body)
        self.assertIn("host-b", body)

    def test_sent_count_matches_deduped_count_not_raw_count(self):
        # 回歸測試：確保 dispatch_digest() 回傳的筆數跟信件內容的去重筆數
        # 一致，而不是去重前的原始筆數（曾經有 bug 回傳未去重的筆數）。
        store = AlertStore(":memory:")
        config = make_config()
        mailer = FakeMailer()
        dup_summary = "軟體 rsyslog 由 '8.1' 變更為 '8.2'"
        store.add_alert(make_alert("host-a", dup_summary))
        store.add_alert(make_alert("host-a", dup_summary))
        store.add_alert(make_alert("host-a", dup_summary))
        store.add_alert(make_alert("host-b", "軟體 tree 由 '' 變更為 '2.1.1-2'"))

        sent = dispatch_digest(store, config, mailer)

        # 4 筆原始告警，去重後只剩 2 筆（host-a 的 3 筆重複收斂成 1 筆）。
        self.assertEqual(sent, 2)
        _, subject, _ = mailer.sent[0]
        self.assertIn("2 筆", subject)
        # 但全部 4 筆原始告警都應該被標記為已處理，不會留到下一輪。
        self.assertEqual(store.get_pending_alerts(SEVERITY_NORMAL), [])


class UrgentDispatchDedupeTests(unittest.TestCase):
    def test_duplicate_urgent_alerts_collapse_to_one_line(self):
        store = AlertStore(":memory:")
        config = make_config()
        mailer = FakeMailer()
        summary = "P0 目錄 /etc 發生異動"
        store.add_alert(make_alert("server-01", summary, severity=SEVERITY_URGENT))
        store.add_alert(make_alert("server-01", summary, severity=SEVERITY_URGENT))

        sent = dispatch_urgent(store, config, mailer)

        # 回傳/記錄的寄出筆數應該對應信件實際出現的筆數（去重後），
        # 但兩筆重複的告警仍全部標記為已處理，不會留到下一輪。
        self.assertEqual(sent, 1)
        self.assertEqual(len(mailer.sent), 1)
        _, subject, body = mailer.sent[0]
        self.assertIn("1 筆", subject)
        self.assertEqual(body.count(summary), 1)
        self.assertEqual(store.get_pending_alerts(SEVERITY_URGENT), [])


if __name__ == "__main__":
    unittest.main()
