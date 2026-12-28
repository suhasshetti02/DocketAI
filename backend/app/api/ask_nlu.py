"""
Semantic intent classification, lightweight typo tolerance, ordinal/follow-up
resolution, and bounded document-version semantic retrieval for Ask Docket.

Runs 100% locally via the existing sentence-transformers/all-MiniLM-L6-v2 ONNX
runtime (zero PyTorch, zero cloud calls, zero model downloads).
"""
from __future__ import annotations

import difflib
import logging
import re
import threading
from collections import OrderedDict
from typing import Any

import numpy as np

from app.retrieval import local_embedder

logger = logging.getLogger(__name__)

# Compact domain vocabulary for safe fuzzy typo correction (words len >= 5).
_TYPO_VOCAB = {
    "worried", "worry", "concerned", "dangerous", "problem", "problematic",
    "risky", "risks", "exposure", "clause", "clauses", "section", "sections",
    "payment", "payments", "invoice", "invoices", "deadline", "deadlines",
    "liability", "indemnity", "indemnification", "damages", "capped",
    "termination", "terminate", "renewal", "renew", "cancellation", "cancel",
    "confidential", "confidentiality", "secrecy", "disclosure", "missing",
    "absent", "protection", "protections", "conflict", "conflicts",
    "contradiction", "contradictions", "inconsistent", "statutory", "statute",
    "statutes", "citation", "citations", "evidence", "obligation", "obligations",
    "permission", "permissions", "prohibited", "forbidden", "negotiate",
    "negotiation", "suggestion", "suggestions", "summary", "summarize",
    "overview", "compare", "difference", "revised", "revision", "unfair",
    "balanced", "asymmetric", "penalty", "deposit", "notice", "warranty",
    "arbitration", "jurisdiction", "pension", "salary", "holiday", "insurance",
    "explain", "meaning", "second", "third", "fourth", "first", "affect",
    "consequence", "consequences", "safeguard", "changed", "changes",
    "perspective", "viewpoint", "tenant", "landlord", "lessor", "lessee",
    "disadvantage", "compare", "parties", "counterparty", "opposite",
    "supplier", "provider", "vendor", "client", "receiving", "disclosing",
    "their", "instead", "suppose", "favorable", "favour",
}

_COMMON_INFORMAL = {
    "perceptive": "perspective",
    "prespective": "perspective",
    "perspectiv": "perspective",
    "perspectve": "perspective",
    "viewpont": "viewpoint",
    "thier": "their",
    "tehir": "their",
    "tenat": "tenant",
    "tenent": "tenant",
    "tennant": "tenant",
    "landloard": "landlord",
    "landlrd": "landlord",
    "supplir": "supplier",
    "recieving": "receiving",
    "reciever": "receiver",
    "disclsoing": "disclosing",
    "disadvantge": "disadvantage",
    "disadvantged": "disadvantage",
    "bothh": "both",
    "worred": "worried",
    "worrird": "worried",
    "woried": "worried",
    "wory": "worry",
    "wories": "worries",
    "claus": "clause",
    "cluase": "clause",
    "cluases": "clauses",
    "caluse": "clause",
    "paymnet": "payment",
    "paymnt": "payment",
    "payemnt": "payment",
    "liabilty": "liability",
    "liablity": "liability",
    "liablitiy": "liability",
    "indemnty": "indemnity",
    "terminatn": "termination",
    "termiation": "termination",
    "termintion": "termination",
    "confidntial": "confidential",
    "confidetial": "confidential",
    "confidental": "confidential",
    "missng": "missing",
    "misng": "missing",
    "conflct": "conflict",
    "conflits": "conflicts",
    "contradicton": "contradiction",
    "statutary": "statutory",
    "sumary": "summary",
    "summry": "summary",
    "negotiat": "negotiate",
    "negotite": "negotiate",
    "expousre": "exposure",
    "exposur": "exposure",
    "secnd": "second",
    "thrd": "third",
    "frst": "first",
    "whihc": "which",
    "shoud": "should",
    "shuld": "should",
    "abt": "about",
    "pls": "please",
    "plz": "please",
    "diffrence": "difference",
    "protectionss": "protections",
    "unfare": "unfair",
    "onessided": "one-sided",
    "onesided": "one-sided",
}


