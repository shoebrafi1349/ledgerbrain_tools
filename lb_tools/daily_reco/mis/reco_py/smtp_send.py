"""Direct SMTP sender -- the reliable replacement for Outlook COM on the
automated --send path.

Outlook COM (win32com) proved fragile in production: it needs Outlook running
with the right profile/integrity, and mail.Send() trips Outlook's
programmatic-access security prompt, which blocks forever until a human clicks
Allow. Sending straight over SMTP removes every one of those failure modes --
outlook_draft.py stays in place for the manual "review the drafts" workflow,
but nothing on the automated --send path touches Outlook anymore.

Config is env-only (same rule as the portal logins / MIS_RECIPIENTS_JSON):
    MIS_SMTP_HOST      e.g. 172.16.9.12
    MIS_SMTP_PORT      25 (verified working -- see note below)
    MIS_SMTP_USER      login user -- the BARE username (e.g. "shoeb.rafi"), not the full
                       email address; matches this mail server's IMAP/SMTP account, whose
                       Outgoing config uses "same settings as incoming" (an IMAP login)
    MIS_SMTP_PASSWORD  login password
    MIS_SMTP_FROM      From address, e.g. shoeb.rafi@ascendumkps.net
    MIS_SMTP_STARTTLS  "1" to STARTTLS, "0" for plain

Verified against the live server (172.16.9.12) on 2026-08-04: port 587 completes EHLO/
STARTTLS/AUTH/MAIL FROM cleanly but then hangs indefinitely on RCPT TO (at least for a
self-send, sender == recipient) -- a server-side quirk, not a client bug. Port 25 with
STARTTLS (auto-negotiated, same as Outlook's own "Encryption: Auto") completes the full
transaction in ~6 seconds. Use 25, not 587, on this server.
"""
import os
import smtplib
from email.message import EmailMessage

_XLSX = "vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _addrs(s):
    if not s:
        return []
    return [a.strip() for a in s.replace(",", ";").split(";") if a.strip()]


def send_email(to, cc, subject, html_body, attachment_path=None):
    host = os.environ.get("MIS_SMTP_HOST")
    if not host:
        raise RuntimeError("MIS_SMTP_HOST is not set -- cannot send email.")
    port = int(os.environ.get("MIS_SMTP_PORT", "25"))
    user = os.environ.get("MIS_SMTP_USER", "")
    password = os.environ.get("MIS_SMTP_PASSWORD", "")
    sender = os.environ.get("MIS_SMTP_FROM", user)
    use_tls = os.environ.get("MIS_SMTP_STARTTLS", "1") == "1"

    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = ", ".join(_addrs(to))
    if cc:
        msg["Cc"] = ", ".join(_addrs(cc))
    msg["Subject"] = subject
    msg.set_content("This message requires an HTML-capable email client.")
    msg.add_alternative(html_body, subtype="html")

    if attachment_path:
        with open(attachment_path, "rb") as f:
            data = f.read()
        msg.add_attachment(data, maintype="application", subtype=_XLSX,
                           filename=os.path.basename(attachment_path))

    recipients = _addrs(to) + _addrs(cc)
    # timeout=30 is deliberate: a bad/blocked SMTP config must fail fast, not
    # hang -- the same failure mode (an indefinite block waiting on something
    # that will never respond) that made Outlook's security prompt so painful.
    with smtplib.SMTP(host, port, timeout=30) as smtp:
        if use_tls:
            smtp.starttls()
        if user:
            smtp.login(user, password)
        smtp.send_message(msg, from_addr=sender, to_addrs=recipients)
