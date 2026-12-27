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
_CONVERSATION_BUDGET_RE = re.compile(
    r"\b(?:across\s+(?:all|every)\s+(?:searches|orders|options|dishes)|"
    r"for\s+(?:all|every)\s+(?:searches|orders|options|dishes)|"
    r"(?:whole|entire|rest\s+of\s+(?:the|this))\s+conversation|"
    r"throughout\s+(?:the|this)\s+conversation|"
    r"always\s+(?:under|below|within)|"
    r"keep\s+(?:everything|all\s+(?:options|searches|dishes))\s+(?:under|below|within))\b",
    re.IGNORECASE,
)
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
        "make it two",
        "food",
        "hungry",
        "help",
        "order food",
        "order something for me",
        "order something",
        "same as last time",
    }
)

_ORDINAL_WORDS: dict[str, int] = {
    "first": 1,
    "1st": 1,
    "one": 1,
    "second": 2,
    "2nd": 2,
    "two": 2,
    "third": 3,
    "3rd": 3,
    "three": 3,
    "fourth": 4,
    "4th": 4,
    "four": 4,
    "fifth": 5,
    "5th": 5,
    "five": 5,
    "last": -1,
}

_BORED_OF_RE = re.compile(
    r"\b(?:bored of|tired of|sick of|no more|skip|exclude|not in the mood for|"
    r"don'?t want|dont want|hate)\s+([a-z][a-z\s-]{1,28})",
    re.IGNORECASE,
)

_NONVEG_MEAT_RE = re.compile(
    r"\b(?:chicken|mutton|lamb|beef|pork|fish|prawn|prawns|shrimp|crab|seafood|non[\s-]?veg)\b",
    re.IGNORECASE,
)

_DIET_BOREDOM_RE = re.compile(
    r"\b(?:bored of|tired of|sick of|done with|forget|not just|switch from|change from)\s+"
    r"(?:being\s+)?(?:vegetarian|veg|jain)\b",
    re.IGNORECASE,
)

_TOPIC_SWITCH_RE = re.compile(
    r"\b(?:actually|instead|forget that|never\s*mind|nevermind|change my mind|scratch that)\b",
    re.IGNORECASE,
)

_GROUP_ORDER_RE = re.compile(
    r"\b(?:group\s+(?:celebration\s+)?order|"
    r"birthday\s+party\s+order|"
    r"(?:order|send)\s+food\s+(?:for|to)\s+(?:my\s+)?(?:friends|family)|"
    r"different\s+cities|multiple\s+cities|"
    r"hosting\s+a\s+(?:birthday\s+)?party|"
    r"celebration\s+order)\b",
    re.IGNORECASE,
)

_CHEAPER_RE = re.compile(
    r"\b(?:cheaper|less expensive|more affordable|lower budget|lower price|budget[\s-]?friendly)\b",
    re.IGNORECASE,
)

_REJECT_LIST_RE = re.compile(
    r"\b(?:don'?t like these|dont like these|none of these|dislike these|"
    r"not these|something different|different options|other options|show me others|"
    r"something else|try again|more options)\b",
    re.IGNORECASE,
)

_SURPRISE_RE = re.compile(
    r"\b(?:surprise me|what would you recommend|recommend something|"
    r"i'?m starving|im starving|i'?m hungry|im hungry|what should i eat|"
    r"don'?t know what to eat|dont know what to eat)\b",
    re.IGNORECASE,
)

_COMPARE_RE = re.compile(r"\b(?:compare|difference between|vs\.?|versus)\b", re.IGNORECASE)