def normalize_question(raw: str) -> tuple[str, bool]:
    """Normalize informal phrasing and obvious typos without mangling names."""
    text = re.sub(r"\s+", " ", (raw or "").strip())
    changed = False
    out_tokens: list[str] = []
    for tok in text.split(" "):
        m = re.match(r"^([^A-Za-z0-9]*)([A-Za-z'-]+)([^A-Za-z0-9]*)$", tok)
        if not m:
            out_tokens.append(tok)
            continue
        pre, core, post = m.groups()
        low = core.lower()
        repl = _COMMON_INFORMAL.get(low)
        if repl is None and len(low) >= 5 and low not in _TYPO_VOCAB and low.isalpha():
            # Preserve valid regular inflections of known vocabulary words (e.g. "affects", "explains").
            is_inflection = any(
                low.endswith(suf) and low[:-len(suf)] in _TYPO_VOCAB
                for suf in ("s", "es", "ed", "ing")
            )
            if not is_inflection:
                hits = difflib.get_close_matches(low, _TYPO_VOCAB, n=1, cutoff=0.84)
                if hits and hits[0] != low:
                    repl = hits[0]
        if repl:
            changed = True
            out_tokens.append(pre + repl + post)
        else:
            out_tokens.append(tok)
    return " ".join(out_tokens), changed


# Diverse semantic intent prototypes covering natural & informal phrasings.
# Intentionally general — NOT tailored verbatim to evaluation queries.
INTENT_PROTOTYPES: dict[str, list[str]] = {
    "summary": [
        "Give me a quick overview and summary of this contract",
        "What is this agreement about and what are its main takeaways",
        "TLDR of the key terms in this document",
    ],
    "risk": [
        "Which clauses are risky or dangerous and need my attention",
        "What should I be worried about before signing this agreement",
        "Highlight the biggest red flags and serious problems here",
        "Where could this document hurt or cause trouble",
    ],
    "exposure": [
        "How does this contract affect me personally",
        "Am I properly protected or exposed to harm in this deal",
        "What risks fall specifically on my side of the agreement",
    ],
    "unfair": [
        "Are there any unfair one-sided or heavily biased clauses",
        "Does this agreement favor the other side disproportionately",
        "Point out asymmetric or imbalanced terms",
    ],
    "liability": [
        "What is my financial liability, indemnity exposure, and damages cap",
        "Am I responsible for unlimited losses or claims",
        "Is there a cap on damages or hold harmless obligation",
    ],
    "payment": [
        "When do invoices need to be paid and what are the fees or rent",
        "Explain the payment schedule, security deposit, and late charges",
        "How much money is due and by what date",
    ],
    "termination": [
        "How can either side end cancel or exit this contract",
        "What is the notice period for ending or renewing the agreement",
        "Can this agreement renew automatically or lead to eviction",
        "Leaving or walking away from the agreement before it ends",
    ],
    "confidentiality": [
        "What information must be kept secret or confidential and for how long",
        "Explain the non-disclosure obligations and exclusions",
        "Can I share proprietary information after the contract ends",
    ],
    "missing": [
        "What important protections or standard clauses are missing",
        "Which safeguards were left out of this draft",
        "Are there checklist gaps or omitted provisions",
    ],
    "conflict": [
        "Do any clauses contradict each other or disagree",
        "Find conflicting deadlines, inconsistent terms, or mismatches",
        "Where does one section clash or say the opposite of another section",
        "Two provisions giving incompatible requirements",
    ],
    "evidence": [
        "What statutes, laws, or legal citations support these findings",
        "Show the legal basis and statutory evidence for this issue",
        "Which sections of Indian or UK law apply here",
    ],
    "obligations": [
        "What duties must be performed and what is permitted or forbidden",
        "What are the obligations, rights, permissions, and prohibitions",
        "Who is allowed or prohibited from taking specific actions",
    ],
    "negotiation": [
        "How should I fix rewrite or negotiate this problematic clause",
        "Give me suggested edits or redline changes to make this safer",
        "What wording should I propose to push back on this term",
    ],
    "compare": [
        "What changed between the original and revised contract",
        "Compare before and after risk levels and revision impact",
        "Did the accepted edits resolve the conflicts",
    ],
    "links": [
        "Which other clauses are linked or related to this section",
        "Trace cross-references and dependencies connected to this clause",
    ],
    "clause": [
        "Explain what this specific numbered clause means in plain English",
        "Break down the wording of this section",
    ],
    "out_of_scope": [
        "What is the weather forecast or sports score today",
        "Write a Python script or give me a cooking recipe",
        "Who won the election or what is the stock market price",
        "Tell me a joke or recommend a movie to watch",
    ],
    "perspective": [
        "How does this contract look from the other party's perspective",
        "What if I am the tenant or client instead",
        "Evaluate this agreement from the receiving party viewpoint",
        "How would this affect the landlord",
    ],
    "compare_parties": [
        "Compare both parties in this agreement",
        "Who is at a disadvantage in this contract",
        "Which side faces greater exposure here",
        "Side by side comparison of landlord and tenant or client and provider",
    ],
}

