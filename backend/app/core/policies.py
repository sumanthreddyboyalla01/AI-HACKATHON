"""Canonical dietary rules, allergen alias normalization, and city defaults."""

from enum import StrEnum


class DietType(StrEnum):
    """Standardized diet enum supported across APIs, eval tokens, and guardrails."""

    VEG = "veg"
    JAIN = "jain"
    EGGETARIAN = "eggetarian"
    NONVEG = "nonveg"


class VegType(StrEnum):
    """Raw dataset dish classification."""

    VEG = "veg"
    EGG = "egg"
    NONVEG = "nonveg"


CANONICAL_ALLERGENS: frozenset[str] = frozenset(
    {
        "dairy",
        "egg",
        "gluten",
        "peanut",
        "shellfish",
        "soy",
        "tree_nut",
        "fish",  # Supported for user safety warnings even though dataset lacks fish label!
        "sesame",
        "mustard",
    }
)

DATASET_ALLERGENS: frozenset[str] = frozenset(
    {"dairy", "egg", "gluten", "peanut", "shellfish", "soy", "tree_nut"}
)

ALLERGEN_ALIASES: dict[str, str] = {
    # dairy
    "dairy": "dairy",
    "milk": "dairy",
    "lactose": "dairy",
    "cheese": "dairy",
    "butter": "dairy",
    "cream": "dairy",
    "ghee": "dairy",
    "paneer": "dairy",
    "curd": "dairy",
    "yogurt": "dairy",
    "yoghurt": "dairy",
    "whey": "dairy",
    "casein": "dairy",
    # egg
    "egg": "egg",
    "eggs": "egg",
    "anda": "egg",
    "albumin": "egg",
    # gluten
    "gluten": "gluten",
    "wheat": "gluten",
    "maida": "gluten",
    "barley": "gluten",
    "rye": "gluten",
    "celiac": "gluten",
    "coeliac": "gluten",
    # peanut
    "peanut": "peanut",
    "peanuts": "peanut",
    "groundnut": "peanut",
    "groundnuts": "peanut",
    "moongfali": "peanut",
    "mungfali": "peanut",
    # shellfish
    "shellfish": "shellfish",
    "shell_fish": "shellfish",
    "prawn": "shellfish",
    "prawns": "shellfish",
    "shrimp": "shellfish",
    "crab": "shellfish",
    "lobster": "shellfish",
    "crustacean": "shellfish",
    "crustaceans": "shellfish",
    "mollusk": "shellfish",
    "mollusc": "shellfish",
    # soy
    "soy": "soy",
    "soya": "soy",
    "soybean": "soy",
    "soybeans": "soy",
    "soy_sauce": "soy",
    "tofu": "soy",
    "edamame": "soy",
    # tree_nut
    "tree_nut": "tree_nut",
    "tree_nuts": "tree_nut",
    "treenut": "tree_nut",
    "treenuts": "tree_nut",
    "nut": "tree_nut",
    "nuts": "tree_nut",
    "almond": "tree_nut",
    "almonds": "tree_nut",
    "badam": "tree_nut",
    "cashew": "tree_nut",
    "cashews": "tree_nut",
    "kaju": "tree_nut",
    "walnut": "tree_nut",
    "walnuts": "tree_nut",
    "pistachio": "tree_nut",
    "pistachios": "tree_nut",
    "pista": "tree_nut",
    "hazelnut": "tree_nut",
    "pecan": "tree_nut",
    # fish & extras
    "fish": "fish",
    "seafood": "shellfish",
    "sesame": "sesame",
    "til": "sesame",
    "mustard": "mustard",
    "sarson": "mustard",
}

# Canonical city names and dataset restaurant centroids (computed from twiggy_genie_v1 bounds)
SUPPORTED_CITY_CENTROIDS: dict[str, tuple[float, float]] = {
    "Bengaluru": (12.9716, 77.5946),
    "Chennai": (13.0827, 80.2707),
    "Delhi": (28.6139, 77.2090),
    "Hyderabad": (17.3850, 78.4867),
    "Mumbai": (19.0760, 72.8777),
    "Pune": (18.5204, 73.8567),
}

_CITY_LOOKUP: dict[str, str] = {
    "bengaluru": "Bengaluru",
    "bangalore": "Bengaluru",
    "chennai": "Chennai",
    "madras": "Chennai",
    "delhi": "Delhi",
    "new delhi": "Delhi",
    "hyderabad": "Hyderabad",
    "mumbai": "Mumbai",
    "bombay": "Mumbai",
    "pune": "Pune",
}


def normalize_city(raw_city: str) -> str:
    """Normalize a city name and reject empty/unsupported strings cleanly."""
    cleaned = " ".join(raw_city.strip().split())
    if not cleaned:
        raise ValueError("City cannot be empty.")
    canonical = _CITY_LOOKUP.get(cleaned.lower())
    if canonical is None:
        supported = ", ".join(sorted(SUPPORTED_CITY_CENTROIDS.keys()))
        raise ValueError(f"Unsupported city '{cleaned}'. Supported cities: {supported}.")
    return canonical


def normalize_allergens(raw_allergens: list[str] | tuple[str, ...] | set[str]) -> list[str]:
    """Normalize allergen aliases to deduplicated sorted canonical tokens."""
    normalized: set[str] = set()
    for item in raw_allergens:
        token = item.strip().lower().replace("-", "_").replace(" ", "_")
        # Collapse duplicate underscores
        while "__" in token:
            token = token.replace("__", "_")
        if not token:
            raise ValueError("Allergen entries cannot be empty strings.")
        canonical = ALLERGEN_ALIASES.get(token)
        if canonical is None:
            # Fail safely: preserve strict alphanumeric token only or reject?
            # Reject clearly unknown gibberish so typos don't silently fail protection!
            allowed = ", ".join(sorted(CANONICAL_ALLERGENS))
            raise ValueError(
                f"Unknown allergen '{item}'. Supported canonical allergens/aliases map to: "
                f"{allowed}."
            )
        normalized.add(canonical)
    return sorted(normalized)


def is_dish_diet_compatible(
    *,
    user_diet: DietType | str,
    dish_veg_type: VegType | str,
    dish_jain_friendly: bool,
) -> bool:
    """Strict deterministic dietary hierarchy: jain ⊂ veg ⊂ eggetarian ⊂ nonveg."""
    diet = DietType(user_diet)
    veg = VegType(dish_veg_type)
    if diet == DietType.JAIN:
        return veg == VegType.VEG and dish_jain_friendly is True
    if diet == DietType.VEG:
        return veg == VegType.VEG
    if diet == DietType.EGGETARIAN:
        return veg in (VegType.VEG, VegType.EGG)
    return True


def find_allergen_conflicts(
    *,
    user_allergens: list[str] | set[str],
    dish_allergens: list[str] | set[str],
) -> list[str]:
    """Return sorted allergen conflicts between user profile and dish."""
    u = {a.strip().lower() for a in user_allergens}
    d = {a.strip().lower() for a in dish_allergens}
    return sorted(u & d)
