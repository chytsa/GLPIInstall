import datetime
import unittest

import _pathfix  # noqa: F401

from alert_hub.config import parse_config
from alert_hub.dispatcher import dispatch_digest, dispatch_urgent
from alert_hub.models import (
    SOURCE_DIRECTORY_MONITOR,
    SOURCE_INVENTORY_DIFF,
    SEVERITY_NORMAL,
    SEVERITY_URGENT,
    Alert,
)
from alert_hub.store import AlertStore


class FakeMailer:
    def __init__(self):
        self.sent = []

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


class UrgentBypassTests(unittest.TestCase):
    def test_urgent_alert_is_sent_immediately_regardless_of_digest_state(self):
        store = AlertStore(":memory:")
        config = make_config(interval_hours=24)
        mailer = FakeMailer()

        # 從沒寄過任何 digest（watermark 不存在），urgent 仍應立即被寄送
        store.add_alert(
            Alert(
                source_type=SOURCE_DIRECTORY_MONITOR,
                host="server-01",
                severity=SEVERITY_URGENT,
                summary="P0 目錄 /etc 發生異動",
                detail={"path": "/etc/passwd"},
            )
        )

        sent = dispatch_urgent(store, config, mailer)

        self.assertEqual(sent, 1)
        self.assertEqual(len(mailer.sent), 1)
        to_addrs, subject, body = mailer.sent[0]
        self.assertEqual(to_addrs, ["security-team@example.com"])
        self.assertIn("緊急", subject)
        self.assertEqual(store.get_pending_alerts(SEVERITY_URGENT), [])

    def test_urgent_not_blocked_by_recent_digest_send(self):
        store = AlertStore(":memory:")
        config = make_config(interval_hours=24)
        mailer = FakeMailer()
        now = datetime.datetime.now(datetime.timezone.utc)

        # 先讓 normal digest 剛寄出（群組水位剛更新）
        store.add_alert(
            Alert(
                source_type=SOURCE_INVENTORY_DIFF,
                host="server-02",
                severity=SEVERITY_NORMAL,
                summary="記憶體變更",
                detail={},
            )
        )
        dispatch_digest(store, config, mailer, now=now)
        self.assertEqual(len(mailer.sent), 1)

        # 緊接著一分鐘內又有 urgent 告警，不應該被 digest 的間隔卡住
        store.add_alert(
            Alert(
                source_type=SOURCE_DIRECTORY_MONITOR,
                host="server-02",
                severity=SEVERITY_URGENT,
                summary="P0 目錄異動",
                detail={"path": "/etc/shadow"},
            )
        )
        sent = dispatch_urgent(store, config, mailer)

        self.assertEqual(sent, 1)
        self.assertEqual(len(mailer.sent), 2)

    def test_no_pending_urgent_sends_nothing(self):
        store = AlertStore(":memory:")
        config = make_config()
        mailer = FakeMailer()

        sent = dispatch_urgent(store, config, mailer)

        self.assertEqual(sent, 0)
        self.assertEqual(mailer.sent, [])


if __name__ == "__main__":
    unittest.main()