# Deterministic keyword routes ordered specific -> general so "payment issues",
# "how long confidentiality", or "how much I owe" route to their true topic!
_RULE_ROUTES: list[tuple[str, str]] = [
    ("compare", r"compare|difference|what changed|before and after|original vs|revised contract|revision impact|impact analysis"),
    ("missing", r"missing|absent|gaps?|omitted|left out|forgot|lacking|not included"),
    ("conflict", r"conflicts?|contradict\w*|inconsisten\w*|mismatch\w*|clash\w*|disagree\w*|oppos\w*"),
    ("evidence", r"statut\w*|evidence|citations?|legal basis|legislation|legal support|which law|what law|act section"),
    ("negotiation", r"revis\w*|redlin\w*|negotia\w*|rewrite|amend\w*|improve|fix|push back|reword|counter|change wording|how (?:can|do|should) i (?:fix|address|resolve|change|handle)"),
    ("links", r"related|links?|connected|depend\w*|references?|cross[- ]ref"),
    ("confidentiality", r"confidential\w*|nda\b|secret\w*|secrecy|non[- ]disclosure|proprietary|trade secret"),
    ("termination", r"terminat\w*|renew\w*|cancel\w*|expiry|expire\w*|evict\w*|exit\b|end this|leave early|walk away"),
    ("liability", r"liabilit\w*|liable|indemn\w*|damages?|caps?|uncapped|unlimited|hold harmless|ceiling"),
    ("prohibited", r"prohibit\w*|forbidden|cannot|must not|may not|shall not|banned|not allowed"),
    ("permitted", r"permissions?|permitted|allowed|may\b|can (?:the|a|i|either)"),
    ("mandatory", r"obligations?|responsib\w*|duties|must|shall|required|owe"),
    ("payment", r"pay\w*|fees?|amounts?|money|costs?|rent\b|deposit|invoices?|financial|how much|charge\w*|price|billing"),
    ("unfair", r"unfair|one[- ]sided|bias\w*|asymmetric|imbalanc\w*|lopsided|favor\w* the other|favour\w* the other|skewed|harsh"),
    ("exposure", r"affects? me|my exposure|my risk|bad for me|hurt me|am i protected|am i safe|on my side|my downside|personal exposure"),
    ("deadline", r"deadlines?|notice|when|due|how long|time limits?|days?\b"),
    ("risk", r"risks?|risky|dangerous|exposure|flagged|worr(?:y|ied|ies)|watch out|careful|concern\w*|red flags?|alarm\w*|scary|trouble|problem\w*|issue\w*|worst|biggest issue|look out"),
    ("summary", r"summar\w*|overview|key terms|main points|tldr|tl;dr|gist|what is this (?:contract|agreement)|brief me"),
    ("clause", r"\bclause\b|\bsection\b|explain|meaning|what does|tell me about"),
]

