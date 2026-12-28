"""
Lightweight local semantic clause classifier backed by the locally bundled
sentence-transformers/all-MiniLM-L6-v2 ONNX embedder.

Supplements deterministic keyword/heading rules when rules miss paraphrased
headings or legal phrasing. Similarity scores are cosine similarities — never
interpreted as calibrated probabilities.
"""
from __future__ import annotations

import logging
import os

from app.retrieval import local_embedder

logger = logging.getLogger(__name__)

# Calibrated thresholds on 384-d cosine similarity against category prototypes.
PRIMARY_THRESHOLD = float(os.getenv("DOCKET_SEMANTIC_THRESHOLD", "0.40"))
MIN_MARGIN = 0.025
MULTI_LABEL_THRESHOLD = 0.46

# General representative legal descriptions for supported DocketAI categories.
# Intentionally generic so unseen contract wording generalizes cleanly.
CATEGORY_PROTOTYPES: dict[str, list[str]] = {
    "Scope of Services": [
        "Scope of work, deliverables, project tasks, technical specifications, milestones, and services to be performed by a contractor or vendor.",
        "Changes, revisions, or modifications to deliverables, specifications, or project scope with or without mutual approval or change control.",
    ],
    "Payment Terms": [
        "Invoices, billing schedule, commercial charges, fees, remuneration, payment deadlines, wire transfer, and remittance of undisputed sums.",
        "Late payment interest, withholding or deferral of payment during billing disputes, and invoice settlement obligations.",
    ],
    "Confidentiality": [
        "Confidential and proprietary information, trade secrets, non-disclosure, internal know-how, unpublished designs, pricing matrices, and secrecy obligations.",
        "Exceptions to confidentiality for public domain information, independently developed materials, prior knowledge, or legally compelled disclosure.",
    ],
    "Indemnification": [
        "Obligation to indemnify, defend, and hold harmless another party against third-party claims, losses, liabilities, and legal expenses.",
    ],
    "Limitation of Liability": [
        "Maximum aggregate liability cap, damages ceiling, unlimited or uncapped responsibility, and exclusion of indirect, consequential, or lost profit damages.",
        "Whether liability is restricted to a fixed monetary cap or months of fees, or whether a party assumes uncapped exposure for losses.",
    ],
    "Termination & Notice Period": [
        "Termination, cancellation, exit, wind down, or cessation of the agreement or engagement, with or without prior written notice period.",
        "Fixed term expiry, renewal, automatic extension, and notice required to end the contractual relationship.",
    ],
    "Governing Law & Jurisdiction": [
        "Choice of governing law, applicable national or state statutes, courts having jurisdiction, venue, and dispute resolution or arbitration.",
    ],
    "Data Protection & Privacy": [
        "Personal data processing, privacy compliance, data subject consent, retention periods, data breaches, and cross-border data transfers.",
    ],
    "Intellectual Property": [
        "Ownership, assignment, licensing, copyright, patents, moral rights, and background or foreground intellectual property created during services.",
    ],
    "Non-Compete / Restraint": [
        "Post-termination restraint of trade, non-compete, non-solicitation, or restriction against working for competing businesses, or explicit absence of such restraint.",
    ],
    "Rent Amount & Due Date": [
        "Monthly residential rent payable by a tenant to a landlord, due date of each month, and bank transfer payment instructions.",
    ],
    "Security Deposit": [
        "Residential tenancy security deposit amount, protection scheme, refund timeline after handover, and lawful deductions for arrears or damage.",
    ],
    "Repairing Obligations": [
        "Landlord and tenant responsibilities for structural repairs, plumbing, heating, fitness for habitation, maintenance, and damage beyond ordinary wear.",
    ],
    "Utilities & Additional Charges": [
        "Responsibility for electricity, water, gas, council tax, internet, utility bills, and building association or maintenance charges.",
    ],
    "Subletting & Assignment": [
        "Restrictions on subletting, assigning, transferring, or parting with possession of leased residential premises without landlord consent.",
    ],
    "Property Access & Inspection": [
        "Landlord right to enter and inspect leased residential premises, required prior notice period, tenant consent, and emergency entry exceptions.",
    ],
}

_PROTO_CACHE: dict[str, object] = {}


def _get_prototype_vectors():
    if "labels" in _PROTO_CACHE:
        return _PROTO_CACHE["labels"], _PROTO_CACHE["matrix"]
    import numpy as np

    labels: list[str] = []
    texts: list[str] = []
    for cat, descs in CATEGORY_PROTOTYPES.items():
        for d in descs:
            labels.append(cat)
            texts.append(d)
    vecs = local_embedder.embed_texts(texts, batch_size=32, use_cache=False)
    if vecs is None:
        return None, None
    _PROTO_CACHE["labels"] = labels
    _PROTO_CACHE["matrix"] = np.asarray(vecs, dtype="float32")
    return _PROTO_CACHE["labels"], _PROTO_CACHE["matrix"]


def classify_semantic_batch(
    clauses: list[tuple[str | None, str]],
) -> list[tuple[list[str], float]]:
    """
    Classify a batch of (heading, body) pairs using local ONNX embeddings.
    Returns one (labels_list, best_cosine_similarity) per clause; returns
    ([], 0.0) when uncertain or when the local embedder is unavailable.
    """
    if not clauses:
        return []
    backend = (os.getenv("DOCKET_EMBEDDING_BACKEND") or "auto").lower()
    if backend == "off":
        return [([], 0.0) for _ in clauses]
    ready, _ = local_embedder.model_files_ready()
    if not ready:
        return [([], 0.0) for _ in clauses]

    import numpy as np

    proto_labels, proto_matrix = _get_prototype_vectors()
    if proto_labels is None or proto_matrix is None:
        return [([], 0.0) for _ in clauses]

    inputs = [f"{(h or '').strip()}. {(t or '').strip()}".strip(" .") for h, t in clauses]
    vecs = local_embedder.embed_texts(inputs, batch_size=32, use_cache=True)
    if vecs is None:
        return [([], 0.0) for _ in clauses]

    sims = vecs @ proto_matrix.T  # cosine similarity (N, P)
    out: list[tuple[list[str], float]] = []
    for row in sims:
        # Aggregate by max similarity per category across its prototypes
        per_cat: dict[str, float] = {}
        for lbl, score in zip(proto_labels, row):
            val = float(score)
            if lbl not in per_cat or val > per_cat[lbl]:
                per_cat[lbl] = val
        ranked = sorted(per_cat.items(), key=lambda kv: kv[1], reverse=True)
        if not ranked:
            out.append(([], 0.0))
            continue
        top_cat, top_score = ranked[0]
        runner_score = ranked[1][1] if len(ranked) > 1 else 0.0
        if top_score < PRIMARY_THRESHOLD:
            out.append(([], round(top_score, 4)))
            continue
        # Abstain on flat, noisy matches near threshold
        if top_score < (PRIMARY_THRESHOLD + 0.08) and (top_score - runner_score) < MIN_MARGIN:
            out.append(([], round(top_score, 4)))
            continue
        labels = [top_cat]
        for cat, sc in ranked[1:3]:
            if sc >= MULTI_LABEL_THRESHOLD and (top_score - sc) <= 0.08:
                labels.append(cat)
        out.append((labels, round(top_score, 4)))
    return out
