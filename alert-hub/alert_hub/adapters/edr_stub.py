"""Trend EDR（Vision One / Deep Security / Apex One...）告警介面骨架。

TODO（待 Trend EDR API 細節確定後實作）：
  1. 依選用的 Trend 產品，決定取得告警的方式：
     - Vision One：通常是呼叫其 REST API（Workbench Alerts）輪詢，或訂閱其
       webhook/Syslog 轉送。
     - Deep Security / Apex One：可能走 Syslog/CEF 轉送，或各自的 Manager API。
  2. 在 `collect()` 內：
     a. 用類似 inventory_diff 的方式記錄水位（例如上次處理到的告警 ID 或時間戳），
        存進 `store.get_source_watermark(self.source_type)` /
        `store.set_source_watermark(...)`，避免重複通知。
     b. 把 Trend 回傳的原始告警欄位對應成 Alert：
          - host           -> 告警裡的端點主機名稱/IP（可能需要再對應回 GLPI 的
                               glpi_computers.name，可參考 inventory_diff 的
                               fetch_computer_names 寫法）
          - severity       -> 幾乎所有 EDR 偵測事件都應視為 SEVERITY_URGENT
                               （資安事件不應該被 digest 延遲），除非該產品
                               明確標示為低風險/資訊性事件才給 SEVERITY_NORMAL
          - summary        -> 簡短描述（例如偵測到的威脅名稱、動作）
          - detail         -> 保留原始告警的完整欄位（dict），方便事後追查
  3. 範例（僅示意，非實際可用程式碼）：

       alerts = []
       for raw in fetch_from_trend_api(since=watermark):
           alerts.append(Alert(
               source_type=SOURCE_EDR,
               host=raw["endpoint_hostname"],
               severity=SEVERITY_URGENT,
               summary=f"偵測到 {raw['threat_name']}（{raw['detection_type']}）",
               detail=raw,
           ))

本次僅提供介面骨架，`collect()` 預設回傳空清單並記一行 log，
不會擲出例外，因此即使 `adapters.edr.enabled: true` 但尚未實作，
`alert-hub run` 仍可正常執行其餘 adapter。
"""
from __future__ import annotations

import logging

from ..models import Alert
from ..store import AlertStore
from .base import Adapter

logger = logging.getLogger(__name__)


class EdrAdapter(Adapter):
    source_type = "edr"

    def __init__(self, extra_config: dict | None = None):
        self.extra_config = extra_config or {}

    def collect(self, store: AlertStore) -> list[Alert]:
        logger.info(
            "EDR adapter 尚未實作對接（Trend Vision One/Deep Security/Apex One API 細節未確定），"
            "本次 collect() 不產生任何告警。"
        )
        return []
