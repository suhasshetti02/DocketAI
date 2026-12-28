"""
Formal numerical & temporal interval constraint reasoning (DocketAI V3 Phase 5).

Represents contractual deadlines, notice periods, terms, and liability caps as
mathematical intervals [low, high] / (low, high) with explicit units and currency.
Never converts business days to calendar days or invents exchange rates.
"""
from __future__ import annotations

import math
import re
from typing import Literal

from pydantic import BaseModel

IntervalUnit = Literal["day", "business_day", "month", "year", "money", "unknown"]
IntervalOutcome = Literal[
    "unsatisfiable",
    "overlapping_inconsistent",
    "equivalent",
    "incompatible_units",
    "unbounded_vs_capped",
    "insufficient_information",
]


class NumericInterval(BaseModel):
    low: float | None = None  # None represents -inf (or 0 lower bound where implicit)
    low_inclusive: bool = True
    high: float | None = None  # None represents +inf
    high_inclusive: bool = True
    unit: IntervalUnit = "unknown"
    currency: str | None = None
    operator_label: str = "unspecified"
    raw_text: str = ""


_CUR_MAP = {
    "RS": "INR",
    "RS.": "INR",
    "INR": "INR",
    "₹": "INR",
    "GBP": "GBP",
    "£": "GBP",
    "USD": "USD",
    "$": "USD",
    "EUR": "EUR",
    "€": "EUR",
}


def _norm_unit(raw_unit: str | None, is_business: bool = False) -> IntervalUnit:
    u = (raw_unit or "").strip().lower()
    if u.startswith("day"):
        return "business_day" if is_business else "day"
    if u.startswith("month"):
        return "month"
    if u.startswith("year"):
        return "year"
    return "unknown"


_BETWEEN_RE = re.compile(
    r"\bbetween\s+(\d+(?:\.\d+)?)\s+and\s+(\d+(?:\.\d+)?)\s+(business\s+|calendar\s+)?(days?|months?|years?)\b",
    re.IGNORECASE,
)
_EXACT_RE = re.compile(
    r"\b(?:exactly|precisely)\s+(\d+(?:\.\d+)?)\s+(business\s+|calendar\s+)?(days?|months?|years?)\b",
    re.IGNORECASE,
)
_AT_LEAST_RE = re.compile(
    r"\b(?:at\s+least|no\s+less\s+than|not\s+less\s+than|not\s+before|no\s+earlier\s+than|minimum\s+(?:of\s+)?)\s*"
    r"(\d+(?:\.\d+)?)\s+(business\s+|calendar\s+)?(days?|months?|years?)\b",
    re.IGNORECASE,
)
_AFTER_RE = re.compile(
    r"\b(?:after|more\s+than|greater\s+than|exceeding)\s+(\d+(?:\.\d+)?)\s+(business\s+|calendar\s+)?(days?|months?|years?)\b",
    re.IGNORECASE,
)
_BEFORE_STRICT_RE = re.compile(
    r"\b(?:strictly\s+before|less\s+than|fewer\s+than|before)\s+(\d+(?:\.\d+)?)\s+(business\s+|calendar\s+)?(days?|months?|years?)\b",
    re.IGNORECASE,
)
_WITHIN_RE = re.compile(
    r"\b(?:within|no\s+later\s+than|not\s+later\s+than|up\s+to|at\s+most|not\s+more\s+than)\s+"
    r"(\d+(?:\.\d+)?)\s+(business\s+|calendar\s+)?(days?|months?|years?)\b",
    re.IGNORECASE,
)
_PLAIN_NOTICE_RE = re.compile(
    r"\b(\d+(?:\.\d+)?)\s+(business\s+|calendar\s+)?(days?|months?|years?)['’]?(?:\s+prior)?(?:\s+written)?\s+notice\b",
    re.IGNORECASE,
)
_MONEY_CAP_RE = re.compile(
    r"\b(?:not\s+exceed(?:ing)?|capped\s+at|limited\s+to|maximum\s+(?:aggregate\s+)?liability\s+(?:of\s+)?|up\s+to)\s*"
    r"(INR|Rs\.?|GBP|USD|EUR|₹|£|\$|€)\s*([\d,]+(?:\.\d{1,2})?)",
    re.IGNORECASE,
)
_UNLIMITED_RE = re.compile(
    r"\b(?:unlimited|uncapped|without\s+(?:any\s+)?(?:limit|ceiling|cap))\b",
    re.IGNORECASE,
)


