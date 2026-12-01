#!/usr/bin/env python3
"""cron/systemd timer 呼叫的進入點。

範例（/etc/cron.d/alert-hub）：
    */10 * * * * alert-hub cd /opt/alert-hub && /usr/bin/python3 run.py run --config /etc/alert-hub/config.yaml

等同於 `python3 -m alert_hub.cli`，獨立成這支檔案只是讓 cron 設定更直覺
（不需要處理 PYTHONPATH/模組路徑）。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from alert_hub.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
