"""
Stage 1a — Ingestion: pull genuine selectable text out of an uploaded contract.

Strict extraction without raw-byte decoding fallbacks for binary formats (PDF/DOCX),
paired with extraction quality validation prior to segmentation.
"""
import io
import re
from dataclasses import dataclass

try:
    import docx  # type: ignore
except Exception:  # pragma: no cover
    docx = None


class DocumentExtractionError(ValueError):
    """Structured document extraction or quality validation failure."""

    def __init__(self, code: str, message: str):
        self.code = code
        super().__init__(message)


@dataclass
class ParsedDocument:
    raw_text: str
    page_count: int
    was_scanned: bool  # True if OCR fallback was used (always False without OCR)
    parser_used: str = "plaintext"


_PDF_BINARY_MARKERS = (
    "endobj",
    "/FlateDecode",
    "/ASCII85Decode",
    "startxref",
    "/C2PA_Manifest",
    "%%EOF",
    "/BaseFont",
    "/WinAnsiEncoding",
)


def validate_extracted_text(raw_text: str, source_kind: str = "document") -> str:
    """Reject empty, binary, PDF-internal, or unreadable extracted text."""
    text = (raw_text or "").strip()
    if not text:
        raise DocumentExtractionError(
            "EMPTY_DOCUMENT",
            "No text content was extracted from the uploaded file.",
        )

    if text.startswith("%PDF-") or "%PDF-1." in text[:64]:
        raise DocumentExtractionError(
            "INVALID_EXTRACTED_TEXT",
            "PDF binary structure leaked into extracted text instead of decoded page prose.",
        )

    marker_hits = sum(1 for marker in _PDF_BINARY_MARKERS if marker in text)
    if marker_hits >= 2:
        raise DocumentExtractionError(
            "INVALID_EXTRACTED_TEXT",
            "Extracted content contains PDF internal object/stream markers rather than readable contract prose.",
        )

    non_ws = [ch for ch in text if not ch.isspace()]
    if not non_ws:
        raise DocumentExtractionError(
            "EMPTY_DOCUMENT",
            "The uploaded document contains only whitespace.",
        )

    control_count = sum(1 for ch in text if ord(ch) < 32 and ch not in "\n\r\t")
    replacement_count = text.count("\ufffd")
    if (control_count + replacement_count) / max(len(text), 1) > 0.05:
        raise DocumentExtractionError(
            "INVALID_EXTRACTED_TEXT",
            f"Extracted {source_kind} content contains excessive binary or control characters and could not be read reliably.",
        )

    if len(non_ws) >= 25:
        alpha_count = sum(1 for ch in non_ws if ch.isalpha())
        word_tokens = re.findall(r"[A-Za-z\u00C0-\u024F]{2,}", text)
        weird_symbols = sum(1 for ch in non_ws if ch in r"\{}|~^<>`$\\")
        raw_tokens = text.split()
        alpha_only_tokens = sum(
            1 for tok in raw_tokens if re.match(r"^[A-Za-z\u00C0-\u024F.,;:()'\-\"!?]{2,}$", tok)
        )
        if (
            (alpha_count / len(non_ws)) < 0.35
            or len(word_tokens) < 2
            or (weird_symbols / len(non_ws)) > 0.06
            or (len(raw_tokens) >= 8 and (alpha_only_tokens / len(raw_tokens)) < 0.40)
        ):
            raise DocumentExtractionError(
                "INVALID_EXTRACTED_TEXT",
                f"Extracted {source_kind} content does not resemble readable contractual language.",
            )

    return text


def _extract_pdf_page_text(page) -> str:
    """Extract rendered page blocks in reading order, preserving paragraph breaks."""
    blocks = page.get_text("blocks") or []
    text_blocks = [
        b for b in blocks if len(b) >= 7 and b[6] == 0 and str(b[4] or "").strip()
    ]
    if text_blocks:
        text_blocks.sort(key=lambda b: (round(float(b[1]), 1), round(float(b[0]), 1)))
        cleaned_blocks = []
        for block in text_blocks:
            lines = [line.rstrip() for line in str(block[4]).replace("\r\n", "\n").splitlines()]
            joined = "\n".join(line for line in lines if line.strip())
            if joined:
                cleaned_blocks.append(joined)
        if cleaned_blocks:
            return "\n\n".join(cleaned_blocks)

    fallback_page = page.get_text("text") or ""
    return fallback_page.replace("\r\n", "\n").strip()


