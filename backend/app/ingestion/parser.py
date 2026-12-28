"""
Stage 1a — Ingestion: pull genuine selectable text out of an uploaded contract.

Strict extraction without raw-byte decoding fallbacks for binary formats (PDF/DOCX),
paired with extraction quality validation prior to segmentation.
"""
import io
import zipfile
from app import limits
import re
from dataclasses import dataclass, field
from collections import Counter

from app.provider_policy import stage_timer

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
    page_count: int | None
    was_scanned: bool  # True if OCR fallback was used (always False without OCR)
    parser_used: str = "plaintext"
    page_ranges: list[dict] = field(default_factory=list)
    unreadable_pages: list[int] = field(default_factory=list)
    suspected_scan_pages: list[int] = field(default_factory=list)

    @property
    def quality(self):
        if self.unreadable_pages or self.suspected_scan_pages:
            return "partial"
        return "check encoding" if "\ufffd" in self.raw_text else "selectable text"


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


def validate_extracted_text(raw_text: str, source_kind: str = "document", *, max_chars: int | None = None) -> str:
    """Reject empty, binary, PDF-internal, or unreadable extracted text."""
    char_limit = max_chars if max_chars is not None else limits.CHARS
    if len(raw_text or "") > char_limit:
        raise DocumentExtractionError("DOCUMENT_LIMIT", "Extracted text exceeds the character limit.")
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
        # Read distinct columns vertically. Full-width titles and dividers
        # separate column groups. Keep simple and ambiguous layouts in y order.
        mid = page.rect.width / 2
        ordered, left, right = [], [], []
        for block in text_blocks + [None]:
            if block and block[2] < mid - 4:
                left.append(block)
            elif block and block[0] > mid + 4:
                right.append(block)
            else:
                if len(left) >= 2 and len(right) >= 2:
                    ordered.extend(left + right)
                else:
                    ordered.extend(sorted(left + right, key=lambda b: (b[1], b[0])))
                if block:
                    ordered.append(block)
                left, right = [], []
        cleaned_blocks = []
        for block in ordered:
            lines = [line.rstrip() for line in str(block[4]).replace("\r\n", "\n").splitlines()]
            joined = "\n".join(line for line in lines if line.strip())
            if joined:
                cleaned_blocks.append(joined)
        if cleaned_blocks:
            return "\n\n".join(cleaned_blocks)

    fallback_page = page.get_text("text") or ""
    return fallback_page.replace("\r\n", "\n").strip()