def extract_time_interval(text: str) -> NumericInterval | None:
    """Extract a temporal interval preserving inclusive/exclusive bounds & business vs calendar day."""
    s = text or ""
    if m := _BETWEEN_RE.search(s):
        a, b = float(m.group(1)), float(m.group(2))
        lo, hi = (a, b) if a <= b else (b, a)
        return NumericInterval(
            low=lo, low_inclusive=True, high=hi, high_inclusive=True,
            unit=_norm_unit(m.group(4), "business" in (m.group(3) or "").lower()),
            operator_label="between", raw_text=m.group(0),
        )
    if m := _EXACT_RE.search(s):
        v = float(m.group(1))
        return NumericInterval(
            low=v, low_inclusive=True, high=v, high_inclusive=True,
            unit=_norm_unit(m.group(3), "business" in (m.group(2) or "").lower()),
            operator_label="exactly", raw_text=m.group(0),
        )
    if m := _AT_LEAST_RE.search(s):
        v = float(m.group(1))
        return NumericInterval(
            low=v, low_inclusive=True, high=None, high_inclusive=False,
            unit=_norm_unit(m.group(3), "business" in (m.group(2) or "").lower()),
            operator_label="at_least", raw_text=m.group(0),
        )
    if m := _AFTER_RE.search(s):
        v = float(m.group(1))
        return NumericInterval(
            low=v, low_inclusive=False, high=None, high_inclusive=False,
            unit=_norm_unit(m.group(3), "business" in (m.group(2) or "").lower()),
            operator_label="after", raw_text=m.group(0),
        )
    if m := _WITHIN_RE.search(s):
        v = float(m.group(1))
        return NumericInterval(
            low=0.0, low_inclusive=True, high=v, high_inclusive=True,
            unit=_norm_unit(m.group(3), "business" in (m.group(2) or "").lower()),
            operator_label="within", raw_text=m.group(0),
        )
    if m := _BEFORE_STRICT_RE.search(s):
        v = float(m.group(1))
        return NumericInterval(
            low=0.0, low_inclusive=True, high=v, high_inclusive=False,
            unit=_norm_unit(m.group(3), "business" in (m.group(2) or "").lower()),
            operator_label="before", raw_text=m.group(0),
        )
    if m := _PLAIN_NOTICE_RE.search(s):
        v = float(m.group(1))
        return NumericInterval(
            low=v, low_inclusive=True, high=None, high_inclusive=False,
            unit=_norm_unit(m.group(3), "business" in (m.group(2) or "").lower()),
            operator_label="at_least", raw_text=m.group(0),
        )
    return None


def extract_money_interval(text: str) -> NumericInterval | None:
    """Extract monetary cap or unlimited exposure interval."""
    s = text or ""
    if m := _MONEY_CAP_RE.search(s):
        cur = _CUR_MAP.get(m.group(1).upper(), m.group(1).upper())
        val = float(m.group(2).replace(",", ""))
        return NumericInterval(
            low=0.0, low_inclusive=True, high=val, high_inclusive=True,
            unit="money", currency=cur, operator_label="not_exceeding", raw_text=m.group(0),
        )
    if m := _UNLIMITED_RE.search(s):
        # Guard against negated "not unlimited"
        prefix = s[max(0, m.start() - 25):m.start()].lower()
        if re.search(r"\b(?:not|never|no)\b", prefix):
            return None
        return NumericInterval(
            low=0.0, low_inclusive=True, high=None, high_inclusive=False,
            unit="money", currency=None, operator_label="unlimited", raw_text=m.group(0),
        )
    return None


def _fmt_num(v: float | None, is_low: bool) -> str:
    if v is None:
        return "-∞" if is_low else "∞"
    return str(int(v)) if v.is_integer() else f"{v:g}"


def format_interval(iv: NumericInterval) -> str:
    lb = "[" if iv.low_inclusive else "("
    rb = "]" if iv.high_inclusive and iv.high is not None else ")"
    unit_suffix = f" {iv.currency}" if iv.unit == "money" and iv.currency else ("" if iv.unit == "unknown" else f" {iv.unit.replace('_', ' ')}s")
    return f"{lb}{_fmt_num(iv.low, True)}, {_fmt_num(iv.high, False)}{rb}{unit_suffix}"


def _plural_unit(unit: IntervalUnit, value: float) -> str:
    base = unit.replace("_", " ")
    if base == "money":
        return ""
    return f"{base}" if value == 1 else f"{base}s"


