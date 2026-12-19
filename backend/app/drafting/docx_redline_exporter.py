"""
Native OOXML Track Changes (.docx) exporter built on python-docx.

Revised paragraphs are emitted as real <w:ins>/<w:del> revision elements so
Word shows them as tracked changes that can be accepted or rejected.
"""
from __future__ import annotations

import io
import re
from datetime import datetime, timezone
from itertools import count

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt

from app.drafting.redliner import _norm, _revision_fields, compute_word_diff, locate_revision

_AUTHOR = "DocketAI"
_DISCLAIMER = (
    "Illustrative drafting suggestions only; not legal advice. Review all changes with qualified legal counsel."
)


def _text_run(text: str, *, deleted: bool = False) -> OxmlElement:
    run = OxmlElement("w:r")
    node = OxmlElement("w:delText" if deleted else "w:t")
    node.set(qn("xml:space"), "preserve")
    node.text = text
    run.append(node)
    return run


def _revision(kind: str, text: str, rev_id: int, stamp: str) -> OxmlElement:
    el = OxmlElement(kind)
    el.set(qn("w:id"), str(rev_id))
    el.set(qn("w:author"), _AUTHOR)
    el.set(qn("w:date"), stamp)
    el.append(_text_run(text, deleted=kind == "w:del"))
    return el


def _add_tracked_paragraph(doc, original: str, proposed: str, ids, stamp: str) -> None:
    paragraph = doc.add_paragraph()
    for token in compute_word_diff(original, proposed):
        if token.op == "equal":
            paragraph._p.append(_text_run(token.text))
        elif token.op == "delete":
            paragraph._p.append(_revision("w:del", token.text, next(ids), stamp))
        else:
            paragraph._p.append(_revision("w:ins", token.text, next(ids), stamp))


def _add_note(doc, text: str) -> None:
    run = doc.add_paragraph().add_run(text)
    run.italic = True
    run.font.size = Pt(9)


def _split_segments(contract_text: str, accepted_revisions: list[dict]) -> list[tuple[str, dict | None]]:
    """Split text into ordered (segment, revision-or-None) pieces using verified revision spans."""
    located: list[tuple[int, int, dict]] = []
    for rev in accepted_revisions or []:
        if not isinstance(rev, dict):
            continue
        original, _proposed, start, end = _revision_fields(rev)
        span = locate_revision(contract_text, original, start, end)
        if span and not any(span[0] < e and s < span[1] for s, e, _ in located):
            located.append((span[0], span[1], rev))
    located.sort(key=lambda t: t[0])
    segments: list[tuple[str, dict | None]] = []
    cursor = 0
    for s, e, rev in located:
        if s > cursor:
            segments.append((contract_text[cursor:s], None))
        segments.append((contract_text[s:e], rev))
        cursor = e
    if cursor < len(contract_text):
        segments.append((contract_text[cursor:], None))
    return segments


def build_redlined_docx_bytes(
    contract_text: str,
    accepted_revisions: list[dict],
    *,
    jurisdiction: str,
    domain: str,
    party_role: str = "neutral",
    delta: dict | None = None,
) -> bytes:
    """Render the contract with accepted revisions as native Word tracked changes."""
    now = datetime.now(timezone.utc).replace(microsecond=0)
    stamp = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    ids = count(1)

    doc = Document()
    doc.add_heading("DocketAI Redlined Contract", level=1)
    meta = [
        f"Jurisdiction: {jurisdiction}",
        f"Domain: {domain}",
        f"Perspective Role: {party_role}",
        f"Generated (UTC): {stamp}",
    ]
    if delta:
        meta.append(
            "Risk Delta: high {highBefore} -> {highAfter}, medium {mediumBefore} -> {mediumAfter}, "
            "conflicts {conflictsBefore} -> {conflictsAfter}".format(
                **{k: delta.get(k, 0) for k in (
                    "highBefore", "highAfter", "mediumBefore", "mediumAfter", "conflictsBefore", "conflictsAfter"
                )}
            )
        )
    meta.append(f"Notice: {_DISCLAIMER}")
    table = doc.add_table(rows=len(meta), cols=1)
    table.style = "Table Grid"
    for row, line in zip(table.rows, meta):
        row.cells[0].text = line

    for segment, rev in _split_segments(contract_text or "", accepted_revisions):
        if rev is None:
            for block in re.split(r"\n\s*\n", segment):
                if block.strip():
                    doc.add_paragraph(block.strip())
            continue
        original, proposed, _s, _e = _revision_fields(rev)
        _add_tracked_paragraph(doc, segment, proposed, ids, stamp)
        note = rev.get("rationale") or rev.get("citation")
        if note:
            _add_note(doc, f"[DocketAI Revision Note: {_norm(str(note))}]")

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()
