"""Extract text from an uploaded Office file (DOCX / XLSX).

Claude reads images (vision) and PDFs (document block) natively, but not the
binary Office formats. For .docx / .xlsx we pull the text/tables out here and
feed it to the analyst as a plain object description. Kept dependency-light:
python-docx for Word, openpyxl for Excel.
"""
import base64
import io

MAX_CHARS = 20000  # cap so a huge sheet can't blow the analyst's context


def _docx_text(raw: bytes) -> str:
    from docx import Document

    doc = Document(io.BytesIO(raw))
    parts = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
    for table in doc.tables:
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells]
            if any(cells):
                parts.append(" | ".join(cells))
    return "\n".join(parts)


def _xlsx_text(raw: bytes) -> str:
    from openpyxl import load_workbook

    wb = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
    out: list[str] = []
    for ws in wb.worksheets:
        out.append(f"# Sheet: {ws.title}")
        for row in ws.iter_rows(values_only=True):
            vals = [str(c) for c in row if c is not None]
            if vals:
                out.append(" | ".join(vals))
    wb.close()
    return "\n".join(out)


def extract_office(b64: str, kind: str) -> str:
    """Return the text of a base64-encoded .docx or .xlsx (empty on failure)."""
    raw = base64.standard_b64decode(b64)
    text = _docx_text(raw) if kind == "docx" else _xlsx_text(raw) if kind == "xlsx" else ""
    return text[:MAX_CHARS]
