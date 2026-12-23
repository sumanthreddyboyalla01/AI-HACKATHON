"""Deterministic constraint extraction & merging (English + Hinglish).

Preserves unchanged constraints across turns and NEVER loosens profile-level diet/allergens.
"""

import re
from typing import Any

from app.core.policies import ALLERGEN_ALIASES

_HINGLISH_MARKERS = re.compile(
    r"\b(chahiye|karo|kar do|hata do|nahi|mat|haan|theek|bhai|kuch|andar|teekha|kam|sasta|do|mera|"
    r"bina|pyaaz|lahsun|mangwa|aur|plate|jagah|lagao|bilkul|thoda|rakhna|karna|dikhao|mein)\b",
    re.I,
)

_BROWSE_ONLY_PATTERNS = re.compile(
    r"\b(what (?:options|dishes|restaurants)|show me|list|browse|recommend|suggest|dikhao|"
    r"kya milega|kya hai|options batao|compare)\b",
    re.I,
)

_EXPLICIT_ORDER_PATTERNS = re.compile(
    r"\b(order|get me|i want|i'?d like|please|for two|for \d+|mangwa|lagao|de do|"
    r"chahiye|add to cart|preview|checkout|kar do|plate)\b",
    re.I,
)

_NUMBER_WORDS: dict[str, int] = {
    "one": 1,
    "ek": 1,
    "two": 2,
    "do": 2,
    "three": 3,
    "teen": 3,
    "four": 4,
    "char": 4,
    "five": 5,
    "paanch": 5,
    "ten": 10,
    "das": 10,
}

_CUISINE_KEYWORDS: dict[str, str] = {
    "south indian": "South Indian",
    "north indian": "North Indian",
    "chinese": "Chinese",
    "biryani": "Biryani",
    "street food": "Street Food",
    "chaat": "Street Food",
    "healthy": "Healthy",
    "salad": "Healthy",
    "dessert": "Desserts",
    "desserts": "Desserts",
    "sweet": "Desserts",
    "seafood": "Seafood",
}

_MEAL_SLOTS = ("breakfast", "lunch", "dinner", "snack", "snacks")


def detect_language_hint(text: str) -> str:
    return "hinglish" if _HINGLISH_MARKERS.search(text) else "en"


def classify_request_mode(text: str) -> str:
    """Distinguish browse, track, cancel, edit, and explicit order requests (TG-11 / Phase 8B)."""
    low = text.lower().strip()
    if re.search(r"\b(cancel (?:my |the )?order|order cancel)\b", low):
        return "cancel"
    if re.search(
        r"\b(where is my order|track (?:my |the )?order|order status|status kya hai|"
        r"kahan tak pahucha|mera order kaha)\b",
        low,
    ):
        return "track"
    # Negated ordering/cart instructions MUST stay read-only browse!
    if re.search(
        r"\b(do not order|don'?t order|not ordering|abhi order mat|order mat karo|"
        r"order mat karna|don'?t place|do not place|do not add|don'?t add|"
        r"just browsing|sirf dikhao)\b",
        low,
    ):
        return "browse"
    if re.search(
        r"\b(order|mangwa|lagao|add|put|preview|checkout|make it|update|remove|delete|"
        r"swap|replace|clear|change|increase|decrease|yes|haan|confirm|place)\b",
        low,
    ):
        return "order"
    if _BROWSE_ONLY_PATTERNS.search(low) and not re.search(r"\b(add|preview|order)\b", low):
        return "browse"
    if _EXPLICIT_ORDER_PATTERNS.search(low):
        return "order"
    return "browse"


