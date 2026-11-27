"""Email delivery for app-level alerts -- only active when SMTP_HOST is configured.

Only send_plain_email is carried over from LedgerBrain's app/services/mailer.py
(send_review_report belongs to the GL review and stays there)."""
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

from lb_tools.config import SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASS, SMTP_FROM, SMTP_ENABLED


def send_plain_email(to: str, subject: str, body: str) -> None:
    """Send a plain-text email. Raises on SMTP failure. No-op if SMTP isn't
    configured (SMTP_ENABLED). Used for alerts that must not depend on the
    Outlook COM automation the Daily Reco pipeline itself uses -- if Outlook
    is what's broken (e.g. Session-0 isolation on a service account), an
    alert routed through it would be unreliable exactly when it's needed."""
    if not SMTP_ENABLED:
        return

    msg = MIMEMultipart()
    msg["From"] = SMTP_FROM
    msg["To"] = to
    msg["Subject"] = subject
    msg.attach(MIMEText(body, "plain"))

    with smtplib.SMTP(SMTP_HOST, SMTP_PORT) as s:
        s.starttls()
        if SMTP_USER:
            s.login(SMTP_USER, SMTP_PASS)
        s.sendmail(SMTP_FROM, [to], msg.as_string())
