from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

# Palette (improves on the VBA's plain gray while keeping the same structure).
HEADER_FILL = PatternFill(start_color="305496", end_color="305496", fill_type="solid")
HEADER_FONT = Font(color="FFFFFF", bold=True)
TITLE_FILL = PatternFill(start_color="1F3864", end_color="1F3864", fill_type="solid")
TITLE_FONT = Font(color="FFFFFF", bold=True, size=12)
TOTAL_FILL = PatternFill(start_color="FFE699", end_color="FFE699", fill_type="solid")
TOTAL_FONT = Font(bold=True)

_thin = Side(style="thin", color="000000")
BORDER = Border(left=_thin, right=_thin, top=_thin, bottom=_thin)
CENTER = Alignment(horizontal="center", vertical="center", wrap_text=False)


def autofit(ws, max_width=60, min_width=8):
    for idx in range(1, ws.max_column + 1):
        letter = get_column_letter(idx)
        length = 0
        for row in range(1, ws.max_row + 1):
            cell = ws.cell(row=row, column=idx)
            # Skip merged cells (they report no independent value/width).
            if cell.__class__.__name__ == "MergedCell":
                continue
            if cell.value is not None:
                length = max(length, len(str(cell.value)))
        ws.column_dimensions[letter].width = max(min_width, min(max_width, length + 2))


def style_table(ws, n_rows, n_cols, header=True, borders=True, freeze=True):
    """Applies the standard look to a rectangular table occupying rows
    1..n_rows and cols 1..n_cols (row 1 = header)."""
    if n_rows == 0:
        n_rows = 1
    if header:
        for c in range(1, n_cols + 1):
            cell = ws.cell(row=1, column=c)
            cell.fill = HEADER_FILL
            cell.font = HEADER_FONT
            cell.alignment = CENTER
    if borders:
        for r in range(1, n_rows + 1):
            for c in range(1, n_cols + 1):
                ws.cell(row=r, column=c).border = BORDER
    if freeze:
        ws.freeze_panes = "A2"
    autofit(ws)


DATE_NUMBER_FORMAT = "DD-MM-YYYY"

# Serial-date columns: stored as Excel serial integers (from the scraper's
# kendo transform), so a date number format renders them as real dates.
_SERIAL_DATE_COLS = {"Approved Date", "Required Date"}


def format_date_columns(ws, df, data_start_row=2, serial_cols=_SERIAL_DATE_COLS):
    """Applies a DD-MM-YYYY display format to every date column so nothing
    renders with a time component or as a raw serial number.

    A column counts as a date if its pandas dtype is datetime, or its name
    is a known serial-date column. Text columns are left alone (a number
    format never changes text)."""
    import pandas as pd

    n_rows = len(df)
    for idx, col in enumerate(df.columns, start=1):
        is_datetime = pd.api.types.is_datetime64_any_dtype(df[col])
        if not (is_datetime or col in serial_cols):
            continue
        for r in range(data_start_row, data_start_row + n_rows):
            ws.cell(row=r, column=idx).number_format = DATE_NUMBER_FORMAT


def merge_title(ws, first_col, last_col, row, text):
    ws.merge_cells(
        start_row=row, start_column=first_col, end_row=row, end_column=last_col
    )
    cell = ws.cell(row=row, column=first_col, value=text)
    cell.fill = TITLE_FILL
    cell.font = TITLE_FONT
    cell.alignment = CENTER


def style_column_letters(ws, columns, width):
    for col in columns:
        ws.column_dimensions[col].width = width
