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
from app.classification.semantic_classifier import classify_semantic_batch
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
            "change the scope",
            "will deliver",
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
            "confidential materials",
            "non-disclosure",
            "non disclosure",
            "nondisclosure",
            "trade secret",
            "proprietary information",
            "keep secret",
            "treat even public information",
            "independently developed",
            "already known to the recipient",
            "lawfully obtained from a third party",
            "restrict access to project data",
        ),
    ),
    (
        "Indemnification",
        (
            "indemnification",
            "indemnify",
            "indemnity",
            "indemnifies",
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
            "duration and termination",
            "termination",
            "terminate",
            "end the tenancy",
            "tenancy runs from",
            "tenancy begins",
            "renewal requires",
            "evict",
            "eviction",
            "recover possession",
            "renew automatically",
            "auto-renew",
            "auto-renewal",
            "renewal notice",
            "initial term",
            "remain effective for",
            "agreement shall commence",
            "commence on the date of signing",
            "notice period",
            "notice schedule",
        ),
    ),
    (
        "Governing Law",
        (
            "governing law",
            "governed by the laws",
            "governs this agreement",
            "exclusive jurisdiction",
            "courts of",
            "courts in",
            "laws of india",
            "indian law",
            "laws applicable in",
            "laws of england",
            "laws of the united kingdom",
            "laws of uk",
        ),
    ),
    (
        "Dispute Resolution",
        (
            "dispute resolution",
            "governing law and disputes",
            "unresolved disputes",
            "negotiate for",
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
            "return or destroy",
            "destroy all confidential",
            "return all confidential",
            "return of materials",
            "delete the other party",
            "return all keys",
        ),
    ),
    (
        "Non-Solicitation",
        (
            "non-solicitation",
            "non-compete",
            "not compete",
            "competing business",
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
            "deposit of",
            "deposit",
            "refund it within",
        ),
    ),
    (
        "Rent Amount & Due Date",
        (
            "monthly rent",
            "pay rent",
            "rent amount",
            "rent and deposit",
            "rent and due date",
            "per month",
            "every month",
            "increase the rent",
            "rent",
        ),
    ),
    (
        "Repairing Obligations",
        (
            "repairing obligations",
            "maintenance and repairs",
            "maintain the structure",
            "structural defects",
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
    (
        "Property Access",
        (
            "access",
            "enter the property",
            "enter the premises",
            "notice before entering",
            "inspection",
            "inspect the premises",
            "landlord may enter",
            "landlord shall give",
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
            "not for signature",
            "fictional sample",
            "non-disclosure and services agreement",
            "non-disclosure agreement",
            "software services agreement",
            "residential tenancy agreement",
            "parties and purpose",
            "parties and premises",
            "parties and property",
            "parties and term",
        ),
    ):
        return True
    if "|" in (text or "") and re.search(r"\beffective\s+\d", combined):
        return True
    return False


class ClauseClassifier:
    def __init__(self, model_path: str = CLAUSE_CLASSIFIER_BASE_MODEL):
        self.model_path = model_path
        self._model = None  # Legal-BERT fine-tuning not active

    def classify(self, clauses: List[RawClause]) -> List[ClassifiedClause]:
        """Classify each clause using body keywords corroborated by headings; default to Unclassified."""
        results: list[ClassifiedClause] = []
        for clause in clauses:
            heading = getattr(clause, "heading", None)
            text = clause.text or ""
            h_low = (heading or "").lower()
            t_low = " ".join(text.lower().split())
            # Inline labels are display context, not evidence of an operative term.
            if heading and t_low.startswith(h_low + ". "):
                t_low = t_low[len(h_low) + 2:]
            operative = re.search(r"\b(?:shall|may|must|will|cannot|agrees?)\b", t_low)

            if _is_preamble_or_note(heading, text) and not (
                operative
                and _matches_any(
                    t_low,
                    ("shall keep", "shall indemnify", "withhold", "personal data", "governed by", "terminate", "shall pay"),
                )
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
                if _matches_any(t_low, tokens):
                    body_hits.append(category)

            tenancy_cats = {"Rent Amount & Due Date", "Security Deposit", "Utilities & Additional Charges", "Repairing Obligations"}
            if (
                re.search(r"\b(?:shall|must|will|may) (?:not )?pay\b", t_low)
                and not (set(heading_hits + body_hits) & tenancy_cats)
            ):
                body_hits.append("Payment Terms")

            # Body keywords determine the clause's actual subject; headings corroborate or provide fallback when body has no hits.
            ordered_labels = list(dict.fromkeys(body_hits if body_hits else heading_hits))

            if ordered_labels:
                primary = ordered_labels[0]
                rule_weight = 0.85 if primary in heading_hits else 0.72
            elif not operative and _is_preamble_or_note(heading, text):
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

        # Supplement only Unclassified operative clauses with local ONNX semantic embeddings.
        # Strong deterministic matches, negation, exceptions, and preamble detection remain untouched.
        unresolved = [
            i for i, r in enumerate(results)
            if r.clause_type == "Unclassified" and (r.text or "").strip()
        ]
        if unresolved:
            pairs = [(results[i].heading, results[i].text) for i in unresolved]
            try:
                sem_preds = classify_semantic_batch(pairs)
            except Exception:
                sem_preds = [([], 0.0) for _ in pairs]
            for pos, (labels, sim_score) in zip(unresolved, sem_preds):
                if labels:
                    cur = results[pos]
                    results[pos] = ClassifiedClause(
                        index=cur.index,
                        clause_type=labels[0],
                        confidence=round(float(sim_score), 4),  # raw cosine similarity, not probability
                        text=cur.text,
                        heading=cur.heading,
                        clause_types=labels,
                        classification_method="semantic_embedding",
                    )
        return results
