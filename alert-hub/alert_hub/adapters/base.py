"""Adapter 共用介面。

每個告警來源（組態異動 / EDR / 目錄監控...）都實作一個 Adapter 子類別，
只需要提供 `collect()`，把自己來源的原始事件轉成 `list[Alert]` 回傳即可。
collect() 內部自行負責：
  - 如何連到自己的來源（DB 查詢 / webhook 收到的佇列 / 檔案系統事件...）
  - 如何避免重複處理（通常會用 store.get_source_watermark /
    set_source_watermark 記錄自己讀取到哪裡）

呼叫端（cli.run）只依賴這個介面，不關心各 adapter 內部怎麼實作，
所以新增一個來源不需要更動 dispatcher/store 或其他 adapter。
"""
from __future__ import annotations

import abc

from ..models import Alert
from ..store import AlertStore


class Adapter(abc.ABC):
    """所有告警來源 adapter 的基底類別。"""

    #: 對應 models.py 裡的 SOURCE_* 常數，寫入 Alert.source_type 時應使用這個值。
    source_type: str

    @abc.abstractmethod
    def collect(self, store: AlertStore) -> list[Alert]:
        """抓取自上次水位之後的新事件，轉成 Alert 清單回傳（不含已經 collect 過的事件）。

        實作時務必：
          1. 從 `store` 讀取自己上次處理到哪裡（source_watermarks）
          2. 只回傳水位之後的新事件
          3. 呼叫端會把回傳的 Alert 寫入 store 的告警佇列；
             watermark 的推進建議在這個方法內部，資料確定可成功轉換後就更新，
             避免「已回傳給呼叫端但程式中途掛掉，watermark 卻沒推進」而重複
        """
        raise NotImplementedError
