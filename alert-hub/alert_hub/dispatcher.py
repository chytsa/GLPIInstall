"""彙整/派送邏輯：digest 批次 與 urgent 即時寄送。

兩條路徑共用的概念：
  - 「待處理」= `store.get_pending_alerts(severity)`（`dispatched_at IS NULL`），
    不是用時間戳切，所以同一天內各台 agent 分散回報也不會漏掉或切錯批次。
  - 寄送後用 `store.mark_dispatched(ids, channel)` 標記，之後就不會再被
    撈到，天然避免重複寄送。

差異只在於「要不要等」：
  - urgent：每次執行都立刻處理所有待處理的 urgent 告警，不檢查任何間隔。
  - normal：依收件群組各自檢查「距離上次成功寄出 digest 是否已達
    `digest.interval_hours`」，到了才寄、沒到就留著等下一輪。
"""
from __future__ import annotations

import datetime

from .config import AlertHubConfig, RecipientsConfig
from .mailer import Mailer
from .models import CHANNEL_DIGEST, CHANNEL_IMMEDIATE, SEVERITY_NORMAL, SEVERITY_URGENT, Alert
from .store import AlertStore


def _recipient_group_key(recipients: list[str]) -> str:
    """把收件人清單正規化成穩定的字串 key，當作 digest_watermarks 的分組依據。"""
    return ",".join(sorted(set(recipients)))


def group_alerts_by_recipients(
    alerts: list[Alert], recipients_config: RecipientsConfig
) -> dict[str, tuple[list[str], list[Alert]]]:
    """依每筆告警解析出的收件人清單分組。回傳 {group_key: (recipients, alerts)}。"""
    groups: dict[str, tuple[list[str], list[Alert]]] = {}
    for alert in alerts:
        recipients = recipients_config.resolve(alert.severity, alert.source_type)
        key = _recipient_group_key(recipients)
        if key not in groups:
            groups[key] = (recipients, [])
        groups[key][1].append(alert)
    return groups


def dedupe_alerts_by_host_summary(alerts: list[Alert]) -> list[Alert]:
    """純函式：依 (host, summary) 去重，同一批待寄送清單裡保留第一筆。

    背景：同一次版本升級（例如瀏覽器/套件更新）有時會在不同次 `collect()`
    呼叫裡於 `glpi_logs` 產生 2~3 筆內容完全相同的紀錄，進而讓
    `alerts` 表累積出重複告警。這裡只影響信件內容與筆數顯示；被判定為
    重複、未出現在回傳結果中的告警仍會跟著同一批次一起標記為已寄送，
    避免下一輪又重新出現在信件裡。
    """
    seen: set[tuple[str, str]] = set()
    deduped: list[Alert] = []
    for alert in alerts:
        key = (alert.host, alert.summary)
        if key in seen:
            continue
        seen.add(key)
        deduped.append(alert)
    return deduped


def render_alert_lines(alerts: list[Alert]) -> str:
    lines = []
    for alert in sorted(alerts, key=lambda a: (a.host, a.created_at or "")):
        lines.append(f"- [{alert.source_type}] {alert.host}: {alert.summary} ({alert.created_at})")
    return "\n".join(lines)


def render_digest_body(alerts: list[Alert], interval_hours: float) -> str:
    header = f"過去 {interval_hours:g} 小時內累計 {len(alerts)} 筆一般告警：\n\n"
    return header + render_alert_lines(alerts)


def render_urgent_body(alerts: list[Alert]) -> str:
    header = f"偵測到 {len(alerts)} 筆緊急告警，請儘速確認：\n\n"
    return header + render_alert_lines(alerts)


def dispatch_urgent(store: AlertStore, config: AlertHubConfig, mailer: Mailer) -> int:
    """立即處理所有待處理的 urgent 告警，回傳實際寄出的告警筆數。"""
    pending = store.get_pending_alerts(SEVERITY_URGENT)
    if not pending:
        return 0

    sent_count = 0
    for _, (recipients, group_alerts) in group_alerts_by_recipients(pending, config.recipients).items():
        if not recipients:
            continue
        deduped_alerts = dedupe_alerts_by_host_summary(group_alerts)
        subject = f"緊急 urgent：{len(deduped_alerts)} 筆高風險告警"
        body = render_urgent_body(deduped_alerts)
        mailer.send(recipients, subject, body)
        store.mark_dispatched([a.id for a in group_alerts], CHANNEL_IMMEDIATE)
        sent_count += len(deduped_alerts)
    return sent_count


def dispatch_digest(
    store: AlertStore,
    config: AlertHubConfig,
    mailer: Mailer,
    now: datetime.datetime | None = None,
) -> int:
    """對每個收件群組檢查 digest 間隔是否已到，到了就寄出累積的 normal 告警。

    回傳實際寄出的告警筆數（未到間隔或沒有待處理告警的群組不計入）。
    """
    now = now or datetime.datetime.now(datetime.timezone.utc)
    pending = store.get_pending_alerts(SEVERITY_NORMAL)
    if not pending:
        return 0

    interval = datetime.timedelta(hours=config.digest.interval_hours)
    sent_count = 0
    for group_key, (recipients, group_alerts) in group_alerts_by_recipients(
        pending, config.recipients
    ).items():
        if not recipients:
            continue
        last_sent = store.get_digest_last_sent(group_key)
        if last_sent is not None and now - last_sent < interval:
            continue  # 距離上次寄出還沒到設定的間隔，留著下一輪再處理

        deduped_alerts = dedupe_alerts_by_host_summary(group_alerts)
        subject = f"組態異動彙整（{len(deduped_alerts)} 筆）"
        body = render_digest_body(deduped_alerts, config.digest.interval_hours)
        mailer.send(recipients, subject, body)
        store.mark_dispatched([a.id for a in group_alerts], CHANNEL_DIGEST)
        store.set_digest_last_sent(group_key, now)
        sent_count += len(deduped_alerts)
    return sent_count