def explain_overlap(
    a: NumericInterval,
    b: NumericInterval,
    inter_iv: NumericInterval,
    *,
    subject: str = "",
) -> str:
    """
    Generate an accurate, plain-English explanation of the shared feasible
    interval strictly from actual operators, bounds, and units.
    Never hardcodes specific numerical examples.
    """
    subj_low = subject.strip().lower()
    is_notice = "notice" in subj_low
    is_payment = any(k in subj_low for k in ("pay", "invoice", "remit", "rent"))

    if a.operator_label == "within" and b.operator_label == "within" and inter_iv.high is not None:
        unit_txt = _plural_unit(inter_iv.unit, inter_iv.high)
        lead = "Payment" if is_payment else ("Completion" if subj_low else "Action")
        return (
            f"{lead} within {_fmt_num(inter_iv.high, False)} {unit_txt} satisfies both provisions, "
            "although their stated deadlines differ."
        )

    if a.operator_label == "at_least" and b.operator_label == "at_least" and inter_iv.low is not None:
        unit_txt = _plural_unit(inter_iv.unit, inter_iv.low)
        noun = f"{unit_txt} notice" if is_notice else unit_txt
        return (
            f"Providing at least {_fmt_num(inter_iv.low, True)} {noun} satisfies both minimum "
            "requirements, although their stated thresholds differ."
        )

    if inter_iv.low is not None and inter_iv.high is not None and inter_iv.low == inter_iv.high:
        unit_txt = _plural_unit(inter_iv.unit, inter_iv.low)
        return (
            f"Only {_fmt_num(inter_iv.low, True)} {unit_txt} satisfies both provisions simultaneously, "
            "although their stated bounds differ."
        )

    return (
        f"Values within {format_interval(inter_iv)} satisfy both provisions simultaneously, "
        "although their stated wording differs."
    )


def compare_intervals(a: NumericInterval | None, b: NumericInterval | None, *, subject: str = "") -> dict:
    """
    Compute exact intersection and formal relationship between two NumericIntervals.
    Never converts business days <-> calendar days or assumes exchange rates.
    """
    if a is None or b is None:
        return {"outcome": "insufficient_information", "intersection": None, "reason": "One or both clauses lack an extractable numerical constraint."}

    if a.unit != b.unit:
        return {
            "outcome": "incompatible_units",
            "intersection": None,
            "reason": f"Cannot compare {a.unit.replace('_', ' ')} ({format_interval(a)}) directly against {b.unit.replace('_', ' ')} ({format_interval(b)}) without an explicit conversion rule.",
        }

    if a.unit == "money" and a.currency and b.currency and a.currency != b.currency:
        return {
            "outcome": "incompatible_units",
            "intersection": None,
            "reason": f"Different currencies ({a.currency} vs {b.currency}); no exchange rate assumed.",
        }

    # Unbounded/unlimited vs explicit monetary cap
    if a.unit == "money" and ((a.operator_label == "unlimited" and b.high is not None) or (b.operator_label == "unlimited" and a.high is not None)):
        return {
            "outcome": "unbounded_vs_capped",
            "intersection": format_interval(a if a.high is not None else b),
            "reason": f"Uncapped exposure ({format_interval(a if a.high is None else b)}) conflicts with monetary cap ({format_interval(a if a.high is not None else b)}).",
        }

    # Exact equivalence
    if (
        a.low == b.low
        and a.high == b.high
        and a.low_inclusive == b.low_inclusive
        and a.high_inclusive == b.high_inclusive
    ):
        return {
            "outcome": "equivalent",
            "intersection": format_interval(a),
            "reason": f"Both constraints define the exact same interval {format_interval(a)}.",
        }

    # Compute intersection lower bound = max(a.low, b.low)
    a_lo = -math.inf if a.low is None else a.low
    b_lo = -math.inf if b.low is None else b.low
    if a_lo > b_lo:
        i_low, i_lo_inc = a.low, a.low_inclusive
    elif b_lo > a_lo:
        i_low, i_lo_inc = b.low, b.low_inclusive
    else:
        i_low, i_lo_inc = a.low, (a.low_inclusive and b.low_inclusive)

    # Compute intersection upper bound = min(a.high, b.high)
    a_hi = math.inf if a.high is None else a.high
    b_hi = math.inf if b.high is None else b.high
    if a_hi < b_hi:
        i_high, i_hi_inc = a.high, a.high_inclusive
    elif b_hi < a_hi:
        i_high, i_hi_inc = b.high, b.high_inclusive
    else:
        i_high, i_hi_inc = a.high, (a.high_inclusive and b.high_inclusive)

    lo_num = -math.inf if i_low is None else i_low
    hi_num = math.inf if i_high is None else i_high
    empty = lo_num > hi_num or (lo_num == hi_num and not (i_lo_inc and i_hi_inc))

    if empty:
        return {
            "outcome": "unsatisfiable",
            "intersection": "∅",
            "reason": f"{format_interval(a)} ∩ {format_interval(b)} = ∅ — mutually unsatisfiable constraints.",
        }

    inter_iv = NumericInterval(
        low=i_low, low_inclusive=i_lo_inc, high=i_high, high_inclusive=i_hi_inc,
        unit=a.unit, currency=a.currency or b.currency,
    )
    explanation = explain_overlap(a, b, inter_iv, subject=subject)
    return {
        "outcome": "overlapping_inconsistent",
        "intersection": format_interval(inter_iv),
        "explanation": explanation,
        "reason": f"{format_interval(a)} ∩ {format_interval(b)} = {format_interval(inter_iv)} — {explanation}",
    }
