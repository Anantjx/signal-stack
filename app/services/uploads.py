"""Extract bounded, company-local text from internal documents."""

from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
from pathlib import PurePosixPath
import re
from zipfile import ZipFile

import pandas as pd
from pypdf import PdfReader
from sqlalchemy import update
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session

from app.models.discovery import Document, Source, utc_now
from app.services.sources import SourceDraft, save_source

MAX_UPLOAD_BYTES = 5 * 1024 * 1024
MAX_TEXT = 1_000_000
MAX_ROWS = 10_000
MAX_CELLS = 100_000
SUPPORTED = {".csv", ".xlsx", ".xls", ".pdf", ".txt"}


class UploadError(ValueError):
    pass


@dataclass(frozen=True)
class Extracted:
    filename: str
    text: str
    content_hash: str


def _excel_text(data: bytes, kind: str) -> str:
    if kind == ".xlsx":
        with ZipFile(BytesIO(data)) as archive:
            if sum(item.file_size for item in archive.infolist()) > 20 * 1024 * 1024:
                raise UploadError("The expanded workbook is too large.")
    engine = "openpyxl" if kind == ".xlsx" else "xlrd"
    options = {"keep_links": False, "data_only": True, "read_only": True} if kind == ".xlsx" else {}
    sheets = []
    cell_count = 0
    with pd.ExcelFile(BytesIO(data), engine=engine, engine_kwargs=options) as workbook:
        if len(workbook.sheet_names) > 20:
            raise UploadError("Upload workbooks with at most 20 sheets.")
        for name in workbook.sheet_names:
            frame = workbook.parse(name, header=None, dtype=str, keep_default_na=False, nrows=MAX_ROWS + 1)
            cell_count += frame.size
            if len(frame) > MAX_ROWS or cell_count > MAX_CELLS:
                raise UploadError("The workbook exceeds the row or cell limit.")
            if not frame.empty:
                sheets.append(f"Sheet: {name}\n{frame.to_csv(index=False, header=False, lineterminator=chr(10))}")
    return "\n".join(sheets)


def _pdf_text(data: bytes) -> str:
    pdf = PdfReader(BytesIO(data))
    if pdf.is_encrypted:
        raise UploadError("Encrypted PDFs are not supported; upload a readable copy.")
    if len(pdf.pages) > 100:
        raise UploadError("Upload PDFs with at most 100 pages.")
    pages = []
    total = 0
    for number, page in enumerate(pdf.pages, 1):
        text = page.extract_text().strip()
        if text:
            total += len(text)
            if total > MAX_TEXT:
                raise UploadError("The extracted PDF text is too large.")
            pages.append(f"Page {number}\n{text}")
    return "\n\n".join(pages)


def extract_upload(filename: str, data: bytes) -> Extracted:
    """Parse a supported upload without OCR, formula execution or network calls."""
    name = PurePosixPath(filename.replace("\\", "/")).name
    name = re.sub(r"[\x00-\x1f\x7f]", "", name)
    kind = PurePosixPath(name).suffix.lower()
    if kind not in SUPPORTED or len(name) > 250:
        raise UploadError("Use a CSV, XLSX, XLS, PDF or TXT file with a filename up to 250 characters.")
    if not data or len(data) > MAX_UPLOAD_BYTES:
        raise UploadError("Choose a nonempty file up to 5 MB.")
    try:
        if kind == ".txt":
            encoding = "utf-16" if data.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
            text = data.decode(encoding)
        elif kind == ".csv":
            table = pd.read_csv(BytesIO(data), header=None, dtype=str, keep_default_na=False,
                                encoding="utf-8-sig", nrows=MAX_ROWS + 1)
            if len(table) > MAX_ROWS or table.size > MAX_CELLS:
                raise UploadError("The CSV exceeds the row or cell limit.")
            text = table.to_csv(index=False, header=False, lineterminator="\n")
        elif kind == ".pdf":
            text = _pdf_text(data)
        else:
            text = _excel_text(data, kind)
    except UploadError:
        raise
    except Exception as error:
        raise UploadError(f"The {kind[1:].upper()} file could not be read. Check its format and encoding.") from error
    text = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text or "\x00" in text:
        raise UploadError("No readable text was found. Scanned PDFs need a text layer.")
    if len(text) > MAX_TEXT:
        raise UploadError("The extracted text exceeds 1 million characters.")
    return Extracted(name, text, sha256(text.encode("utf-8")).hexdigest())


def save_upload(session: Session, company_id: int, upload: Extracted, reason: str) -> Source:
    """Register extracted content atomically; duplicates preserve approval and history."""
    url = f"upload://{upload.content_hash}"
    purpose = f"User-supplied purpose: {reason}." if reason else "Uploaded for internal review; no specific purpose supplied."
    source = save_source(session, company_id, SourceDraft(
        category="Internal", url=url, title=upload.filename, origin="Internal upload",
        reason=f"{purpose} Publish date unknown. User-provided content; claims are unverified.",
        specific_score=3 if reason else 1, credible_score=2, health="parsed",
        evidence_snippet=" ".join(upload.text.split())[:480],
    ))
    statement = insert(Document).values(
        company_id=company_id, source_id=source.id, url=url, content_hash=upload.content_hash, text=upload.text,
        title=upload.filename, evidence_snippet=source.evidence_snippet or "",
    )
    session.execute(statement.on_conflict_do_nothing(index_elements=(Document.company_id, Document.content_hash)))
    session.execute(update(Document).where(Document.source_id == source.id).values(last_seen=utc_now()))
    return source
