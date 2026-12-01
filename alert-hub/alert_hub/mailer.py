"""SMTP 寄信包裝。

把實際的 smtplib 呼叫包成一個可替換的小物件，測試時可以注入假的
sender（例如把信件內容存進 list 而不是真的連 SMTP），不需要真的連線。
"""
from __future__ import annotations

import dataclasses
import smtplib
from email.message import EmailMessage

from .config import SmtpConfig


@dataclasses.dataclass
class Mailer:
    smtp_config: SmtpConfig

    def send(self, to_addrs: list[str], subject: str, body: str) -> None:
        if not to_addrs:
            return
        msg = EmailMessage()
        msg["Subject"] = f"{self.smtp_config.subject_prefix} {subject}".strip()
        msg["From"] = self.smtp_config.from_address
        msg["To"] = ", ".join(to_addrs)
        msg.set_content(body)

        with smtplib.SMTP(self.smtp_config.host, self.smtp_config.port, timeout=30) as server:
            if self.smtp_config.use_tls:
                server.starttls()
            if self.smtp_config.username:
                server.login(self.smtp_config.username, self.smtp_config.password or "")
            server.send_message(msg)