_MOOD_PATTERNS: tuple[tuple[str, str], ...] = (
    (
        "period",
        r"\b(?:period|periods|cramps?|menstrual|pms|period discomfort|time of the month)\b",
    ),
    (
        "gym",
        r"\b(?:gym|workout|post[\s-]?workout|fitness|high[\s-]?protein|"
        r"protein[\s-]?rich|protein|gains|bulking|cutting)\b",
    ),
    (
        "romantic",
        r"\b(?:romantic|romance|date[\s-]?night|date\s+dinner|date\s+with|"
        r"candle[\s-]?light|candlelight|anniversary\s+dinner|dinner\s+date|"
        r"couple\s+dinner|valentines?)\b",
    ),
    (
        "happy",
        r"\b(?:happy|celebrat\w*|promotion|birthday|anniversary|party|"
        r"good news|great day|special occasion|treat myself)\b",
    ),
    (
        "sad",
        r"\b(?:sad|down|upset|stressed|stress|anxious|bad day|"
        r"heartbroken|rough day|lonely|blue)\b",
    ),
    (
        "tired",
        r"\b(?:tired|exhausted|sleepy|low energy|drained|lazy|no energy|beat|long day)\b",
    ),
    (
        "adventurous",
        r"\b(?:adventurous|something new|new cuisine|new flavour|new flavor|"
        r"try something unique|exotic|unusual)\b",
    ),
    ("refreshing", r"\b(?:refreshing|cool|cooling|fresh|summer|light and fresh)\b"),
    ("crunchy", r"\b(?:crunchy|crispy|crisp|fried)\b"),
    ("light", r"\b(?:light|healthy|clean|low[\s-]?cal|salad|nutritious)\b"),
    ("sweet", r"\b(?:sweet|dessert|desserts|mithai|sugar|craving sweet|chocolate)\b"),
    ("comforting", r"\b(?:comfort|comforting|cozy|warm|heavy|filling|hearty)\b"),
    ("spicy", r"\b(?:spicy|fiery|hot|tangy|chatpata|masaledar)\b"),
    ("snack", r"\b(?:snack|snacks|chaat|street food|munchies|bite)\b"),
)

_SPICE_MODIFIER_RE = re.compile(
    r"\b(?:make\s+it|more|extra|very|super|less|not\s+too|not\s+very|"
    r"slightly|a\s+bit|little)\s+spicy\b|\bspicier\b|\bmilder\b",
    re.IGNORECASE,
)

_EXPLICIT_SWITCH_TO_NONVEG_RE = re.compile(
    r"\b(?:switch|change|move|flip|set|go)\s+(?:the\s+|mode\s+)?(?:to\s+)?non[\s-]?veg(?:etarian)?\b",
    re.IGNORECASE,
)
_EXPLICIT_SWITCH_TO_VEG_RE = re.compile(
    r"\b(?:switch|change|move|flip|set|go)\s+(?:the\s+|mode\s+)?(?:to\s+)?(?:pure\s+)?veg(?:etarian)?\b",
    re.IGNORECASE,
)

# Clearly vegetarian iconic dish names (used for Non-Veg -> Veg mode switch prompt).
_CLEARLY_VEG_DISH_RE = re.compile(
    r"\b(?:paneer\s+butter\s+masala|kadai\s+paneer|chilli\s+paneer|palak\s+paneer|"
    r"paneer\s+tikka|paneer\s+biryani|veg\s+dum\s+biryani|veg\s+biryani|vegetarian\s+biryani|"
    r"veg\s+manchurian|veg\s+hakka\s+noodles|dal\s+makhani|dal\s+tadka|chole\s+bhature|"
    r"aloo\s+paratha|masala\s+dosa|mysore\s+masala\s+dosa|idli\s+sambar|medu\s+vada|"
    r"rava\s+upma|millet\s+khichdi|quinoa\s+salad|pav\s+bhaji|vada\s+pav|pani\s+puri|"
    r"bhel\s+puri|dabeli|gulab\s+jamun|rasmalai|fruit\s+custard|sprouts\s+chaat|"
    r"peanut\s+chikki|paneer)\b",
    re.IGNORECASE,
)

_CUISINE_ALIASES: tuple[tuple[str, str], ...] = (
    ("South Indian", r"\bsouth[\s-]?indian\b"),
    ("North Indian", r"\bnorth[\s-]?indian\b"),
    ("Chinese", r"\b(?:chinese|indo[\s-]?chinese|hakka|noodles|manchurian)\b"),
    ("Biryani", r"\bbiryani(?:s)?\b"),
    ("Street Food", r"\b(?:street[\s-]?food|chaat)\b"),
    ("Healthy", r"\b(?:healthy|light|diet food|low[\s-]?cal|nutritious)\b"),
    ("Desserts", r"\b(?:dessert|desserts|sweet|sweets|mithai)\b"),
    ("Seafood", r"\b(?:seafood|coastal)\b"),
)

