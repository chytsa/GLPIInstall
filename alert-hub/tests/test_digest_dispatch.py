import datetime
import unittest

import _pathfix  # noqa: F401

from alert_hub.config import parse_config
from alert_hub.dispatcher import dispatch_digest
from alert_hub.models import SOURCE_INVENTORY_DIFF, SEVERITY_NORMAL, Alert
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
            "recipients": {"default": ["it-admin@example.com"]},
            "smtp": {"host": "smtp.local", "from_address": "alert-hub@example.com"},
        }
    )


def add_normal_alert(store, host="host-a", summary="變更"):
    store.add_alert(
        Alert(
            source_type=SOURCE_INVENTORY_DIFF,
            host=host,
            severity=SEVERITY_NORMAL,
            summary=summary,
            detail={},
        )
    )


class DigestDispatchTests(unittest.TestCase):
    def test_first_run_sends_all_pending_normal_alerts(self):
        store = AlertStore(":memory:")
        config = make_config()
        mailer = FakeMailer()
        add_normal_alert(store, "host-a")
        add_normal_alert(store, "host-b")

        sent = dispatch_digest(store, config, mailer)

        self.assertEqual(sent, 2)
        self.assertEqual(len(mailer.sent), 1)
        to_addrs, subject, body = mailer.sent[0]
        self.assertEqual(to_addrs, ["it-admin@example.com"])
        self.assertIn("host-a", body)
        self.assertIn("host-b", body)
        # 寄出後應標記 dispatched，不會再被撈到
        self.assertEqual(store.get_pending_alerts(SEVERITY_NORMAL), [])

    def test_second_call_within_interval_does_not_resend(self):
        store = AlertStore(":memory:")
        config = make_config(interval_hours=24)
        mailer = FakeMailer()
        now = datetime.datetime.now(datetime.timezone.utc)

        add_normal_alert(store, "host-a")
        dispatch_digest(store, config, mailer, now=now)
        self.assertEqual(len(mailer.sent), 1)

        # 新的一筆告警在間隔內產生，間隔還沒到不應該馬上又寄一次
        add_normal_alert(store, "host-b")
        sent = dispatch_digest(store, config, mailer, now=now + datetime.timedelta(hours=1))

        self.assertEqual(sent, 0)
        self.assertEqual(len(mailer.sent), 1)
        # 但告警仍然待處理，等間隔到了才會被撈出
        self.assertEqual(len(store.get_pending_alerts(SEVERITY_NORMAL)), 1)

    def test_sends_again_once_interval_elapsed(self):
        store = AlertStore(":memory:")
        config = make_config(interval_hours=24)
        mailer = FakeMailer()
        now = datetime.datetime.now(datetime.timezone.utc)

        add_normal_alert(store, "host-a")
        dispatch_digest(store, config, mailer, now=now)

        add_normal_alert(store, "host-b")
        sent = dispatch_digest(store, config, mailer, now=now + datetime.timedelta(hours=25))

        self.assertEqual(sent, 1)
        self.assertEqual(len(mailer.sent), 2)
        self.assertIn("host-b", mailer.sent[1][2])


if __name__ == "__main__":
    unittest.main()
