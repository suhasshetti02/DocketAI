"""
Stage 2a — Deterministic multi-label clause classification using headings + text.

Note: `CLAUSE_CLASSIFIER_BASE_MODEL` is preserved as configuration metadata for
planned Legal-BERT fine-tuning; no transformer weights are loaded at runtime.
"""
from dataclasses import dataclass, field
from functools import lru_cache
import re
from typing import List

from app.config import CLAUSE_CLASSIFIER_BASE_MODEL
from app.ingestion.segmenter import RawClause


@dataclass
class ClassifiedClause:
    index: int
    clause_type: str
    confidence: float
    text: str
    heading: str | None = None
    clause_types: list[str] = field(default_factory=list)
    classification_method: str = "deterministic_rules"


_CATEGORY_PATTERNS: list[tuple[str, tuple[str, ...]]] = [
    (
        "Scope of Services",
        (
            "scope of services",
            "scope of work",
            "services to be provided",
            "provide software",
            "consulting services",
            "deliverables",
            "statement of work",
            "services relate to",
            "scope may be changed",
        ),
    ),
    (
        "Payment Terms",
        (
            "payment terms",
            "payment",
            "withhold any payment",
            "payment dispute",
            "invoice",
            "remuneration",
            "billing",
            "consideration",
            "fees",
        ),
    ),
    (
        "Confidentiality",
        (
            "confidentiality",
            "confidential information",
            "non-disclosure",
            "non disclosure",
            "nondisclosure",
            "trade secret",
            "proprietary information",
            "keep secret",
        ),
    ),
    (
        "Indemnification",
        (
            "indemnification",
            "indemnify",
            "hold harmless",
            "defend against",
        ),
    ),
    (
        "Limitation of Liability",
        (
            "limitation of liability",
            "liability",
            "consequential damages",
            "indirect and consequential",
            "indirect damages",
            "cap on liability",
            "aggregate liability",
            "accepts no liability",
        ),
    ),
    (
        "Data Protection",
        (
            "data protection",
            "personal data",
            "personal information",
            "data fiduciary",
            "data principal",
            "retention period",
            "privacy",
            "dpdp",
            "gdpr",
        ),
    ),
    (
        "Term & Termination",
        (
            "term and termination",
            "term & termination",
            "termination",
            "terminate",
            "renew automatically",
            "auto-renew",
            "auto-renewal",
            "renewal notice",
            "initial term",
            "remain effective for",
            "agreement shall commence",
            "commence on the date of signing",
            "notice period",
        ),
    ),
    (
        "Governing Law",
        (
            "governing law",
            "governed by the laws",
            "exclusive jurisdiction",
            "courts of",
            "laws of india",
            "laws of england",
            "laws of the united kingdom",
            "laws of uk",
        ),
    ),
    (
        "Dispute Resolution",
        (
            "dispute resolution",
            "arbitration",
            "arbitrator",
            "mediation",
            "conciliation",
            "tribunal",
        ),
    ),
    (
        "Return/Destruction of Materials on Termination",
        (
            "return or destruction",
            "return/destruction",
            "destroy all confidential",
            "return all confidential",
            "return of materials",
        ),
    ),
    (
        "Non-Solicitation",
        (
            "non-solicitation",
            "non solicitation",
            "not solicit",
            "solicit any employee",
        ),
    ),
    (
        "Deposit Protection Scheme Reference",
        (
            "deposit protection scheme",
            "statutory deposit protection",
            "tenancy deposit scheme",
        ),
    ),
    (
        "Security Deposit",
        (
            "security deposit",
            "deposit",
        ),
    ),
    (
        "Rent Amount & Due Date",
        (
            "monthly rent",
            "rent amount",
            "rent and deposit",
            "tenancy",
        ),
    ),
    (
        "Repairing Obligations",
        (
            "repairing obligations",
            "repairs",
            "maintenance",
            "wear and tear",
            "structural",
        ),
    ),
    (
        "Utilities & Additional Charges",
        (
            "utilities",
            "council tax",
            "electricity",
            "water charges",
        ),
    ),
    (
        "Subletting Restrictions",
        (
            "sublet",
            "subletting",
            "assign the tenancy",
        ),
    ),
]


@lru_cache(maxsize=512)
def _phrase_pattern(phrase: str) -> re.Pattern[str]:
    parts = [re.escape(part) for part in phrase.strip().split()]
    body = r"\s+".join(parts)
    return re.compile(rf"(?<!\w){body}(?!\w)", re.IGNORECASE)


def _matches_any(text: str, phrases: tuple[str, ...]) -> bool:
    if not text:
        return False
    return any(_phrase_pattern(p).search(text) for p in phrases if p)


def _is_preamble_or_note(heading: str | None, text: str) -> bool:
    combined = f"{heading or ''} {text}".lower()
    if _matches_any(
        combined,
        (
            "this agreement is entered into",
            "entered into between",
            "synthetic test document",
            "not executed or intended for legal use",
            "non-disclosure and services agreement",
            "residential tenancy agreement",
        ),
    ):
        return True
    return False


class ClauseClassifier:
    def __init__(self, model_path: str = CLAUSE_CLASSIFIER_BASE_MODEL):
        self.model_path = model_path
        self._model = None  # Legal-BERT fine-tuning not active

    def classify(self, clauses: List[RawClause]) -> List[ClassifiedClause]:
        """Classify each clause using heading priority + body keywords; default to Unclassified."""
        results: list[ClassifiedClause] = []
        for clause in clauses:
            heading = getattr(clause, "heading", None)
            text = clause.text or ""
            h_low = (heading or "").lower()
            t_low = text.lower()
            combined = f"{h_low} {t_low}".strip()

            if _is_preamble_or_note(heading, text) and not _matches_any(
                t_low,
                ("shall keep", "shall indemnify", "withhold", "personal data", "governed by", "terminate"),
            ):
                results.append(
                    ClassifiedClause(
                        index=clause.index,
                        clause_type="Parties & Recitals",
                        confidence=0.70,
                        text=text,
                        heading=heading,
                        clause_types=["Parties & Recitals"],
                        classification_method="deterministic_rules",
                    )
                )
                continue

            heading_hits: list[str] = []
            body_hits: list[str] = []

            for category, tokens in _CATEGORY_PATTERNS:
                if h_low and _matches_any(h_low, tokens):
                    heading_hits.append(category)
                elif _matches_any(combined, tokens):
                    body_hits.append(category)

            ordered_labels: list[str] = []
            for label in heading_hits + body_hits:
                if label not in ordered_labels:
                    ordered_labels.append(label)

            if ordered_labels:
                primary = ordered_labels[0]
                rule_weight = 0.85 if heading_hits else 0.72
            elif _is_preamble_or_note(heading, text):
                primary = "Parties & Recitals"
                ordered_labels = [primary]
                rule_weight = 0.65
            else:
                primary = "Unclassified"
                ordered_labels = [primary]
                rule_weight = 0.35

            results.append(
                ClassifiedClause(
                    index=clause.index,
                    clause_type=primary,
                    confidence=rule_weight,
                    text=text,
                    heading=heading,
                    clause_types=ordered_labels,
                    classification_method="deterministic_rules",
                )
            )
        return results
