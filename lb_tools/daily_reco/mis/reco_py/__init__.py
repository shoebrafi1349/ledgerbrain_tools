"""Pure-Python reconciliation pipeline.

Reproduces the output workbooks and Outlook emails of the four original
.xlsm macros (Delivered.xlsm, 4 Stats.xlsm, Due Date ReCo.xlsm,
Incoming.xlsm) using pandas/openpyxl instead of Excel VBA. The VBA/.xlsm
pipeline has since been fully retired (see docs/claude/REPORTS.md) -- this
package is the only reconciliation path now.

Emails default to Outlook drafts (matching the old VBA's use of .Display)
and are only actually sent with --send (see run_reco_python.py).
"""
