"""Correo de alertas por SMTP. Sin SMTP_HOST (o sin destinatarios) entra en dry-run: se registra, no se envía."""
from __future__ import annotations

import smtplib
import ssl
from datetime import datetime, timezone
from email.message import EmailMessage

from ..config import get_settings


def clean_header(value: str, limit: int = 200) -> str:
    """Una cabecera nunca puede contener saltos de línea (inyección de cabeceras)."""
    return " ".join(str(value).replace("\r", " ").replace("\n", " ").split())[:limit]


def smtp_configured() -> bool:
    s = get_settings()
    return bool(s.smtp_host and s.smtp_to and s.smtp_from)


def send_mail(conn, subject: str, body: str) -> str:
    """Envía (o simula) un correo y lo deja en mail_log. Devuelve 'sent' | 'dry-run' | 'error'. Nunca lanza."""
    s = get_settings()
    subject = clean_header(subject)
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    status, error = "dry-run", None
    if smtp_configured():
        msg = EmailMessage()
        msg["From"] = clean_header(s.smtp_from)
        msg["To"] = ", ".join(clean_header(a) for a in s.smtp_to)
        msg["Subject"] = subject
        msg.set_content(body)
        try:
            with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=15) as smtp:
                if s.smtp_starttls:
                    smtp.starttls(context=ssl.create_default_context())
                if s.smtp_user:
                    smtp.login(s.smtp_user, s.smtp_password)
                smtp.send_message(msg)
            status = "sent"
        except Exception as exc:
            status, error = "error", f"{type(exc).__name__}: {exc}"[:300]
    conn.execute("INSERT INTO mail_log(created_at, recipients, subject, body, status, error) VALUES (?,?,?,?,?,?)",
                 (now, ", ".join(s.smtp_to), subject, body, status, error))
    return status
