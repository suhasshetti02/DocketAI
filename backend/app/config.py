"""
Central configuration for the pipeline. Keeping this in one place makes the
"locked scope" in Section 2 of the brief enforceable in code, not just docs.
"""
import os
import re
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent.parent
if os.getenv("DOCKET_DISABLE_DOTENV") != "1":
    load_dotenv(BACKEND_DIR / ".env", override=False)

# --- Locked scope (Section 2) -----------------------------------------
# Only jurisdictions with extracted statute data should be built here.
# The US corpus is intentionally absent for now; if a US statute set is added,
# it can be re-enabled in the same place.
JURISDICTIONS = ["india", "uk"]

DOMAINS = ["nda_service", "rental_tenancy"]

# Which domain is actually supported per jurisdiction. US has no Rental
# coverage because CUAD does not include residential leases (Section 2).
SUPPORTED_COMBOS = {
    "india": ["nda_service", "rental_tenancy"],
    "uk": ["nda_service", "rental_tenancy"],
    "us": ["nda_service"],
}


def _normalize_jurisdiction(value: str) -> str:
    normalized = (value or "").strip().lower().replace(" ", "_").replace("-", "_")
    aliases = {
        "india": "india",
        "uk": "uk",
        "united_kingdom": "uk",
        "united_states": "us",
        "us": "us",
    }
    return aliases.get(normalized, normalized)


def _normalize_domain(value: str) -> str:
    normalized = (value or "").strip().lower()
    normalized = normalized.replace("/", "_").replace("-", "_").replace(" ", "_")
    normalized = re.sub(r"_+", "_", normalized)

    aliases = {
        "nda_service_agreement": "nda_service",
        "nda_service": "nda_service",
        "rental_tenancy_agreement": "rental_tenancy",
        "rental_tenancy": "rental_tenancy",
    }
    return aliases.get(normalized, normalized)


def is_supported(jurisdiction: str, domain: str) -> bool:
    normalized_jurisdiction = _normalize_jurisdiction(jurisdiction)
    normalized_domain = _normalize_domain(domain)
    return (
        normalized_jurisdiction in JURISDICTIONS
        and normalized_domain in SUPPORTED_COMBOS.get(normalized_jurisdiction, [])
    )


def canonical_jurisdiction(jurisdiction: str) -> str:
    return _normalize_jurisdiction(jurisdiction)


def canonical_domain(domain: str) -> str:
    return _normalize_domain(domain)


# Supported party-role perspectives per domain (Phase 4 role-aware scoring).
SUPPORTED_ROLES: dict[str, list[str]] = {
    "nda_service": ["neutral", "disclosing_party", "receiving_party"],
    "rental_tenancy": ["neutral", "landlord", "tenant"],
}

_ROLE_ALIASES: dict[str, str] = {
    "": "neutral",
    "neutral": "neutral",
    "none": "neutral",
    "disclosing_party": "disclosing_party",
    "discloser": "disclosing_party",
    "client": "disclosing_party",
    "receiving_party": "receiving_party",
    "receiver": "receiving_party",
    "vendor": "receiving_party",
    "service_provider": "receiving_party",
    "supplier": "receiving_party",
    "consultant": "receiving_party",
    "landlord": "landlord",
    "lessor": "landlord",
    "tenant": "tenant",
    "lessee": "tenant",
    "occupier": "tenant",
}


def canonical_party_role(role: str | None, domain: str) -> str:
    """Normalize a party role for the given domain, raising ValueError if unsupported."""
    norm_domain = canonical_domain(domain)
    allowed = SUPPORTED_ROLES.get(norm_domain)
    if allowed is None:
        raise ValueError(f"Unsupported domain for party role: {domain}")
    raw = (role or "").strip().lower().replace("-", "_").replace(" ", "_")
    raw = re.sub(r"_+", "_", raw)
    normalized = _ROLE_ALIASES.get(raw, raw)
    if normalized not in allowed:
        raise ValueError(
            f"Unsupported party role '{role}' for domain '{norm_domain}'. "
            f"Allowed roles: {', '.join(allowed)}"
        )
    return normalized


# --- Paths --------------------------------------------------------------
DATA_DIR = Path(__file__).resolve().parent.parent / "data"
STATUTES_DIR = DATA_DIR / "statutes"
CHECKLISTS_DIR = DATA_DIR / "checklists"
CLAUSE_BANK_DIR = DATA_DIR / "clause_bank"
GRAPHS_DIR = DATA_DIR / "graphs"
FAISS_DIR = DATA_DIR / "faiss_indexes"

# --- Models (Section 5) --------------------------------------------------
CLAUSE_CLASSIFIER_BASE_MODEL = "nlpaueb/legal-bert-base-uncased"
SENTENCE_EMBEDDING_MODEL = os.getenv("DOCKET_SENTENCE_MODEL", "sentence-transformers/all-MiniLM-L6-v2")
LOCAL_MODEL_DIR = DATA_DIR / "models" / "all-MiniLM-L6-v2"

# Gemini configuration. The project remains deterministic by default; these
# values become active only when you explicitly wire a model-backed step.
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "REPLACE_ME")
GOOGLE_API_KEY = os.getenv("GOOGLE_API_KEY", GEMINI_API_KEY)
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-4-hydrogen")
GEMINI_VERIFIER_MODEL = os.getenv("GEMINI_VERIFIER_MODEL", "gemini-3.5-flash-lite")
GEMINI_BASE_URL = os.getenv("GEMINI_BASE_URL", "https://generativelanguage.googleapis.com")

# Embedding & hybrid retrieval configuration
GEMINI_EMBEDDING_MODEL = os.getenv("GEMINI_EMBEDDING_MODEL", "gemini-embedding-001")
_dim = os.getenv("DOCKET_EMBEDDING_DIM", "384")
if not re.fullmatch(r"[0-9]{1,4}", _dim) or not 1 <= int(_dim) <= 4096:
    raise ValueError("Invalid DOCKET_EMBEDDING_DIM")
EMBEDDING_DIMENSIONS = int(_dim)
EMBEDDING_BACKEND = os.getenv("DOCKET_EMBEDDING_BACKEND", "auto").lower()  # auto | gemini | local | off

# Generic LLM config used by any future prompt-backed pipeline stage.
LLM_PROVIDER = os.getenv("LLM_PROVIDER", "gemini").lower()
LLM_MODEL = os.getenv("LLM_MODEL", GEMINI_MODEL if LLM_PROVIDER == "gemini" else "REPLACE_ME")
LLM_REASONING_ALLOWED_STEPS = {"explanation"}


def get_gemini_config() -> dict[str, str]:
    """Return the currently configured Gemini connection values."""
    return {
        "api_key": GEMINI_API_KEY,
        "model": GEMINI_MODEL,
        "base_url": GEMINI_BASE_URL,
    }
