from io import BytesIO

from openpyxl import load_workbook


MAX_EXCEL_ROWS = 400


# Every sheet as text, one line per row.
def read_excel(data: bytes) -> str:
    workbook = load_workbook(BytesIO(data), read_only=True, data_only=True)
    parts = []
    for sheet in workbook.worksheets:
        rows = []
        for row in sheet.iter_rows(max_row=MAX_EXCEL_ROWS, values_only=True):
            values = [str(value) for value in row if value is not None and str(value).strip()]
            if values:
                rows.append(" | ".join(values))
        if rows:
            parts.append(f"[{sheet.title}]\n" + "\n".join(rows))
    workbook.close()
    return "\n\n".join(parts).strip()