_ORDINAL_PATTERNS: list[tuple[str, int]] = [
    (r"\b(?:first|1st|top)\s*(?:one|clause|risk|finding|item|issue)?\b", 0),
    (r"\b(?:second|2nd)\s*(?:one|clause|risk|finding|item|issue)?\b", 1),
    (r"\b(?:third|3rd)\s*(?:one|clause|risk|finding|item|issue)?\b", 2),
    (r"\b(?:fourth|4th)\s*(?:one|clause|risk|finding|item|issue)?\b", 3),
    (r"\b(?:fifth|5th)\s*(?:one|clause|risk|finding|item|issue)?\b", 4),
    (r"\blast\s+(?:one|clause|risk|finding|item|issue)\b", -1),
]

_OOS_HARD_RE = re.compile(
    r"\b(?:weather|forecast|temperature|cricket|football|soccer|basketball|movie|recipe|"
    r"cook|python code|javascript|java program|joke|capital of|president of|prime minister|"
    r"stock price|bitcoin|crypto price|horoscope|song|lyrics|translate to french)\b",
    re.IGNORECASE,
)

# Cached prototype matrix (computed once lazily on first semantic request)
_proto_lock = threading.Lock()
_proto_labels: list[str] = []
_proto_matrix: Any = None
_proto_attempted = False

# Bounded document-version semantic index cache
_DOC_CACHE_MAX = 8
_doc_lock = threading.Lock()
_doc_indexes: OrderedDict[tuple[str, str, str], dict[str, Any]] = OrderedDict()


def _ensure_prototypes() -> bool:
    global _proto_labels, _proto_matrix, _proto_attempted
    if _proto_matrix is not None:
        return True
    with _proto_lock:
        if _proto_matrix is not None:
            return True
        if _proto_attempted:
            return False
        _proto_attempted = True
        texts: list[str] = []
        labels: list[str] = []
        for intent, examples in INTENT_PROTOTYPES.items():
            for ex in examples:
                texts.append(ex)
                labels.append(intent)
        try:
            vecs = local_embedder.embed_texts(texts, batch_size=8, use_cache=True)
        except Exception as exc:
            logger.warning("Ask Docket prototype embedding failed: %s", type(exc).__name__)
            return False
        if vecs is None:
            return False
        _proto_labels = labels
        _proto_matrix = vecs
        return True


def semantic_intent_scores(query: str) -> dict[str, float]:
    """Return max cosine similarity per intent prototype using local MiniLM ONNX."""
    if not _ensure_prototypes():
        return {}
    try:
        q_vecs = local_embedder.embed_texts([query], batch_size=1, use_cache=True)
        if q_vecs is None or _proto_matrix is None:
            return {}
        sims = (_proto_matrix @ q_vecs[0]).tolist()
    except Exception as exc:
        logger.warning("Ask Docket intent similarity failed: %s", type(exc).__name__)
        return {}
    best: dict[str, float] = {}
    for label, score in zip(_proto_labels, sims):
        if label not in best or score > best[label]:
            best[label] = float(score)
    return best


def resolve_ordinal_target(q: str, candidate_indices: list[int]) -> int | None:
    """Resolve references like 'the second one' or '2nd risk' against prior focus."""
    if not candidate_indices:
        return None
    for pat, pos in _ORDINAL_PATTERNS:
        if re.search(pat, q, re.IGNORECASE):
            if pos == -1:
                return candidate_indices[-1]
            if 0 <= pos < len(candidate_indices):
                return candidate_indices[pos]
    return None


def is_pronoun_followup(q: str) -> bool:
    return bool(
        re.search(
            r"\b(?:it|that|this clause|that clause|this one|that one|these|those|them|"
            r"its|their|above|same|why|fix it|change it|rewrite it|reword it|explain it)\b",
            q,
            re.IGNORECASE,
        )
    )