_ALLERGEN_CANONICAL: dict[str, str] = {
    "peanut": "peanut",
    "peanuts": "peanut",
    "groundnut": "peanut",
    "groundnuts": "peanut",
    "tree nut": "tree_nut",
    "tree nuts": "tree_nut",
    "tree_nut": "tree_nut",
    "almond": "tree_nut",
    "almonds": "tree_nut",
    "dairy": "dairy",
    "milk": "dairy",
    "lactose": "dairy",
    "gluten": "gluten",
    "wheat": "gluten",
    "soy": "soy",
    "soya": "soy",
    "egg": "egg",
    "eggs": "egg",
    "shellfish": "shellfish",
    "prawn": "shellfish",
    "prawns": "shellfish",
    "shrimp": "shellfish",
    "crab": "shellfish",
}

_YES_CONFIRM_RE = re.compile(
    r"^\s*(?:yes|yeah|yep|sure|okay|ok|go ahead|please do|change it|switch it|switch)\b",
    re.IGNORECASE,
)
_NO_DECLINE_RE = re.compile(
    r"^\s*(?:no|nope|nah|not now|no thanks|keep it|keep my|don'?t change|dont change|stay|"
    r"keep veg|keep non[\s-]?veg|never\s*mind|i meant something else)\b",
    re.IGNORECASE,
)
_MEANT_ELSE_RE = re.compile(
    r"\b(?:i meant something else|something else|never\s*mind)\b", re.IGNORECASE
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


def canonicalize_allergens(items: list[str] | tuple[str, ...]) -> list[str]:
    """Map singular/plural allergen variants (e.g. 'peanuts') to canonical backend keys."""
    out: set[str] = set()
    for raw in items:
        cleaned = str(raw).strip().lower()
        if not cleaned:
            continue
        out.add(_ALLERGEN_CANONICAL.get(cleaned, cleaned))
    return sorted(out)


def _extract_referenced_indices(lowered: str) -> list[int]:
    """Detect ordinal references like 'the second one' or 'first and third dishes'."""
    if not re.search(
        r"\b(?:one|dish|dishes|item|items|option|options|compare|pick|want|like|about|that)\b",
        lowered,
    ):
        return []
    # Avoid treating quantity expressions like "two biryanis" or "for two" as ordinals.
    if re.search(r"\bfor two\b", lowered):
        return []
    found: list[int] = []
    # Strong ordinal patterns (1st/first/2nd/second/...)
    strong_pattern = re.compile(
        r"\b(first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th|last)\b"
        r"|(?:option|item|dish|number|#)\s*([1-5])\b",
        re.IGNORECASE,
    )
    for m in strong_pattern.finditer(lowered):
        token = (m.group(1) or m.group(2) or "").lower()
        idx = int(token) if token.isdigit() else _ORDINAL_WORDS.get(token)
        if idx is not None and idx not in found:
            found.append(idx)
    return found


@dataclass(frozen=True)
class ExtractedConstraints:
    city: str | None = None
    diet_type: str | None = None
    excluded_allergens: list[str] = field(default_factory=list)
    cuisine: str | None = None
    min_spice_level: int | None = None
    max_spice_level: int | None = None
    budget: int | None = None
    budget_scope: str | None = None
    quantity: int | None = None
    restaurant_id: str | None = None
    dish_id: str | None = None
    is_ambiguous: bool = False
    explicit_confirm: bool = False
    explicit_high_value_confirm: bool = False
    search_query: str | None = None
    # Advanced conversational signals
    mood: str | None = None
    referenced_indices: list[int] = field(default_factory=list)
    avoid_keywords: list[str] = field(default_factory=list)
    explicit_diet_relax: bool = False
    topic_switch: bool = False
    wants_cheaper: bool = False
    rejects_previous: bool = False
    wants_surprise: bool = False
    wants_compare: bool = False
    is_yes: bool = False
    is_no: bool = False
    requested_unmatched_dish: str | None = None
    explicit_mode_switch: str | None = None
    requested_dish_diet: str | None = None
    meant_something_else: bool = False
    requested_category: str | None = None
    is_spice_modifier: bool = False
    wants_group_order: bool = False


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
    for c_name, c_pat in _CUISINE_ALIASES:
        if re.search(c_pat, lowered):
            cuisine = c_name
            break

    mood: str | None = None
    for mood_name, mood_pat in _MOOD_PATTERNS:
        if re.search(mood_pat, lowered):
            mood = mood_name
            break
    is_spice_modifier = bool(_SPICE_MODIFIER_RE.search(lowered))
    # Do not treat pure spice modifiers ("make it spicy", "less spicy") as a new mood switch.
    if is_spice_modifier and mood == "spicy":
        mood = None

    # Explicit diet relaxation ONLY when the USER asks for a meat/non-veg dish or expresses
    # wanting to move away from veg/jain — never inferred from "biryani" alone or LLM drift.
    explicit_diet_relax = False
    if _DIET_BOREDOM_RE.search(lowered):
        explicit_diet_relax = True
    elif diet_type is None and _NONVEG_MEAT_RE.search(lowered):
        # Avoid treating "no chicken" / "without fish" / "allergic to prawns" as wanting meat!
        meat_match = _NONVEG_MEAT_RE.search(lowered)
        if meat_match:
            prefix = lowered[max(0, meat_match.start() - 18) : meat_match.start()]
            if not re.search(r"\b(?:no|without|avoid|free of|allergic to)\s*$", prefix):
                explicit_diet_relax = True
                diet_type = "nonveg"

    # Extract explicit "bored of <X>" / "no more <X>" dish exclusions (avoiding allergens/diets).
    avoid_keywords: list[str] = []
    for bm in _BORED_OF_RE.finditer(lowered):
        phrase = re.sub(r"[.!?]+$", "", bm.group(1)).strip()
        first_words = phrase.split()
        if not first_words:
            continue
        candidate_kw = " ".join(first_words[:2]) if len(first_words) >= 2 else first_words[0]
        for kw in ("dosa", "idli", "vada", "upma", "biryani", "paneer", "paratha", "chole", "dal",
                   "noodles", "manchurian", "prawn", "crab", "fish", "chicken", "mutton", "chaat",
                   "samosa", "gulab jamun", "rasmalai", "salad", "khichdi"):
            if kw in phrase and kw not in avoid_keywords:
                avoid_keywords.append(kw)
        if not avoid_keywords and candidate_kw in ("pizza", "burger", "pasta", "rice"):
            avoid_keywords.append(candidate_kw)

    # Detect explicit requests for foods absent from our dataset (e.g. pizza, burger, sushi).
    requested_unmatched_dish: str | None = None
    unmatched_match = re.search(
        r"\b(pizza|burger|sushi|tacos?|pasta|sandwich|momos?|shawarma|kebab|ramen)\b",
        lowered,
    )
    if unmatched_match:
        requested_unmatched_dish = unmatched_match.group(1).lower()

    topic_switch = bool(_TOPIC_SWITCH_RE.search(lowered))
    wants_cheaper = bool(_CHEAPER_RE.search(lowered))
    rejects_previous = bool(_REJECT_LIST_RE.search(lowered))
    wants_surprise = bool(_SURPRISE_RE.search(lowered))
    wants_compare = bool(_COMPARE_RE.search(lowered))
    referenced_indices = _extract_referenced_indices(lowered)
    is_yes = bool(_YES_CONFIRM_RE.search(lowered))
    is_no = bool(_NO_DECLINE_RE.search(lowered))
    meant_something_else = bool(_MEANT_ELSE_RE.search(lowered))

    explicit_mode_switch: str | None = None
    if _EXPLICIT_SWITCH_TO_NONVEG_RE.search(lowered):
        explicit_mode_switch = "nonveg"
    elif _EXPLICIT_SWITCH_TO_VEG_RE.search(lowered):
        explicit_mode_switch = "veg"

    requested_dish_diet: str | None = None
    if explicit_diet_relax and diet_type == "nonveg":
        requested_dish_diet = "nonveg"
    elif (
        (diet_type in ("veg", "jain") or _CLEARLY_VEG_DISH_RE.search(lowered))
        and not _NONVEG_MEAT_RE.search(lowered)
    ):
        requested_dish_diet = "veg"

    min_spice: int | None = None
    max_spice: int | None = None
    if re.search(r"\b(?:very spicy|extra spicy|super spicy)\b", lowered):
        min_spice = 4
    elif re.search(r"\b(?:not too spicy|not very spicy|less spicy|mild|light|bland)\b", lowered):
        max_spice = 2
    elif re.search(r"\bspicy\b", lowered):
        min_spice = 3

    budget: int | None = None
    budget_scope: str | None = None
    b_match = _BUDGET_RE.search(text) or _RUPEE_RE.search(text)
    if b_match:
        value = int(b_match.group(1))
        if value > 0:
            budget = value
            budget_scope = (
                "conversation" if _CONVERSATION_BUDGET_RE.search(lowered) else "search"
            )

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
    requested_category: str | None = None
    if re.search(r"\bbreakfast\b", lowered):
        requested_category = "breakfast"
    elif re.search(r"\bchocolate\s+(?:desserts?|sweets?)\b", lowered):
        requested_category = "desserts"
        search_query = "chocolate"
    elif re.search(r"\bdesserts?\b", lowered):
        match = re.search(r"\bdesserts?\b", lowered)
        prefix = lowered[max(0, match.start() - 12) : match.start()] if match else ""
        if not re.search(r"\b(?:no|without|not|avoid|skip)\s+$", prefix):
            requested_category = "desserts"
    elif re.search(r"\b(?:sweets?|mithai)\b", lowered):
        match = re.search(r"\b(?:sweets?|mithai)\b", lowered)
        prefix = lowered[max(0, match.start() - 12) : match.start()] if match else ""
        if not re.search(r"\b(?:no|without|not|avoid|skip)\s+$", prefix):
            requested_category = "sweets"

    keywords = (
        "hyderabadi chicken biryani",
        "mysore masala dosa",
        "chocolate brownie",
        "veg hakka noodles",
        "veg dum biryani",
        "vegetable biryani",
        "vegetarian biryani",
        "veg biryani",
        "veg manchurian",
        "paneer biryani",
        "paneer butter masala",
        "paneer tikka",
        "chicken biryani",
        "mutton biryani",
        "egg biryani",
        "chicken tikka",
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
        "fish curry",
        "chicken curry",
        "mutton curry",
        "egg curry",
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
        "chocolate",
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
    if search_query is None:
        for keyword in keywords:
            if keyword in avoid_keywords:
                continue
            if re.search(rf"\b{re.escape(keyword)}(?:s|es)?\b", lowered):
                # Map explicit veg biryani synonyms to "biryani" so DB LIKE matches
                # real veg biryani names ("Veg Dum Biryani", "Paneer Biryani") with diet=veg.
                if keyword in ("vegetable biryani", "vegetarian biryani", "veg biryani"):
                    search_query = "biryani"
                    diet_type = diet_type or "veg"
                    requested_dish_diet = "veg"
                else:
                    search_query = keyword
                break

    if (
        search_query is None
        and requested_category is None
        and requested_unmatched_dish
        and requested_unmatched_dish not in avoid_keywords
    ):
        search_query = requested_unmatched_dish

    if _DIET_BOREDOM_RE.search(lowered) and search_query in ("vegetarian", "veg"):
        search_query = None

    return ExtractedConstraints(
        city=city,
        diet_type=diet_type,
        excluded_allergens=canonicalize_allergens(excluded_allergens),
        cuisine=cuisine,
        min_spice_level=min_spice,
        max_spice_level=max_spice,
        budget=budget,
        budget_scope=budget_scope,
        quantity=quantity,
        restaurant_id=r_match.group(1).upper() if r_match else None,
        dish_id=d_match.group(1).upper() if d_match else None,
        is_ambiguous=is_ambiguous,
        explicit_confirm=explicit_confirm,
        explicit_high_value_confirm=explicit_high_value_confirm,
        search_query=search_query,
        mood=mood,
        referenced_indices=referenced_indices,
        avoid_keywords=avoid_keywords,
        explicit_diet_relax=explicit_diet_relax,
        topic_switch=topic_switch,
        wants_cheaper=wants_cheaper,
        rejects_previous=rejects_previous,
        wants_surprise=wants_surprise,
        wants_compare=wants_compare,
        is_yes=is_yes,
        is_no=is_no,
        requested_unmatched_dish=requested_unmatched_dish,
        explicit_mode_switch=explicit_mode_switch,
        requested_dish_diet=requested_dish_diet,
        meant_something_else=meant_something_else,
        requested_category=requested_category,
        is_spice_modifier=is_spice_modifier,
        wants_group_order=bool(_GROUP_ORDER_RE.search(lowered)),
    )
