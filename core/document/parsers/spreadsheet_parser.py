"""
NEXUS Document Intelligence Pipeline: Table-Aware Spreadsheet Parser
====================================================================
Parses CSV, TSV, XLS (via xlrd), and XLSX (via openpyxl).
Maintains structured sheet representations:
  {sheet: 'Revenue', headers: [...], rows: [...], range: 'A1:G120', formulas: {...}}
Preserves cell coordinates (e.g. Revenue!B14), raw values, displayed values, and formulas.
Does NOT convert spreadsheets into unstructured raw prose.
"""

import io
import csv
from typing import Dict, Any, List, Optional, Tuple

try:
    import openpyxl
    OPENPYXL_AVAILABLE = True
except ImportError:
    OPENPYXL_AVAILABLE = False

try:
    import xlrd
    XLRD_AVAILABLE = True
except ImportError:
    XLRD_AVAILABLE = False

from core.document.types import (
    ParsedDocument,
    DocumentChunk,
    TableData,
    MAX_SPREADSHEET_ROWS_PER_SHEET
)


def _col_idx_to_letter(col_idx: int) -> str:
    """Converts 0-based column index to spreadsheet letter (0 -> A, 27 -> AB)."""
    result = ""
    col_idx += 1
    while col_idx > 0:
        col_idx, remainder = divmod(col_idx - 1, 26)
        result = chr(65 + remainder) + result
    return result


def parse_csv(
    file_bytes: bytes,
    filename: str,
    file_id: str,
    source_id: str = "F1"
) -> ParsedDocument:
    """
    Parses CSV/TSV into structured TableData.
    """
    text_content = ""
    for enc in ["utf-8", "utf-8-sig", "latin-1", "cp1252"]:
        try:
            text_content = file_bytes.decode(enc)
            break
        except UnicodeDecodeError:
            continue

    if not text_content:
        text_content = file_bytes.decode("utf-8", errors="replace")

    # Delimiter detection
    delimiter = ","
    if filename.lower().endswith((".tsv", ".tab")):
        delimiter = "\t"
    else:
        sample = text_content[:4096]
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",\t|;")
            delimiter = dialect.delimiter
        except Exception:
            # Fallback heuristic
            first_line = text_content.splitlines()[0] if text_content.splitlines() else ""
            if "\t" in first_line:
                delimiter = "\t"
            elif ";" in first_line and first_line.count(";") > first_line.count(","):
                delimiter = ";"
            elif "|" in first_line and first_line.count("|") > first_line.count(","):
                delimiter = "|"

    reader = csv.reader(io.StringIO(text_content), delimiter=delimiter)
    all_rows: List[List[Any]] = []
    cell_values: Dict[str, Any] = {}

    for row_idx, raw_row in enumerate(reader):
        if row_idx >= MAX_SPREADSHEET_ROWS_PER_SHEET:
            break
        cleaned_row = []
        for col_idx, cell in enumerate(raw_row):
            val_str = cell.strip()
            # Numeric conversion if possible
            val: Any = val_str
            if val_str:
                try:
                    if "." in val_str:
                        val = float(val_str)
                    else:
                        val = int(val_str)
                except ValueError:
                    val = val_str
            cleaned_row.append(val)
            coord = f"{_col_idx_to_letter(col_idx)}{row_idx + 1}"
            cell_values[coord] = val

        if any(str(c).strip() for c in cleaned_row):
            all_rows.append(cleaned_row)

    headers: List[str] = []
    data_rows: List[List[Any]] = []
    sheet_name = filename.rsplit(".", 1)[0] if "." in filename else "Sheet1"

    if all_rows:
        headers = [str(c) for c in all_rows[0]]
        data_rows = all_rows[1:]
    else:
        headers = ["Column 1"]
        data_rows = []

    max_cols = max(len(headers), max((len(r) for r in data_rows), default=0))
    range_str = f"A1:{_col_idx_to_letter(max_cols - 1)}{len(all_rows)}"

    table = TableData(
        sheet_name=sheet_name,
        headers=headers,
        rows=data_rows,
        range_str=range_str,
        formulas={},
        cell_values=cell_values,
        page=1,
        source_id=source_id
    )

    return ParsedDocument(
        file_id=file_id,
        source_id=source_id,
        filename=filename,
        file_type="csv",
        mime_type="text/csv",
        file_size_bytes=len(file_bytes),
        fingerprint="",
        total_pages=1,
        sections=[sheet_name],
        chunks=[],
        tables=[table],
        is_scanned=False,
        has_ocr_applied=False,
        page_texts={1: f"CSV Sheet: {sheet_name} ({len(data_rows)} rows, {len(headers)} columns)"},
        metadata={"delimiter": delimiter, "rows": len(data_rows), "columns": len(headers)}
    )