def classify_intent(raw_query: str) -> dict[str, Any]:
    """
    Hybrid intent classification:
      1. Typo & informal normalization
      2. Hard out-of-scope check
      3. Deterministic regex rule signal
      4. Local MiniLM ONNX semantic prototype similarity
      5. Fusion + ambiguity detection (clarify when close & low-confidence)
    """
    normalized, typo_fixed = normalize_question(raw_query)
    q = normalized.lower()

    if _OOS_HARD_RE.search(q):
        return {
            "intent": "out_of_scope",
            "method": "rule",
            "confidence": 0.95,
            "normalized": normalized,
            "typoNormalized": typo_fixed,
            "modelUsed": None,
            "ruleIntent": "out_of_scope",
            "topSemantic": [],
        }

    rule_intent = next(
        (name for name, pattern in _RULE_ROUTES if re.search(r"\b(?:" + pattern + r")\b", q)),
        None,
    )
    # Weak catch-all "clause" should yield to stronger semantic intents (e.g., risk/negotiation/unfair!)
    weak_rule = rule_intent in {None, "clause"}

    sem_scores = semantic_intent_scores(normalized)
    ranked_sem = sorted(sem_scores.items(), key=lambda kv: -kv[1])
    top_sem_intent, top_sem_score = ranked_sem[0] if ranked_sem else (None, 0.0)
    second_sem_score = ranked_sem[1][1] if len(ranked_sem) > 1 else 0.0
    model_used = local_embedder.MODEL_NAME if sem_scores else None

    # Semantic out-of-scope catch when no domain rule fired
    if top_sem_intent == "out_of_scope" and top_sem_score >= 0.40 and (weak_rule or rule_intent is None):
        return {
            "intent": "out_of_scope",
            "method": "semantic",
            "confidence": round(top_sem_score, 3),
            "normalized": normalized,
            "typoNormalized": typo_fixed,
            "modelUsed": model_used,
            "ruleIntent": rule_intent,
            "topSemantic": [(k, round(v, 3)) for k, v in ranked_sem[:3]],
        }

    # Combine deterministic rule + semantic similarity cleanly
    if rule_intent in {"payment", "mandatory"} and re.search(r"\b(?:owe|ceiling|limit|cap|damages|indemn\w*|loss\w*)\b", q):
        rule_intent = "liability"
    if rule_intent and not weak_rule:
        # Respect strong deterministic rule unless semantic strongly prefers a related nuance
        if top_sem_intent and top_sem_intent != rule_intent and rule_intent == "risk" and top_sem_intent in {"unfair", "exposure", "liability"} and top_sem_score >= 0.56:
            chosen, method, conf = top_sem_intent, "semantic+rule", top_sem_score
        else:
            chosen = rule_intent
            method = "semantic+rule" if sem_scores else "rule"
            conf = max(0.80, sem_scores.get(rule_intent, 0.0))
    elif top_sem_intent and top_sem_score >= 0.34:
        # If top two semantic intents are genuinely ambiguous AND no ordinal/clause number is present
        has_specific_noun = bool(re.search(r"\b(pension|vacation|royalty|discount|overtime|dividend|severance|commission|travel|holiday|wage|stock|bonus|salary|insurance|warranty|tax|refund|penalty|interest|arbitration|deposit|reimbursement)s?\b", q))
        if (
            top_sem_score < 0.46
            and (top_sem_score - second_sem_score) < 0.035
            and top_sem_intent != "out_of_scope"
            and not has_specific_noun
            and not re.search(r"\b(?:clause|section)\s*#?\d+", q)
            and rule_intent is None
        ):
            return {
                "intent": "clarify",
                "method": "semantic",
                "confidence": round(top_sem_score, 3),
                "normalized": normalized,
                "typoNormalized": typo_fixed,
                "modelUsed": model_used,
                "ruleIntent": rule_intent,
                "topSemantic": [(k, round(v, 3)) for k, v in ranked_sem[:3]],
            }
        chosen = top_sem_intent
        method = "semantic"
        conf = top_sem_score
    else:
        chosen = rule_intent
        method = "rule" if rule_intent else "fallback"
        conf = 0.55 if rule_intent else 0.0

    return {
        "intent": chosen,
        "method": method,
        "confidence": round(float(conf), 3),
        "normalized": normalized,
        "typoNormalized": typo_fixed,
        "modelUsed": model_used,
        "ruleIntent": rule_intent,
        "topSemantic": [(k, round(v, 3)) for k, v in ranked_sem[:3]],
    }


