"""
Stage 2c — Jurisdiction & sub-jurisdiction detection.

Prioritizes explicit governing-law / court-jurisdiction clauses before falling
back to weaker country tokens, and returns None conservatively rather than
making a low-confidence guess.
"""
import re
from typing import Optional

from app.config import JURISDICTIONS

EXPLICIT_GOVERNING_LAW_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("uk", re.compile(r"\b(?:governed by|subject to)\s+the\s+laws?\s+of\s+(?:england\s+and\s+wales|england|scotland|northern\s+ireland|the\s+united\s+kingdom|uk)\b", re.IGNORECASE)),
    ("india", re.compile(r"\b(?:governed by|subject to)\s+the\s+laws?\s+of\s+(?:india|the\s+republic\s+of\s+india)\b", re.IGNORECASE)),
    ("us", re.compile(r"\b(?:governed by|subject to)\s+the\s+laws?\s+of\s+(?:the\s+state\s+of\s+[a-z\s]+|the\s+united\s+states|delaware|california|new\s+york)\b", re.IGNORECASE)),
    ("uk", re.compile(r"\b(?:courts?\s+of|jurisdiction\s+of(?:\s+the\s+courts?\s+of)?)\s+(?:england\s+and\s+wales|england|scotland|northern\s+ireland|london|edinburgh|belfast|the\s+united\s+kingdom)\b", re.IGNORECASE)),
    ("india", re.compile(r"\b(?:courts?\s+of|courts?\s+at|courts?\s+in|jurisdiction\s+of(?:\s+the\s+courts?\s+(?:of|at|in))?)\s+(?:india|bengaluru|bangalore|mumbai|delhi|new\s+delhi|chennai|hyderabad|pune|kolkata|karnataka|maharashtra|tamil\s+nadu)\b", re.IGNORECASE)),
    ("us", re.compile(r"\b(?:courts?\s+of|jurisdiction\s+of(?:\s+the\s+courts?\s+of)?)\s+(?:delaware|california|new\s+york|the\s+united\s+states)\b", re.IGNORECASE)),
]

GOVERNING_LAW_PATTERNS = {
    "india": ["laws of india", "indian law", "india"],
    "uk": ["laws of england and wales", "england and wales", "united kingdom", "uk"],
    "us": ["state of delaware", "laws of the state of", "us law", "united states"],
}

SUB_JURISDICTION_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("karnataka", re.compile(r"\b(?:karnataka|bengaluru|bangalore)\b", re.IGNORECASE)),
    ("maharashtra", re.compile(r"\b(?:maharashtra|mumbai|pune)\b", re.IGNORECASE)),
    ("delhi", re.compile(r"\b(?:new\s+delhi|delhi)\b", re.IGNORECASE)),
    ("tamil_nadu", re.compile(r"\b(?:tamil\s+nadu|chennai)\b", re.IGNORECASE)),
    ("england_wales", re.compile(r"\b(?:england\s+and\s+wales|london)\b", re.IGNORECASE)),
    ("scotland", re.compile(r"\b(?:scotland|edinburgh)\b", re.IGNORECASE)),
    ("northern_ireland", re.compile(r"\b(?:northern\s+ireland|belfast)\b", re.IGNORECASE)),
]


def detect_jurisdiction_from_text(full_contract_text: str) -> Optional[str]:
    """Return a jurisdiction when there is an explicit governing-law/court cue or strong fallback."""
    text = full_contract_text or ""
    for jurisdiction, pattern in EXPLICIT_GOVERNING_LAW_PATTERNS:
        if pattern.search(text):
            return jurisdiction

    lowered = text.lower()
    for jurisdiction, patterns in GOVERNING_LAW_PATTERNS.items():
        if any(re.search(rf"\b{re.escape(pattern)}\b", lowered) for pattern in patterns):
            return jurisdiction
    return None


def detect_sub_jurisdiction(full_contract_text: str) -> Optional[str]:
    """Detect Indian state/city or UK nation cues for state-level statute scoping."""
    text = full_contract_text or ""
    for sub_jur, pattern in SUB_JURISDICTION_PATTERNS:
        if pattern.search(text):
            return sub_jur
    return None


def validate_jurisdiction(value: str) -> str:
    if value not in JURISDICTIONS:
        raise ValueError(f"Unknown jurisdiction: {value}")
    return value
