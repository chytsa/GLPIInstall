"""alert-hub 的命令列介面。

主要用法（由 cron/systemd timer 定期呼叫）：
    python3 -m alert_hub.cli run --config /etc/alert-hub/config.yaml

其他輔助指令：
    init-db      只建立/檢查 SQLite 狀態檔的 schema，不做其他事
    show-pending 列出目前還沒寄出的 urgent/normal 告警數量，方便除錯
    test-mail    寄一封測試信，驗證 SMTP 設定是否正確
"""
from __future__ import annotations

import argparse
import logging
import sys

from .config import load_config
from .dispatcher import dispatch_digest, dispatch_urgent
from .mailer import Mailer
from .models import SEVERITY_NORMAL, SEVERITY_URGENT
from .store import AlertStore

logger = logging.getLogger(__name__)


def build_adapters(config):
    """依設定檔中 adapters.*.enabled 建立啟用中的 adapter 清單。"""
    from .adapters.directory_monitor_stub import DirectoryMonitorAdapter
    from .adapters.edr_stub import EdrAdapter
    from .adapters.inventory_diff import InventoryDiffAdapter

    adapters = []
    inv_cfg = config.adapters.get("inventory_diff")
    if inv_cfg is None or inv_cfg.enabled:
        adapters.append(InventoryDiffAdapter(config.glpi_db))

    edr_cfg = config.adapters.get("edr")
    if edr_cfg and edr_cfg.enabled:
        adapters.append(EdrAdapter(edr_cfg.extra))

    dm_cfg = config.adapters.get("directory_monitor")
    if dm_cfg and dm_cfg.enabled:
        adapters.append(DirectoryMonitorAdapter(dm_cfg.extra))

    return adapters


def cmd_run(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    with AlertStore(config.state_db_path) as store:
        for adapter in build_adapters(config):
            try:
                alerts = adapter.collect(store)
            except Exception:
                logger.exception("adapter %s 收集告警時發生錯誤，略過本次", adapter.source_type)
                continue
            if alerts:
                store.add_alerts(alerts)
                logger.info("adapter %s 新增 %d 筆告警", adapter.source_type, len(alerts))

        mailer = Mailer(config.smtp)
        urgent_sent = dispatch_urgent(store, config, mailer)
        digest_sent = dispatch_digest(store, config, mailer)
        logger.info("本次執行：urgent 寄出 %d 筆，digest 寄出 %d 筆", urgent_sent, digest_sent)
    return 0


def cmd_init_db(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    with AlertStore(config.state_db_path):
        pass
    print(f"已初始化狀態資料庫：{config.state_db_path}")
    return 0


def cmd_show_pending(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    with AlertStore(config.state_db_path) as store:
        urgent = store.get_pending_alerts(SEVERITY_URGENT)
        normal = store.get_pending_alerts(SEVERITY_NORMAL)
    print(f"待寄 urgent 告警：{len(urgent)} 筆")
    print(f"待寄 normal 告警：{len(normal)} 筆")
    return 0


def cmd_test_mail(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    mailer = Mailer(config.smtp)
    mailer.send(
        args.to.split(","),
        "測試信件",
        "這是 alert-hub 的 SMTP 設定測試信，若收到此信代表設定正確。",
    )
    print(f"已寄出測試信至：{args.to}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    # --config/--verbose 放在共用的 parent parser，讓兩種寫法都能用：
    #   alert-hub --config x.yaml run
    #   alert-hub run --config x.yaml
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--config", default="/etc/alert-hub/config.yaml", help="設定檔路徑")
    common.add_argument("-v", "--verbose", action="store_true", help="顯示 debug 等級的 log")

    parser = argparse.ArgumentParser(prog="alert-hub", parents=[common])
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser(
        "run", parents=[common], help="執行一次：收集告警、立即寄送 urgent、依間隔寄送 digest"
    ).set_defaults(func=cmd_run)
    sub.add_parser("init-db", parents=[common], help="初始化狀態資料庫").set_defaults(func=cmd_init_db)
    sub.add_parser(
        "show-pending", parents=[common], help="列出待寄告警數量"
    ).set_defaults(func=cmd_show_pending)

    test_mail = sub.add_parser("test-mail", parents=[common], help="寄送測試信以驗證 SMTP 設定")
    test_mail.add_argument("--to", required=True, help="收件信箱，可用逗號分隔多個")
    test_mail.set_defaults(func=cmd_test_mail)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    return args.func(args)


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
