import pandas as pd

# Styling mirrors the workbook palette: dark-blue header, thin borders,
# zebra striping. Inline styles only, so it renders in Outlook.
_HEADER_BG = "#305496"
_STRIPE_BG = "#EEF2F9"
_BORDER = "#B4C6E7"

_TABLE_STYLE = (
    "border-collapse:collapse;font-family:Calibri,Arial,sans-serif;"
    "font-size:11pt;border:1px solid " + _BORDER + ";"
)
_TH_STYLE = (
    f"background:{_HEADER_BG};color:#ffffff;font-weight:bold;text-align:center;"
    f"padding:6px 10px;border:1px solid {_BORDER};"
)
_TD_STYLE = f"text-align:center;padding:5px 10px;border:1px solid {_BORDER};"


def _fmt(v):
    if pd.isna(v):
        return ""
    if isinstance(v, (pd.Timestamp,)) or hasattr(v, "strftime"):
        return v.strftime("%d-%m-%Y")
    return v


def html_table(df, include_header=True):
    """Renders a DataFrame as a styled HTML table for the reconciliation
    emails (replaces the VBA HTMLTable()). Dates render as DD-MM-YYYY."""
    parts = [f"<table style='{_TABLE_STYLE}'>"]

    if include_header:
        cells = "".join(f"<th style='{_TH_STYLE}'>{c}</th>" for c in df.columns)
        parts.append(f"<tr>{cells}</tr>")

    for i, (_, row) in enumerate(df.iterrows()):
        stripe = f"background:{_STRIPE_BG};" if i % 2 else ""
        cells = "".join(
            f"<td style='{_TD_STYLE}{stripe}'>{_fmt(v)}</td>" for v in row.tolist()
        )
        parts.append(f"<tr>{cells}</tr>")

    parts.append("</table>")
    return "".join(parts)


# Sender signature, mirroring the "Main" Outlook signature. Inlined rather
# than read from %APPDATA%\Microsoft\Signatures because the --send path goes
# over SMTP on the prod host, where Outlook's signature files don't exist.
# The logo is the hosted CDN copy so no inline (CID) attachment is needed.
_SIG_FONT = "font-family:Aptos,Calibri,Arial,sans-serif;"
_SIGNATURE_HTML = (
    f"<table cellspacing='0' cellpadding='0' style='border-collapse:collapse;{_SIG_FONT}'>"
    f"<tr><td style='padding:0;font-size:11pt;color:black;'>"
    f"<b>Shoeb Rafi</b><span style='font-size:10pt;color:#A2A2A2;'> (He/Him)</span></td></tr>"
    f"<tr><td style='padding:0;font-size:11pt;color:black;'>Automation Architect</td></tr>"
    f"<tr><td style='padding:0;height:15pt;'>&nbsp;</td></tr>"
    f"<tr><td style='padding:0;font-size:11pt;'>"
    f"<a href='https://www.linkedin.com/in/shoeb-rafi-6524ba185/' target='_blank'>"
    f"Connect on LinkedIn</a></td></tr>"
    f"<tr><td style='padding:0;height:15pt;'>&nbsp;</td></tr>"
    f"<tr><td style='padding:0;'><a href='https://www.ascendum.com/' target='_blank'>"
    f"<img src='https://cdn.prod.website-files.com/64f5b900ec0b6c1443e3a3eb/"
    f"67ee8ae423adc6f0c493aecd_logo.png' width='140' height='21' alt='Ascendum Logo' "
    f"style='border:0;display:block;width:140px;'></a></td></tr>"
    f"</table>"
)


def email_body(greeting, paragraphs, tables=None, sign_off="Thanks & Regards,"):
    """Assembles a consistent, styled HTML email body: greeting, one or more
    paragraphs, optional tables interleaved after matching paragraphs, and a
    sign-off followed by the sender signature. `paragraphs` and `tables` are
    joined in order - pass table HTML (from html_table) directly inside
    `paragraphs` for fine control, or use `tables` to append them after the
    text."""
    wrap_open = (
        "<div style='font-family:Calibri,Arial,sans-serif;font-size:11pt;"
        "color:#1f1f1f;'>"
    )
    body = [wrap_open, f"<p>{greeting}</p>"]
    for p in paragraphs:
        body.append(f"<p>{p}</p>")
    for t in tables or []:
        body.append(t)
        body.append("<br>")
    body.append(f"<p style='margin-bottom:0;'>{sign_off}</p>")
    body.append(_SIGNATURE_HTML)
    body.append("</div>")
    return "".join(body)