def parse_xlsx(
    file_bytes: bytes,
    filename: str,
    file_id: str,
    source_id: str = "F1"
) -> ParsedDocument:
    """
    Parses OpenXML Excel (.xlsx) using openpyxl.
    Extracts sheets, cell values, and preserves formulas without fabrication.
    """
    if not OPENPYXL_AVAILABLE:
        raise RuntimeError("openpyxl library is required for XLSX parsing.")

    # Load with data_only=True (calculated values)
    wb_val = openpyxl.load_workbook(io.BytesIO(file_bytes), data_only=True)
    # Load with data_only=False (formulas)
    wb_form = openpyxl.load_workbook(io.BytesIO(file_bytes), data_only=False)

    tables: List[TableData] = []
    sections: List[str] = []
    page_texts: Dict[int, str] = {}

    for s_idx, sheet_name in enumerate(wb_val.sheetnames):
        ws_val = wb_val[sheet_name]
        ws_form = wb_form[sheet_name]
        sections.append(sheet_name)

        headers: List[str] = []
        rows: List[List[Any]] = []
        cell_values: Dict[str, Any] = {}
        formulas: Dict[str, str] = {}

        max_row = min(ws_val.max_row or 0, MAX_SPREADSHEET_ROWS_PER_SHEET)
        max_col = ws_val.max_column or 0

        for r in range(1, max_row + 1):
            row_items = []
            for c in range(1, max_col + 1):
                col_letter = _col_idx_to_letter(c - 1)
                coord = f"{col_letter}{r}"
                val_cell = ws_val.cell(row=r, column=c)
                form_cell = ws_form.cell(row=r, column=c)

                val = val_cell.value
                cell_values[coord] = val

                form_val = form_cell.value
                if isinstance(form_val, str) and form_val.startswith("="):
                    formulas[coord] = form_val

                row_items.append(val if val is not None else "")

            if r == 1:
                headers = [str(item) if item != "" else f"Col_{idx+1}" for idx, item in enumerate(row_items)]
            else:
                if any(item != "" for item in row_items):
                    rows.append(row_items)

        range_str = f"A1:{_col_idx_to_letter(max_col - 1)}{max_row}" if max_col > 0 and max_row > 0 else "A1:A1"
        tbl = TableData(
            sheet_name=sheet_name,
            headers=headers if headers else ["Data"],
            rows=rows,
            range_str=range_str,
            formulas=formulas,
            cell_values=cell_values,
            page=s_idx + 1,
            source_id=source_id
        )
        tables.append(tbl)
        page_texts[s_idx + 1] = f"Sheet: {sheet_name} ({len(rows)} rows, {len(headers)} columns)"

    wb_val.close()
    wb_form.close()

    return ParsedDocument(
        file_id=file_id,
        source_id=source_id,
        filename=filename,
        file_type="xlsx",
        mime_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        file_size_bytes=len(file_bytes),
        fingerprint="",
        total_pages=max(1, len(tables)),
        sections=sections,
        chunks=[],
        tables=tables,
        is_scanned=False,
        has_ocr_applied=False,
        page_texts=page_texts,
        metadata={"sheet_count": len(tables)}
    )


def parse_xls(
    file_bytes: bytes,
    filename: str,
    file_id: str,
    source_id: str = "F1"
) -> ParsedDocument:
    """
    Parses legacy Excel 97-2003 (.xls) using xlrd.
    """
    if not XLRD_AVAILABLE:
        raise RuntimeError("xlrd library is required for legacy XLS parsing.")

    wb = xlrd.open_workbook(file_contents=file_bytes)
    tables: List[TableData] = []
    sections: List[str] = []
    page_texts: Dict[int, str] = {}

    for s_idx, sheet_name in enumerate(wb.sheet_names()):
        ws = wb.sheet_by_name(sheet_name)
        sections.append(sheet_name)

        headers: List[str] = []
        rows: List[List[Any]] = []
        cell_values: Dict[str, Any] = {}

        max_row = min(ws.nrows, MAX_SPREADSHEET_ROWS_PER_SHEET)
        max_col = ws.ncols

        for r in range(max_row):
            row_items = []
            for c in range(max_col):
                col_letter = _col_idx_to_letter(c)
                coord = f"{col_letter}{r + 1}"
                val = ws.cell_value(r, c)
                cell_values[coord] = val
                row_items.append(val if val is not None else "")

            if r == 0:
                headers = [str(item) if item != "" else f"Col_{idx+1}" for idx, item in enumerate(row_items)]
            else:
                if any(item != "" for item in row_items):
                    rows.append(row_items)

        range_str = f"A1:{_col_idx_to_letter(max_col - 1)}{max_row}" if max_col > 0 and max_row > 0 else "A1:A1"
        tbl = TableData(
            sheet_name=sheet_name,
            headers=headers if headers else ["Data"],
            rows=rows,
            range_str=range_str,
            formulas={},  # xlrd doesn't extract formula expressions
            cell_values=cell_values,
            page=s_idx + 1,
            source_id=source_id
        )
        tables.append(tbl)
        page_texts[s_idx + 1] = f"Sheet: {sheet_name} ({len(rows)} rows, {len(headers)} columns)"

    return ParsedDocument(
        file_id=file_id,
        source_id=source_id,
        filename=filename,
        file_type="xls",
        mime_type="application/vnd.ms-excel",
        file_size_bytes=len(file_bytes),
        fingerprint="",
        total_pages=max(1, len(tables)),
        sections=sections,
        chunks=[],
        tables=tables,
        is_scanned=False,
        has_ocr_applied=False,
        page_texts=page_texts,
        metadata={"sheet_count": len(tables)}
    )
