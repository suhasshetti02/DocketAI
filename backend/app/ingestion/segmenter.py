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


def _unwrap_lines(lines: list[str]) -> str:
    """Merge PDF/DOCX soft line wraps while preserving internal readability."""
    merged = " ".join(part.strip() for part in lines if part.strip())
    return re.sub(r"\s{2,}", " ", merged).strip()


def _parse_block_into_clauses(block: str) -> list[tuple[str | None, str]]:
    """Extract (heading, normalized_text) entries from one paragraph/section block."""
    lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
    if not lines:
        return []

    inline_match = _INLINE_LEADIN_RE.match(block.strip())
    if inline_match and len(lines) == 1:
        lead_heading = inline_match.group(1).title()
        return [(lead_heading, _unwrap_lines(lines))]

    if len(lines) >= 2 and _is_heading_line(lines[0]):
        heading = lines[0]
        # Check if multiple numbered sections accidentally share the same block
        sub_clauses: list[tuple[str | None, str]] = []
        current_heading: str | None = heading
        body_lines: list[str] = []
        for ln in lines[1:]:
            if _SECTION_HEADING_RE.match(ln):
                if body_lines:
                    sub_clauses.append((current_heading, _unwrap_lines(body_lines)))
                elif current_heading:
                    sub_clauses.append((current_heading, current_heading))
                current_heading = ln
                body_lines = []
            else:
                body_lines.append(ln)
        if body_lines:
            sub_clauses.append((current_heading, _unwrap_lines(body_lines)))
        elif current_heading:
            sub_clauses.append((current_heading, current_heading))
        return sub_clauses

    return [(None, _unwrap_lines(lines))]


def segment_into_clauses(raw_text: str) -> List[RawClause]:
    """
    Segment normalized contract text into coherent clauses.

    Preserves multi-sentence sections and unwraps PDF hard wraps, falling back
    cleanly to sentence splitting for single-block unheaded test snippets.
    """
    text = (raw_text or "").replace("\r\n", "\n").strip()
    if not text:
        return []

    raw_blocks = [b.strip() for b in re.split(r"\n\s*\n+", text) if b.strip()]

    structured_items: list[tuple[str | None, str]] = []
    if len(raw_blocks) > 1:
        pending_title: str | None = None
        for block in raw_blocks:
            block_lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
            if len(block_lines) == 1 and _is_heading_line(block_lines[0]):
                if pending_title:
                    structured_items.append((pending_title, pending_title))
                pending_title = block_lines[0]
                continue
            parsed = _parse_block_into_clauses(block)
            if pending_title and parsed:
                first_heading, first_body = parsed[0]
                if first_heading is None:
                    parsed[0] = (pending_title, first_body)
                else:
                    structured_items.append((pending_title, pending_title))
                pending_title = None
            structured_items.extend(parsed)
        if pending_title:
            structured_items.append((pending_title, pending_title))
    else:
        single_lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        if len(single_lines) > 1 and any(_is_heading_line(ln) for ln in single_lines):
            current_heading: str | None = None
            buf: list[str] = []
            for ln in single_lines:
                if _is_heading_line(ln):
                    if buf:
                        structured_items.append((current_heading, _unwrap_lines(buf)))
                    current_heading = ln
                    buf = []
                else:
                    buf.append(ln)
            if buf:
                structured_items.append((current_heading, _unwrap_lines(buf)))
            elif current_heading:
                structured_items.append((current_heading, current_heading))
        else:
            unwrapped = _unwrap_lines(single_lines)
            sentences = [
                s.strip()
                for s in re.split(r"(?<=[.])\s+(?=[A-Z0-9])", unwrapped)
                if s.strip()
            ]
            structured_items = [(None, s) for s in (sentences or [unwrapped])]

    clauses: list[RawClause] = []
    cursor = 0
    for idx, (heading, body) in enumerate(structured_items):
        if not body:
            continue
        search_target = body[:40]
        found = text.find(search_target, cursor)
        start = found if found != -1 else cursor
        end = min(len(text), start + len(body))
        cursor = end
        clauses.append(
            RawClause(
                index=idx,
                heading=heading,
                text=body,
                start_char=start,
                end_char=end,
            )
        )
    return clauses
