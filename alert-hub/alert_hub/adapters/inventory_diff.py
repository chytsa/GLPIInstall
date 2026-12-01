"""真正運作的 adapter：讀 GLPI `glpi_logs` 偵測組態異動。"""
from __future__ import annotations

from .. import glpi_source
from ..models import SOURCE_INVENTORY_DIFF, Alert
from ..store import AlertStore
from .base import Adapter


class InventoryDiffAdapter(Adapter):
    source_type = SOURCE_INVENTORY_DIFF

    def __init__(
        self,
        db_config,
        watched_itemtypes: list[str] | None = None,
        excluded_itemtype_links: list[str] | None = None,
        exclude_timestamp_only_changes: bool | None = None,
        excluded_id_search_options: list[int] | None = None,
    ):
        self.db_config = db_config
        self.watched_itemtypes = watched_itemtypes or db_config.watched_itemtypes
        self.excluded_itemtype_links = (
            excluded_itemtype_links
            if excluded_itemtype_links is not None
            else db_config.excluded_itemtype_links
        )
        self.exclude_timestamp_only_changes = (
            exclude_timestamp_only_changes
            if exclude_timestamp_only_changes is not None
            else db_config.exclude_timestamp_only_changes
        )
        self.excluded_id_search_options = (
            excluded_id_search_options
            if excluded_id_search_options is not None
            else db_config.excluded_id_search_options
        )

    def collect(self, store: AlertStore) -> list[Alert]:
        watermark = int(store.get_source_watermark(self.source_type) or 0)

        conn = glpi_source.connect(self.db_config)
        try:
            rows = glpi_source.fetch_new_log_rows(conn, watermark, self.watched_itemtypes)
            computer_ids = [r["items_id"] for r in rows if r["itemtype"] == "Computer"]
            computer_names = glpi_source.fetch_computer_names(conn, computer_ids)
        finally:
            conn.close()

        alerts = glpi_source.build_alerts_from_log_rows(
            rows,
            computer_names,
            self.excluded_itemtype_links,
            self.exclude_timestamp_only_changes,
            self.excluded_id_search_options,
        )
        new_watermark = glpi_source.compute_new_watermark(rows, watermark)
        if new_watermark != watermark:
            store.set_source_watermark(self.source_type, str(new_watermark))
        return alerts
