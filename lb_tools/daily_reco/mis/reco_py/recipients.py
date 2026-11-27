"""Reads the admin-editable To/CC recipients passed down from the FastAPI
process via the MIS_RECIPIENTS_JSON env var (see lb_tools/daily_reco/queries.py::
recipient_strings_by_kind and lb_tools/daily_reco/runner.py). This subprocess has no
DB access of its own by design -- data is overlaid as env, same pattern as
MIS_JOB_EXCEPTIONS (see exceptions.py).
"""
import json
import os


def read_recipients(kind, default_to, default_cc):
    """Returns (to, cc) for the given report kind. Falls back to the
    hardcoded defaults (still the module-level TO/CC constants in each
    builder) if the env var is absent, unparseable, or has no entry for
    this kind."""
    raw = os.environ.get("MIS_RECIPIENTS_JSON")
    if not raw:
        return default_to, default_cc
    try:
        data = json.loads(raw)
    except ValueError:
        return default_to, default_cc
    entry = data.get(kind) or {}
    to = entry.get("to") or default_to
    cc = entry.get("cc") or default_cc
    return to, cc
