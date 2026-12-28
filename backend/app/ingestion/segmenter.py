"""
Stage 1b — Segmentation: split extracted contract text into structured clauses
while preserving headings, wrapped PDF prose, and multi-sentence sections.
"""
import re
from dataclasses import dataclass
from typing import List


@dataclass
class RawClause:
    index: int
    heading: str | None
    text: str
    start_char: int
    end_char: int


_SECTION_HEADING_RE = re.compile(
    r"^\s*(?:"
    r"(?:\d+(?:\.\d+)*|[IVXLC]+)\.\s+[A-Z][A-Za-z0-9 &/,()'’\-–—]{1,90}"
    r"|(?:ARTICLE|SECTION|CLAUSE|PART|SCHEDULE)\s+[IVXLC0-9.\-]+\s*(?:[:\-–—]\s*.*)?$"
    r")\s*$"
)

_TITLE_HEADING_RE = re.compile(
    r"^\s*(?:"
    r"[A-Z][A-Z0-9 &/,()\-–—]{2,60}"
    r"|(?:Non-Disclosure|Services?|Confidentiality|Payment|Indemnification|Liability|"
    r"Data Protection|Term(?:ination)?|Governing Law|Dispute Resolution|"
    r"Scope of Services|Non-Solicitation|Intellectual Property|Security Deposit|"
    r"Rent|Repairs|Maintenance|Notices?|General Provisions?)(?:\s+[A-Za-z0-9&/\-]+){0,6}"
    r")\s*$"
)

_INLINE_LEADIN_RE = re.compile(
    r"^\s*(PARTIES|CONFIDENTIALITY|TERM(?:\s*&\s*TERMINATION)?|GOVERNING LAW|"
    r"AUTO-RENEWAL|SCOPE(?:\s+OF\s+(?:SERVICES|WORK))?|PAYMENT(?:\s+TERMS)?|"
    r"INDEMNIFICATION(?:\s+AND\s+LIABILITY)?|LIMITATION OF LIABILITY|"
    r"DATA PROTECTION|DISPUTE RESOLUTION|RETURN(?:/DESTRUCTION)? OF MATERIALS|"
    r"NON-SOLICITATION|TENANCY|DEPOSIT|RENEWAL NOTICE|REPAIRS?)\.\s+(.+)$",
    re.DOTALL,
)


def _is_heading_line(line: str) -> bool:
    stripped = (line or "").strip()
    if not stripped or len(stripped) > 95:
        return False
    if re.search(r"\b(?:shall|may|must|will|cannot|agrees?|undertakes?|is|are)\b", stripped, re.I):
        return False
    if stripped.endswith((".", ";", ",", ":")):
        return False
    if _SECTION_HEADING_RE.match(stripped):
        return True
    words = stripped.split()
    if 1 <= len(words) <= 7 and _TITLE_HEADING_RE.match(stripped):
        return True
    return False


def detect_section_headings(raw_text: str) -> List[tuple[int, str]]:
    """Detect section headings across extracted lines."""
    matches: list[tuple[int, str]] = []
    cursor = 0
    for line in (raw_text or "").splitlines(keepends=True):
        stripped = line.strip()
        if _is_heading_line(stripped):
            pos = raw_text.find(stripped, cursor)
            if pos != -1:
                matches.append((pos, stripped))
        cursor += len(line)
    return matches


_NUMBER = re.compile(
    r"^(?:(?:Clause|Article|Section)\s+\d+(?:\.\d+)*(?:\([a-z0-9]+\))*[.)]?"
    r"|\d+(?:\.\d+)*(?:\([a-z0-9]+\))*[.)]"
    r"|\([a-z0-9]{1,5}\)|[a-z]\)|[ivxlc]+\.)\s+(?=\S)", re.I
)
_SENTENCE = re.compile(r"(?<=\.)\s+(?=[A-Z0-9])")


def segment_into_clauses(raw_text: str) -> List[RawClause]:
    """Build half-open spans directly in extracted text, even for repeated prose."""
    text = raw_text or ""
    clauses = []
    start = end = None
    heading = None
    heading_span = None
    numbered = False

    def emit():
        nonlocal start, end, numbered
        if start is None:
            return
        body = text[start:end]
        lead = _INLINE_LEADIN_RE.match(body)
        label = lead.group(1).title() if lead else heading
        # Retain multi-sentence numbered and headed provisions as a unit.
        splits = _SENTENCE.finditer(body) if not structured and not numbered and not label else ()
        left = start
        for split in splits:
            right = start + split.start()
            if re.search(r"\b(?:Mr|Mrs|Dr|Ltd|Pvt|Rs|No|Sec|Art|[A-Z])\.$", text[max(left, right-6):right]):
                continue
            clauses.append(RawClause(len(clauses), label, text[left:right], left, right))
            left = start + split.end()
        clauses.append(RawClause(len(clauses), label, text[left:end], left, end))
        start = end = None
        numbered = False

    structured = bool(re.search(r"\n[ \t\r]*\n", text))
    for match in re.finditer(r"[^\r\n]+", text):
        line = match[0].strip()
        if not line:
            continue
        left = match.start() + len(match[0]) - len(match[0].lstrip())
        right = left + len(line)
        number = _NUMBER.match(line)
        is_heading = _is_heading_line(line.rstrip(":")) or (
            number and _is_heading_line(line[number.end():].rstrip(":"))
        )
        gap = end is not None and text[end:left].count("\n") >= 2
        # A PDF block or page boundary can occur inside a sentence.
        if gap and text[end - 1] not in ".;:!?" and (line[0].islower() or text[end - 1] == ","):
            gap = False
        if is_heading or number or gap or _INLINE_LEADIN_RE.match(line):
            emit()
        if is_heading:
            if heading_span and heading and not number:
                heading = heading + " · " + line
            else:
                heading = line
            heading_span = (left, right)
            structured = True
            continue
        if gap and not number:
            heading = None
        if start is None:
            start = left
            numbered = bool(number)
        end = right
        heading_span = None
    emit()
    if heading_span:
        left, right = heading_span
        clauses.append(RawClause(len(clauses), heading, text[left:right], left, right))
    return clauses