def _strip_running_margins(pages):
    """Remove short recurring margin labels, never repeated operative sentences."""
    lines = [text.strip().splitlines() for text in pages]
    for edge in (0, -1):
        counts = Counter(row[edge].strip() for row in lines if len(row) >= 2)
        for row in lines:
            if len(row) < 2:
                continue
            label = row[edge].strip()
            if re.fullmatch(r"(?:page\s*)?\d+(?:\s*(?:of|/)\s*\d+)?", label, re.I) or (
                counts[label] >= max(2, (len(pages) + 1) // 2) and len(label) < 80
                and not re.search(r"[.;:]$|\b(?:shall|may|must|will|agrees?|is|are)\b|^\d+\.", label, re.I)
            ):
                row.pop(edge)
    return ["\n".join(row).strip() for row in lines]


def parse_pdf(file_bytes: bytes, *, max_chars: int | None = None, max_pages: int | None = None) -> ParsedDocument:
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

        char_limit = max_chars if max_chars is not None else limits.CHARS
        page_limit = max_pages if max_pages is not None else limits.PAGES
        page_count = len(pdf)
        if page_count > page_limit:
            raise DocumentExtractionError("DOCUMENT_LIMIT", "PDF exceeds the page limit.")
        extracted_size = 0
        if page_count == 0:
            raise DocumentExtractionError(
                "EMPTY_DOCUMENT",
                "The uploaded PDF contains zero pages.",
            )

        with stage_timer("extract"):
            pages, scans = [], []
            for n, page in enumerate(pdf, 1):
                try:
                    selectable = _extract_pdf_page_text(page)
                except (RuntimeError, ValueError):
                    selectable = ""
                try:
                    if any(fitz.Rect(image["bbox"]).get_area() > page.rect.get_area() * .55
                           for image in page.get_image_info()) and len(selectable.split()) < 25:
                        scans.append(n)
                except (RuntimeError, ValueError):
                    scans.append(n)
                extracted_size += len(selectable)
                if extracted_size > char_limit:
                    raise DocumentExtractionError("DOCUMENT_LIMIT", "PDF exceeds the character limit.")
                pages.append(selectable)
            parts, ranges, missing = [], [], []
            cursor = 0
            for n, text in enumerate(_strip_running_margins(pages), 1):
                if not text:
                    missing.append(n)
                    continue
                if not any(c.isalpha() for c in text):
                    missing.append(n)
                if parts:
                    cursor += 2
                parts.append(text)
                ranges.append({"page": n, "startChar": cursor, "endChar": cursor + len(text)})
                cursor += len(text)
            raw = "\n\n".join(parts)
        if not raw or len(missing) == page_count:
            raise DocumentExtractionError(
                "SCANNED_DOCUMENT",
                "No selectable text was found in this PDF. It appears to be a scanned or image-only PDF, and OCR is not enabled in this runtime. Upload a selectable-text PDF, DOCX, or TXT file.",
            )
    finally:
        pdf.close()

    validated = validate_extracted_text(raw, source_kind="PDF", max_chars=max_chars)
    return ParsedDocument(
        raw_text=validated,
        page_count=page_count,
        was_scanned=False,
        parser_used="pymupdf",
        page_ranges=ranges, unreadable_pages=missing, suspected_scan_pages=scans,
    )


def parse_docx(file_bytes: bytes, *, max_chars: int | None = None) -> ParsedDocument:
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
        with zipfile.ZipFile(io.BytesIO(file_bytes)) as archive:
            members = archive.infolist()
            if ("word/document.xml" not in archive.namelist() or len(members) > 1500
                    or sum(item.file_size for item in members) > 48 * 1024**2
                    or any(item.flag_bits & 1 or item.filename.lower().endswith("vbaproject.bin")
                           for item in members)):
                raise ValueError("Invalid or oversized DOCX")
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

    with stage_timer("extract"):
        parts: list[str] = []
        from docx.table import Table
        for block in document.iter_inner_content():
            if not isinstance(block, Table):
                if block.text.strip():
                    parts.append(block.text.strip())
                continue
            seen = set()
            for row in block.rows:
                values = []
                for cell in row.cells:
                    if cell._tc not in seen and cell.text.strip():
                        seen.add(cell._tc)
                        values.append(cell.text.strip())
                if values:
                    parts.append(" | ".join(values))

        raw = "\n\n".join(parts).strip()
    if not raw:
        raise DocumentExtractionError(
            "EMPTY_DOCUMENT",
            "No readable text was found inside the uploaded DOCX document.",
        )

    validated = validate_extracted_text(raw, source_kind="DOCX", max_chars=max_chars)
    return ParsedDocument(
        raw_text=validated,
        page_count=None,
        was_scanned=False,
        parser_used="python-docx",
    )


def parse_document(
    filename: str,
    file_bytes: bytes,
    *,
    max_chars: int | None = None,
    max_pages: int | None = None,
) -> ParsedDocument:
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
        with stage_timer("extract"):
            text = file_bytes.decode(encoding, errors="replace").replace("\r\n", "\n").strip()
        validated = validate_extracted_text(text, source_kind="text", max_chars=max_chars)
        return ParsedDocument(
            raw_text=validated,
            page_count=None,
            was_scanned=False,
            parser_used="plaintext",
        )
    if ext == "pdf":
        if file_bytes and b"%PDF-" not in file_bytes[:1024]:
            raise DocumentExtractionError("CORRUPTED_DOCUMENT", "Expected a PDF document.")
        return parse_pdf(file_bytes, max_chars=max_chars, max_pages=max_pages)
    if ext == "docx":
        if file_bytes and not file_bytes.startswith(b"PK\x03\x04"):
            raise DocumentExtractionError("CORRUPTED_DOCUMENT", "Expected a valid DOCX archive.")
        return parse_docx(file_bytes, max_chars=max_chars)
    raise DocumentExtractionError(
        "UNSUPPORTED_FILE_TYPE",
        "Unsupported file type.",
    )