def extract_turn_constraints(text: str) -> dict[str, Any]:
    """Extract structured constraints from a single user message without losing safety."""
    low = text.lower().strip()
    out: dict[str, Any] = {}

    # Budget / max price: "under 300", "under ₹300", "300 ke andar", "below 250"
    m_budget = re.search(
        r"(?:under|below|within|less than|max(?:imum)?)\s*₹?\s*(\d{2,5})"
        r"|₹?\s*(\d{2,5})\s*(?:ke andar|rupees? ke andar|se kam)",
        low,
    )
    if m_budget:
        val = int(m_budget.group(1) or m_budget.group(2))
        if val > 0:
            out["max_price_inr"] = val

    # Max ETA: "in 30 minutes", "within 25 mins", "30 min mein"
    m_eta = re.search(r"(\d{1,3})\s*(?:min(?:ute)?s?)(?:\s+mein)?\b", low)
    if m_eta:
        out["max_eta_minutes"] = int(m_eta.group(1))

    # Spice level preferences (English + Hinglish; negation ALWAYS checked before positive!)
    if re.search(
        r"\b(less spicy|mild|not spicy|non[- ]?spicy|bilkul spicy nahi|spicy nahi|"
        r"zyada teekha nahi|teekha nahi|kam spicy|kam teekha|mirch kam|thoda kam|light)\b",
        low,
    ):
        out["max_spice_level"] = 2
        out.pop("min_spice_level", None)
    elif re.search(r"\b(spicy|teekha|hot|masaledar)\b", low):
        out["min_spice_level"] = 3

    # Dietary narrowing keywords (NEVER loosens profile diet; avoid non-jain / non-veg!)
    if re.search(
        r"(?<!non[- ])\b(?:pure\s+)?jain\b|\b(?:bina pyaaz|no onion|no garlic|onion[- ]?free|"
        r"garlic[- ]?free)\b",
        low,
    ):
        out["requested_diet"] = "jain"
    elif re.search(
        r"\b(?:eggetarian|egg[- ]only|egg diet|veg and egg)\b",
        low,
    ):
        out["requested_diet"] = "eggetarian"
    elif re.search(
        r"\b(?:vegetarian|pure veg|shuddh veg|shakahari|veg only|only veg|veg diet|"
        r"no meat|without meat|meat nahi|no chicken|without chicken|"
        r"no non[- ]?veg|non[- ]?veg nahi)\b",
        low,
    ):
        out["requested_diet"] = "veg"

    # Negated allergen exclusions (English + Hinglish + compound lists + "-free" / " free")
    allergens: set[str] = set()
    clause_patterns = (
        r"\b(?:no|without|exclude|avoid|bina|"
        r"do not (?:add|include)|don'?t (?:add|include))\s+([^.,;!?]+)",
        r"\ballergic\s+to\s+([^.,;!?]+)",
        r"\b([^.,;!?]+?)\s+(?:se\s+)?allerg(?:y|ic)\b",
        r"\b([^.,;!?]+?)\s+(?:bilkul\s+)?(?:nahi|nahin|mat|free|hata do|avoid)\b",
    )
    matched_clauses: list[str] = []
    for cpat in clause_patterns:
        for m in re.finditer(cpat, low):
            matched_clauses.append(m.group(1))
    if re.search(r"\beggless\b", low):
        allergens.add("egg")
    for alias, canonical in ALLERGEN_ALIASES.items():
        alias_term = re.escape(alias.replace("_", " "))
        alias_pat = rf"\b{alias_term}\b"
        if any(re.search(alias_pat, cl) for cl in matched_clauses) or re.search(
            rf"\b{alias_term}[- ]free\b", low
        ):
            allergens.add(canonical)
    if allergens:
        out["extra_allergens"] = sorted(allergens)

    # Substitution & budget-preservation hints (English + Hinglish)
    if re.search(r"\b(ki jagah|instead of|swap|replace)\b", low):
        out["substitution_requested"] = True
    if re.search(r"\b(budget same|same budget|keep budget|budget wahi)\b", low):
        out["keep_budget"] = True

    # Cuisine hints
    for kw, canonical in _CUISINE_KEYWORDS.items():
        if kw in low:
            out["cuisine"] = canonical
            break

    # Meal context
    for slot in _MEAL_SLOTS:
        if re.search(rf"\b{slot}\b", low):
            out["meal_context"] = slot
            break

    # Quantity intent ("make it two", "do kar do", "do plate kar do", "for two")
    m_qty = re.search(
        r"\b(?:make it|for|order|want|need)\s+(\d{1,2}|one|two|three|four|five|ten)\b"
        r"|\b(\d{1,2}|ek|do|teen|char|paanch|das)\s+(?:plates?|pieces?|biryanis?|kar do|karo)\b",
        low,
    )
    if m_qty:
        tok = m_qty.group(1) or m_qty.group(2)
        if tok.isdigit():
            out["quantity_hint"] = int(tok)
        elif tok in _NUMBER_WORDS:
            out["quantity_hint"] = _NUMBER_WORDS[tok]

    return out


def merge_constraints(existing: dict[str, Any], updates: dict[str, Any]) -> dict[str, Any]:
    """Merge new turn constraints into persisted conversation constraints without dropping old."""
    merged = dict(existing or {})
    for key, val in updates.items():
        if key == "extra_allergens":
            prev = set(merged.get("extra_allergens") or [])
            merged["extra_allergens"] = sorted(prev | set(val))
        else:
            merged[key] = val
    return merged