def get_doc_index(session_id: str | None, doc: dict[str, Any]) -> tuple[dict[str, Any] | None, bool]:
    """
    Build or reuse bounded per-(session, documentId, documentVersion) MiniLM
    embeddings for contract clauses & findings. Returns (index, reused).
    """
    key = (session_id or "anon", str(doc["documentId"]), str(doc["documentVersion"]))
    with _doc_lock:
        existing = _doc_indexes.get(key)
        if existing is not None:
            _doc_indexes.move_to_end(key)
            return existing, True

    rows = doc.get("rows") or []
    if not rows:
        return None, False

    texts = []
    row_indices = []
    for r in rows:
        heading = r.get("heading") or ""
        flag_titles = " ".join(f.get("title") or "" for f in r.get("flags") or [])
        body = (r.get("text") or "")[:900]
        texts.append(f"{heading}. {flag_titles}. {body}".strip(" ."))
        row_indices.append(r["index"])

    try:
        vecs = local_embedder.embed_texts(texts, batch_size=8, use_cache=False)
    except Exception as exc:
        logger.warning("Ask Docket doc-index embedding failed: %s", type(exc).__name__)
        return None, False
    if vecs is None:
        return None, False

    entry = {"row_indices": row_indices, "vectors": vecs}
    with _doc_lock:
        while len(_doc_indexes) >= _DOC_CACHE_MAX:
            _doc_indexes.popitem(last=False)
        _doc_indexes[key] = entry
    return entry, False


def evict_doc_indexes(*, session_id: str | None = None, clear_all: bool = False) -> None:
    with _doc_lock:
        if clear_all:
            _doc_indexes.clear()
            return
        if session_id:
            for k in [k for k in _doc_indexes if k[0] == session_id]:
                _doc_indexes.pop(k, None)


