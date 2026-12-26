"""Deterministic constraint extraction and strict explicit-confirmation detection.

Works both as a safety net alongside the LLM provider and as the fallback parser
when the LLM provider is unavailable or returns invalid output.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

KNOWN_CITIES: tuple[str, ...] = (
    "Bengaluru",
    "Mumbai",
    "Delhi",
    "Hyderabad",
    "Chennai",
    "Pune",
)

KNOWN_CUISINES: tuple[str, ...] = (
    "South Indian",
    "North Indian",
    "Chinese",
    "Biryani",
    "Street Food",
    "Healthy",
    "Desserts",
    "Seafood",
)

_ALLERGEN_PATTERNS: dict[str, tuple[str, ...]] = {
    "peanut": (r"\bpeanut(?:s)?\b", r"\bgroundnut(?:s)?\b"),
    "tree_nut": (r"\btree[\s_-]?nut(?:s)?\b", r"\bnut[\s_-]?free\b", r"\balmond(?:s)?\b"),
    "dairy": (r"\bdairy\b", r"\bmilk\b", r"\blactose\b"),
    "gluten": (r"\bgluten\b", r"\bwheat\b"),
    "soy": (r"\bsoy(?:a)?\b",),
    "egg": (r"\begg(?:s)?\b",),
    "shellfish": (r"\bshellfish\b", r"\bprawn(?:s)?\b", r"\bshrimp\b", r"\bcrab\b"),
}

_ALLERGEN_NEGATION_RE = re.compile(
    r"\b(?:no|without|avoid|allergic to|allergy to|free of|minus|-free)\b"
)

_BUDGET_RE = re.compile(
    r"(?:under|below|max|budget|within|less than|<=?)\s*(?:rs\.?|inr|₹)?\s*(\d{2,5})",
    re.IGNORECASE,
)
_RUPEE_RE = re.compile(r"(?:rs\.?|inr|₹)\s*(\d{2,5})", re.IGNORECASE)
_QTY_RE = re.compile(
    r"\b(?:order|want|get|give me|make it)\s+(\d{1,2})\b"
    r"|\b(\d{1,2})\s+(?:plates|bowls|biryanis|dosas|orders|items)\b",
    re.IGNORECASE,
)
_RESTAURANT_ID_RE = re.compile(r"\b(R\d{3})\b", re.IGNORECASE)
_DISH_ID_RE = re.compile(r"\b(D\d{4})\b", re.IGNORECASE)

_AMBIGUOUS_MESSAGES = frozenset(
    {
        "something nice",
        "anything",
        "surprise me",
        "make it two",
        "food",
        "hungry",
        "help",
        "order food",
        "same as last time",
    }
)

_EXPLICIT_CONFIRM_RE = re.compile(
    r"^\s*(?:yes[\s,]+)?(?:i\s+)?(?:confirm|place|submit)\s+"
    r"(?:the\s+|my\s+)?(?:high[\s-]?value\s+|large\s+)?(?:order|it)\b"
    r"|^\s*yes[\s,]+confirm\b"
    r"|^\s*confirm\s*$"
    r"|^\s*yes[\s,]+place\s+(?:the\s+)?(?:high[\s-]?value\s+|large\s+)?order\b",
    re.IGNORECASE,
)

_EXPLICIT_HIGH_VALUE_RE = re.compile(
    r"\b(?:high[\s-]?value|above\s*2000|over\s*2000|2,?000|large\s+order|yes[\s,]+i\s+confirm)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class ExtractedConstraints:
    city: str | None = None
    diet_type: str | None = None
    excluded_allergens: list[str] = field(default_factory=list)
    cuisine: str | None = None
    min_spice_level: int | None = None
    max_spice_level: int | None = None
    budget: int | None = None
    quantity: int | None = None
    restaurant_id: str | None = None
    dish_id: str | None = None
    is_ambiguous: bool = False
    explicit_confirm: bool = False
    explicit_high_value_confirm: bool = False
    search_query: str | None = None


def extract_constraints_from_text(message: str) -> ExtractedConstraints:
    """Extract customer constraints and strict confirmation intent deterministically."""
    text = (message or "").strip()
    lowered = text.lower()

    city: str | None = None
    for candidate in KNOWN_CITIES:
        if candidate.lower() in lowered:
            city = candidate
            break
    if city is None and "bangalore" in lowered:
        city = "Bengaluru"

    diet_type: str | None = None
    if re.search(r"\bjain\b", lowered):
        diet_type = "jain"
    elif re.search(r"\b(?:vegetarian|pure veg|veg only|\bveg\b)\b", lowered):
        diet_type = "veg"
    elif re.search(r"\bnon[\s-]?veg\b", lowered):
        diet_type = "nonveg"
    elif re.search(r"\beggetarian\b", lowered):
        diet_type = "egg"

    excluded_allergens: list[str] = []
    has_negation = bool(_ALLERGEN_NEGATION_RE.search(lowered))
    for allergen, patterns in _ALLERGEN_PATTERNS.items():
        token_re = rf"\b{re.escape(allergen.replace('_', '[- ]?'))}[\s-]?free\b"
        free_match = re.search(token_re, lowered)
        neg_match = has_negation and any(re.search(pat, lowered) for pat in patterns)
        if free_match or neg_match:
            excluded_allergens.append(allergen)
    # Explicit phrase like "allergic to X" already sets has_negation=True; double-check dedupe.
    excluded_allergens = sorted(set(excluded_allergens))

    cuisine: str | None = None
    for c_name in KNOWN_CUISINES:
        if c_name.lower() in lowered:
            cuisine = c_name
            break

    min_spice: int | None = None
    max_spice: int | None = None
    if re.search(r"\b(?:very spicy|extra spicy|super spicy)\b", lowered):
        min_spice = 4
    elif re.search(r"\bspicy\b", lowered):
        min_spice = 3
    elif re.search(r"\b(?:mild|not spicy|light|bland|less spicy)\b", lowered):
        max_spice = 2

    budget: int | None = None
    b_match = _BUDGET_RE.search(text) or _RUPEE_RE.search(text)
    if b_match:
        value = int(b_match.group(1))
        if value > 0:
            budget = value

    quantity: int | None = None
    q_match = _QTY_RE.search(text)
    if q_match:
        raw_qty = q_match.group(1) or q_match.group(2)
        if raw_qty:
            quantity = int(raw_qty)
    elif "for two" in lowered:
        quantity = 2

    r_match = _RESTAURANT_ID_RE.search(text)
    d_match = _DISH_ID_RE.search(text)

    explicit_confirm = bool(_EXPLICIT_CONFIRM_RE.search(text))
    explicit_high_value_confirm = explicit_confirm and bool(_EXPLICIT_HIGH_VALUE_RE.search(text))

    is_ambiguous = lowered in _AMBIGUOUS_MESSAGES

    search_query: str | None = None
    keywords = (
        "hyderabadi chicken biryani",
        "mysore masala dosa",
        "chocolate brownie",
        "veg hakka noodles",
        "veg dum biryani",
        "veg manchurian",
        "paneer biryani",
        "mutton biryani",
        "butter chicken",
        "chilli paneer",
        "chole bhature",
        "millet khichdi",
        "aloo paratha",
        "hakka noodles",
        "gulab jamun",
        "dal makhani",
        "kadai paneer",
        "quinoa salad",
        "masala dosa",
        "idli sambar",
        "prawn curry",
        "crab masala",
        "fried rice",
        "medu vada",
        "rava upma",
        "pani puri",
        "pav bhaji",
        "vada pav",
        "bhel puri",
        "manchurian",
        "rasmalai",
        "fish fry",
        "brownie",
        "biryani",
        "paratha",
        "noodles",
        "khichdi",
        "dabeli",
        "paneer",
        "tikka",
        "chole",
        "prawn",
        "salad",
        "curry",
        "dosa",
        "idli",
        "vada",
        "upma",
        "crab",
        "fish",
        "dal",
    )
    for keyword in keywords:
        if re.search(rf"\b{re.escape(keyword)}(?:s|es)?\b", lowered):
            search_query = keyword
            break

    return ExtractedConstraints(
        city=city,
        diet_type=diet_type,
        excluded_allergens=excluded_allergens,
        cuisine=cuisine,
        min_spice_level=min_spice,
        max_spice_level=max_spice,
        budget=budget,
        quantity=quantity,
        restaurant_id=r_match.group(1).upper() if r_match else None,
        dish_id=d_match.group(1).upper() if d_match else None,
        is_ambiguous=is_ambiguous,
        explicit_confirm=explicit_confirm,
        explicit_high_value_confirm=explicit_high_value_confirm,
        search_query=search_query,
    )