def parse_pdf(file_bytes: bytes) -> ParsedDocument:
    """Extract selectable page text strictly via PyMuPDF without binary byte fallbacks."""
    if not file_bytes or not file_bytes.strip():
        raise DocumentExtractionError(
            "EMPTY_DOCUMENT",
            "The uploaded PDF file is empty.",
        )

    try:
        import fitz  # PyMuPDF
    except Exception as exc:
        raise DocumentExtractionError(
            "MISSING_PARSER_DEPENDENCY",
            "PDF extraction library (PyMuPDF / fitz) is not installed in the active backend Python environment.",
        ) from exc

    try:
        pdf = fitz.open(stream=file_bytes, filetype="pdf")
    except Exception as exc:
        raise DocumentExtractionError(
            "CORRUPTED_DOCUMENT",
            "Unable to open the uploaded PDF. The file appears corrupted or invalid.",
        ) from exc

    try:
        if getattr(pdf, "needs_pass", False):
            raise DocumentExtractionError(
                "ENCRYPTED_DOCUMENT",
                "This PDF is password-protected or encrypted. Remove encryption before uploading.",
            )

        page_count = len(pdf)
        if page_count == 0:
            raise DocumentExtractionError(
                "EMPTY_DOCUMENT",
                "The uploaded PDF contains zero pages.",
            )

        page_texts = [_extract_pdf_page_text(page) for page in pdf]
        raw = "\n\n".join(t for t in page_texts if t).strip()
        if not raw:
            raise DocumentExtractionError(
                "SCANNED_DOCUMENT",
                "No selectable text was found in this PDF. It appears to be a scanned or image-only PDF, and OCR is not enabled in this runtime. Upload a selectable-text PDF, DOCX, or TXT file.",
            )
    finally:
        pdf.close()

    validated = validate_extracted_text(raw, source_kind="PDF")
    return ParsedDocument(
        raw_text=validated,
        page_count=page_count,
        was_scanned=False,
        parser_used="pymupdf",
    )


def parse_docx(file_bytes: bytes) -> ParsedDocument:
    """Extract paragraph and table text strictly via python-docx without raw-byte fallbacks."""
    if not file_bytes or not file_bytes.strip():
        raise DocumentExtractionError(
            "EMPTY_DOCUMENT",
            "The uploaded DOCX file is empty.",
        )

    if docx is None:
        raise DocumentExtractionError(
            "MISSING_PARSER_DEPENDENCY",
            "DOCX extraction library (python-docx) is not installed in the active backend Python environment.",
        )

    try:
        document = docx.Document(io.BytesIO(file_bytes))
    except Exception as exc:
        msg = str(exc).lower()
        if "encrypt" in msg or "password" in msg:
            raise DocumentExtractionError(
                "ENCRYPTED_DOCUMENT",
                "This DOCX file appears password-protected or encrypted. Decrypt it before uploading.",
            ) from exc
        raise DocumentExtractionError(
            "CORRUPTED_DOCUMENT",
            "Unable to parse the uploaded DOCX archive. Verify it is a valid .docx document.",
        ) from exc

    parts: list[str] = []
    for paragraph in document.paragraphs:
        text = paragraph.text.strip()
        if text:
            parts.append(text)

    seen_cells: set = set()
    for table in document.tables:
        for row in table.rows:
            row_vals: list[str] = []
            for cell in row.cells:
                cell_id = cell._tc
                if cell_id in seen_cells:
                    continue
                seen_cells.add(cell_id)
                cell_text = " ".join(cell.text.split()).strip()
                if cell_text:
                    row_vals.append(cell_text)
            if row_vals:
                parts.append(" | ".join(row_vals))

    raw = "\n\n".join(parts).strip()
    if not raw:
        raise DocumentExtractionError(
            "EMPTY_DOCUMENT",
            "No readable text was found inside the uploaded DOCX document.",
        )

    validated = validate_extracted_text(raw, source_kind="DOCX")
    return ParsedDocument(
        raw_text=validated,
        page_count=1,
        was_scanned=False,
        parser_used="python-docx",
    )


def parse_document(filename: str, file_bytes: bytes) -> ParsedDocument:
    """Dispatch by extension and validate extracted prose quality."""
    if "." not in (filename or ""):
        raise DocumentExtractionError(
            "UNSUPPORTED_FILE_TYPE",
            "Uploaded filename lacks a supported extension (.pdf, .docx, .txt).",
        )
    ext = filename.lower().rsplit(".", 1)[-1]
    if ext in {"txt", "md", "rtf"}:
        if file_bytes.startswith(b"PK\x03\x04"):
            raise DocumentExtractionError("INVALID_EXTRACTED_TEXT", "A binary file cannot be uploaded as plain text.")
        encoding = "utf-16" if file_bytes.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
        text = file_bytes.decode(encoding, errors="replace").replace("\r\n", "\n").strip()
        validated = validate_extracted_text(text, source_kind="text")
        return ParsedDocument(
            raw_text=validated,
            page_count=1,
            was_scanned=False,
            parser_used="plaintext",
        )
    if ext == "pdf":
        return parse_pdf(file_bytes)
    if ext == "docx":
        return parse_docx(file_bytes)
    raise DocumentExtractionError(
        "UNSUPPORTED_FILE_TYPE",
        f"Unsupported file type: .{ext}",
    )
