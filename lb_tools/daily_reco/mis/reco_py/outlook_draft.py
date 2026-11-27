import time

import pywintypes
import win32com.client as win32

# RPC_E_CALL_REJECTED / RPC_E_SERVERCALL_RETRYLATER -- Outlook's COM server
# rejects a call while it's busy (e.g. still starting up, mid Send/Receive,
# or showing its own modal -- most commonly the "A program is trying to
# send an email on your behalf" security prompt). These are transient, not
# a real failure, so retry with backoff instead of giving up on the first hit.
_TRANSIENT_HRESULTS = {-2147418111, -2147417846}
_MAX_ATTEMPTS = 4
_RETRY_DELAY_SECS = 3


def _with_retry(fn):
    last_exc = None
    for attempt in range(1, _MAX_ATTEMPTS + 1):
        try:
            return fn()
        except pywintypes.com_error as e:
            last_exc = e
            hresult = e.args[0] if e.args else None
            if hresult not in _TRANSIENT_HRESULTS or attempt == _MAX_ATTEMPTS:
                raise
            time.sleep(_RETRY_DELAY_SECS)
    raise last_exc


def create_draft(to, cc, subject, html_body, attachment_path=None, display=True):
    """Creates an Outlook mail item as a draft -- opens the window (matching
    the VBA's .Display), or silently saved to the Drafts folder if
    display=False. Never sent: the automated --send path in
    run_reco_python.py sends over SMTP instead (see reco_py/smtp_send.py),
    not through Outlook -- mail.Send() needs Outlook running with the right
    profile/integrity and trips its programmatic-access security prompt,
    which blocks forever until a human clicks Allow. This function stays for
    the manual "review the drafts before sending" workflow only.

    Transient COM rejections (Outlook busy/starting up) are retried a few
    times before giving up -- see _with_retry.
    """
    def _do():
        outlook = win32.Dispatch("Outlook.Application")
        mail = outlook.CreateItem(0)
        mail.To = to
        if cc:
            mail.CC = cc
        mail.Subject = subject
        mail.HTMLBody = html_body
        if attachment_path:
            mail.Attachments.Add(attachment_path)
        if display:
            mail.Display()
        else:
            mail.Save()
        return mail

    return _with_retry(_do)
