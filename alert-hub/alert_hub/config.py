"""設定檔載入與驗證。"""
from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any

import yaml


class ConfigError(ValueError):
    """設定檔缺少必要欄位或格式不正確時拋出。"""


@dataclasses.dataclass
class GlpiDbConfig:
    host: str
    port: int
    database: str
    user: str
    password: str
    watched_itemtypes: list[str]
    excluded_itemtype_links: list[str]
    exclude_timestamp_only_changes: bool
    excluded_id_search_options: list[int]


@dataclasses.dataclass
class DigestConfig:
    interval_hours: float


@dataclasses.dataclass
class SmtpConfig:
    host: str
    port: int
    use_tls: bool
    username: str | None
    password: str | None
    from_address: str
    subject_prefix: str


@dataclasses.dataclass
class RecipientsConfig:
    default: list[str]
    by_source_type: dict[str, list[str]]
    by_severity: dict[str, list[str]]

    def resolve(self, severity: str, source_type: str) -> list[str]:
        """依 by_severity -> by_source_type -> default 的順序解析收件人清單。"""
        if severity in self.by_severity:
            return self.by_severity[severity]
        if source_type in self.by_source_type:
            return self.by_source_type[source_type]
        return self.default


@dataclasses.dataclass
class AdapterConfig:
    enabled: bool
    extra: dict[str, Any]


@dataclasses.dataclass
class AlertHubConfig:
    glpi_db: GlpiDbConfig
    state_db_path: str
    digest: DigestConfig
    recipients: RecipientsConfig
    smtp: SmtpConfig
    adapters: dict[str, AdapterConfig]


def _require(data: dict, key: str, context: str) -> Any:
    if key not in data:
        raise ConfigError(f"設定檔缺少必要欄位：{context}.{key}")
    return data[key]


def load_config(path: str | Path) -> AlertHubConfig:
    """從 YAML 檔載入設定，並驗證必要欄位齊全。"""
    with open(path, "r", encoding="utf-8") as f:
        raw = yaml.safe_load(f) or {}
    return parse_config(raw)


def parse_config(raw: dict) -> AlertHubConfig:
    """把已解析成 dict 的設定內容轉成強型別設定物件（方便測試時直接餵 dict）。"""
    db_raw = _require(raw, "glpi_db", "")
    glpi_db = GlpiDbConfig(
        host=_require(db_raw, "host", "glpi_db"),
        port=int(db_raw.get("port", 3306)),
        database=_require(db_raw, "database", "glpi_db"),
        user=_require(db_raw, "user", "glpi_db"),
        password=_require(db_raw, "password", "glpi_db"),
        watched_itemtypes=list(db_raw.get("watched_itemtypes", ["Computer"])),
        excluded_itemtype_links=list(db_raw.get("excluded_itemtype_links", ["Item_Process"])),
        exclude_timestamp_only_changes=bool(db_raw.get("exclude_timestamp_only_changes", True)),
        excluded_id_search_options=list(db_raw.get("excluded_id_search_options", [])),
    )

    digest_raw = raw.get("digest", {})
    digest = DigestConfig(interval_hours=float(digest_raw.get("interval_hours", 24)))

    recipients_raw = _require(raw, "recipients", "")
    recipients = RecipientsConfig(
        default=list(_require(recipients_raw, "default", "recipients")),
        by_source_type=dict(recipients_raw.get("by_source_type", {})),
        by_severity=dict(recipients_raw.get("by_severity", {})),
    )

    smtp_raw = _require(raw, "smtp", "")
    smtp = SmtpConfig(
        host=_require(smtp_raw, "host", "smtp"),
        port=int(smtp_raw.get("port", 587)),
        use_tls=bool(smtp_raw.get("use_tls", True)),
        username=smtp_raw.get("username"),
        password=smtp_raw.get("password"),
        from_address=_require(smtp_raw, "from_address", "smtp"),
        subject_prefix=smtp_raw.get("subject_prefix", "[alert-hub]"),
    )

    adapters_raw = raw.get("adapters", {})
    adapters: dict[str, AdapterConfig] = {}
    for name, cfg in adapters_raw.items():
        cfg = dict(cfg or {})
        enabled = bool(cfg.pop("enabled", False))
        adapters[name] = AdapterConfig(enabled=enabled, extra=cfg)

    state_db_path = raw.get("state_db_path", "./alert_hub.sqlite3")

    return AlertHubConfig(
        glpi_db=glpi_db,
        state_db_path=state_db_path,
        digest=digest,
        recipients=recipients,
        smtp=smtp,
        adapters=adapters,
    )