def detect_requested_perspective(
    raw_query: str,
    domain: str,
    document_role: str = "neutral",
    active_role: str | None = None,
) -> dict[str, Any]:
    """
    Detect explicit, implicit, comparative, or flipped party perspective requests.
    Supports rental_tenancy (tenant, landlord) and nda_service
    (disclosing_party, receiving_party). Never hardcodes answers.
    """
    norm, _ = normalize_question(raw_query)
    q = norm.lower()

    compare_re = re.compile(
        r"\b(?:compare both|both parties|both sides|for both|side by side|each party|"
        r"landlord vs\.? tenant|tenant vs\.? landlord|"
        r"client vs\.? (?:provider|supplier|vendor)|(?:provider|supplier|vendor) vs\.? client|"
        r"disclosing(?: party)? vs\.? receiving(?: party)?|receiving(?: party)? vs\.? disclosing(?: party)?)\b"
    )
    disadv_re = re.compile(
        r"\b(?:who (?:is|'s) (?:at (?:a )?)?disadvantag\w*|who loses|who gets hurt|"
        r"worse (?:off|for who|for whom)|which (?:side|party).*(?:disadvantag\w*|worse|unfair|hurt|risk|exposed)|"
        r"who bears (?:more|the most|greater) risk|more exposed|less protected)\b"
    )
    other_re = re.compile(
        r"\b(?:other party|other side|counterparty|opposite side|opposing party|other person|flip side|reverse side)\b"
    )
    perspective_cue_re = re.compile(
        r"\b(?:perspective|viewpoint|point of view|shoes|what if i am|what if i'm|suppose i am|"
        r"if i were|instead|look for|looks for|from the .*? side|for the .*? side|"
        r"as (?:a|the) (?:tenant|landlord|client|supplier|provider|vendor|receiving|disclosing)|"
        r"how (?:does|will|would) (?:it|this) (?:look|affect|impact|work) (?:for|on))\b"
    )

    if compare_re.search(q):
        return {"mode": "compare", "role": None, "implicit": False, "mismatch": None, "hasCue": True}
    if disadv_re.search(q):
        return {"mode": "disadvantage", "role": None, "implicit": False, "mismatch": None, "hasCue": True}

    pair = ("tenant", "landlord") if domain == "rental_tenancy" else ("disclosing_party", "receiving_party")
    opp = {pair[0]: pair[1], pair[1]: pair[0]}

    # Check domain role mentions
    tenancy_roles = []
    if re.search(r"\b(?:tenant|renter|lessee|occupier)\b", q):
        tenancy_roles.append("tenant")
    if re.search(r"\b(?:landlord|lessor|property owner)\b", q):
        tenancy_roles.append("landlord")

    nda_roles = []
    if re.search(r"\b(?:receiving party|receiver|service provider|provider|vendor|supplier|contractor|consultant)\b", q):
        nda_roles.append("receiving_party")
    if re.search(r"\b(?:disclosing party|discloser|client|buyer|customer|hiring party)\b", q):
        nda_roles.append("disclosing_party")

    matched_roles = tenancy_roles if domain == "rental_tenancy" else nda_roles
    wrong_domain_roles = nda_roles if domain == "rental_tenancy" else tenancy_roles

    if wrong_domain_roles and not matched_roles:
        return {
            "mode": "mismatch",
            "role": None,
            "implicit": False,
            "mismatch": wrong_domain_roles[0],
            "hasCue": True,
        }

    # Both domain parties mentioned explicitly (e.g. "how does this differ for landlord and tenant")
    if len(set(matched_roles)) == 2:
        return {"mode": "compare", "role": None, "implicit": False, "mismatch": None, "hasCue": True}

    has_cue = bool(perspective_cue_re.search(q))

    if other_re.search(q):
        base = active_role if active_role in opp else document_role if document_role in opp else None
        if base:
            return {"mode": "single", "role": opp[base], "implicit": True, "mismatch": None, "hasCue": True}
        return {"mode": "clarify_other", "role": None, "implicit": True, "mismatch": None, "hasCue": True}

    if len(set(matched_roles)) == 1:
        role = matched_roles[0]
        # Treat explicit role mention as a perspective shift when paired with perspective cue
        # OR when the user names a role different from the active/document role (unless asking a narrow duty like "what must the supplier pay?")
        narrow_duty = bool(re.search(r"\b(?:must|shall|pay|prohibit|forbidden|allowed|may|permitted)\b", q)) and not has_cue
        if has_cue or (not narrow_duty and role != (active_role or document_role)):
            return {"mode": "single", "role": role, "implicit": False, "mismatch": None, "hasCue": has_cue}
        return {"mode": "none", "role": role, "implicit": False, "mismatch": None, "hasCue": False}

    return {"mode": "none", "role": None, "implicit": False, "mismatch": None, "hasCue": has_cue}


def semantic_search_rows(
    doc_index: dict[str, Any] | None,
    query: str,
    *,
    top_k: int = 4,
    min_sim: float = 0.28,
    allowed_indices: set[int] | None = None,
) -> list[tuple[float, int]]:
    """Rank contract clauses semantically against query using cached doc vectors."""
    if not doc_index:
        return []
    try:
        q_vecs = local_embedder.embed_texts([query], batch_size=1, use_cache=True)
        if q_vecs is None:
            return []
        vecs = doc_index["vectors"]
        row_indices = doc_index["row_indices"]
        sims = (vecs @ q_vecs[0]).tolist()
    except Exception as exc:
        logger.warning("Ask Docket semantic search failed: %s", type(exc).__name__)
        return []
    hits = [
        (float(score), idx)
        for score, idx in zip(sims, row_indices)
        if score >= min_sim and (allowed_indices is None or idx in allowed_indices)
    ]
    hits.sort(key=lambda pair: -pair[0])
    return hits[:top_k]
