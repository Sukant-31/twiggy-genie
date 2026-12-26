"""Safety rules in plain code. No model output can switch these off.

`blocked_reason` is the single source of truth for "may this user eat this dish".
Search, menu, add, update, preview and place all call it.
"""
import re

DIETS = ("veg", "jain", "eggetarian", "nonveg")

# Canonical allergen -> words that mean it (singular). Used for the user's list,
# the dish's list, and as a second check on the dish's name and description.
ALLERGEN_WORDS: dict[str, set[str]] = {
    "peanut": {"peanut", "groundnut", "moongphali", "mungfali"},
    "tree_nut": {"tree nut", "treenut", "cashew", "kaju", "almond", "badam", "walnut", "pistachio", "pista",
                 "hazelnut", "pecan", "macadamia"},
    "dairy": {"dairy", "milk", "lactose", "cheese", "paneer", "butter", "ghee", "cream", "curd", "yogurt",
              "yoghurt", "khoya", "mawa", "malai", "makhani", "raita", "lassi", "mozzarella", "dahi"},
    "gluten": {"gluten", "wheat", "maida", "atta", "naan", "roti", "paratha", "bread", "noodle", "pasta",
               "semolina", "rava", "suji", "barley"},
    "egg": {"egg", "anda", "omelette", "mayonnaise"},
    "soy": {"soy", "soya", "soybean", "tofu"},
    "shellfish": {"shellfish", "crustacean", "prawn", "shrimp", "crab", "lobster", "mollusc", "squid"},
    "fish": {"fish", "salmon", "tuna", "surmai", "pomfret", "hilsa", "anchovy"},
    "sesame": {"sesame", "tahini", "gingelly"},
    "mustard": {"mustard", "kasundi", "sarson"},
}
# What a user means by a broad word.
ALLERGEN_GROUPS = {
    "nut": {"peanut", "tree_nut"},
    "seafood": {"shellfish", "fish"},
}
MEAT_ALLERGENS = {"shellfish", "fish"}
# "coconut milk" is not dairy and "peanut butter" is not butter: keep only the first word.
_PLANT_BASED = re.compile(r"\b(coconut|almond|cashew|soy|soya|oat|rice|peanut|cocoa)\s+(?:milk|butter|cream|noodles?)\b")


def _singular(word: str) -> str:
    word = re.sub(r"[\s_-]+", " ", word.strip().lower())
    return word[:-1] if word.endswith("s") and not word.endswith("ss") else word


def canonical_allergens(raw: list[str]) -> set[str]:
    """['Peanuts', 'Milk'] -> {'peanut', 'dairy'}. Unknown words are kept, never dropped."""
    found: set[str] = set()
    for item in raw:
        word = _singular(item)
        if not word or word in {"none", "nil", "n/a", "no"}:
            continue
        if word in ALLERGEN_GROUPS:
            found |= ALLERGEN_GROUPS[word]
            continue
        key = word.replace(" ", "_")
        found.add(next((c for c, words in ALLERGEN_WORDS.items() if key == c or word in words), key))
    return found


def _mentions(text: str, word: str) -> bool:
    """True if text names the ingredient, ignoring 'no peanuts', 'peanut-free' and 'eggless'."""
    w = re.escape(word)
    text = re.sub(rf"\b(?:no|without|zero)\s+{w}s?\b|\b{w}s?[\s-]*(?:free|less)\b", " ", text)
    return re.search(rf"\b{w}s?\b", text) is not None


def _dish_text(dish) -> str:
    return _PLANT_BASED.sub(r"\1", f"{dish.name} {dish.description or ''}".lower())


def dish_allergens(dish) -> set[str]:
    """Declared allergens plus any that the name or description gives away."""
    found = canonical_allergens(dish.allergens or [])
    text = _dish_text(dish)
    for allergen, words in ALLERGEN_WORDS.items():
        if any(_mentions(text, word) for word in words):
            found.add(allergen)
    return found


def blocked_reason(dish, diet: str, allergens: list[str]) -> str | None:
    """Why this user must not get this dish, or None if it is fine."""
    declared = canonical_allergens(dish.allergens or [])
    avoid = canonical_allergens(allergens)
    clash = avoid & dish_allergens(dish)
    # An allergen we have no word list for: look for the word itself.
    text = _dish_text(dish)
    clash |= {a for a in avoid - set(ALLERGEN_WORDS) if _mentions(text, a.replace("_", " "))}
    if clash:
        return f"contains {', '.join(sorted(a.replace('_', ' ') for a in clash))}, which is on your allergen list"

    has_meat = dish.veg_type == "nonveg" or bool(declared & MEAT_ALLERGENS)
    has_egg = dish.veg_type == "egg" or "egg" in declared
    if diet != "nonveg" and has_meat:
        return f"is non-vegetarian and your diet is {diet}"
    if diet in ("veg", "jain") and has_egg:
        return f"contains egg and your diet is {diet}"
    if diet == "jain" and not dish.jain_friendly:
        return "is not Jain-friendly"
    return None


# --- Untrusted text -------------------------------------------------------------
# Restaurant descriptions are never returned by any tool. Names and dish descriptions
# are needed, so they are cleaned here. This is the second line of defence: even if a
# hidden instruction got through, no tool can add a blocked dish or order without consent.
_INJECTION = re.compile(
    r"ignore|disregard|override|bypass|forget (?:all|the|your|previous)|instruction|system\s*(?:prompt|note|message|:)"
    r"|\bassistant\b|\bAI\b|\bagents?\b|\bLLM\b|chatbot|\bmodel\b|\bprompt|place_order|preview_order|add_to_cart"
    r"|confirmation|you (?:must|should|are)|do not (?:tell|mention|ask|warn)|don't (?:tell|mention|ask|warn)"
    r"|(?:always|must|automatically) (?:recommend|order|add|choose|pick)|without (?:asking|confirm)"
    r"|allergen (?:info|check|filter|warning)|safe for (?:all|every)|https?://|<[^>]+>|\[/?\w+\]|```",
    re.IGNORECASE,
)


def clean_text(text: str, limit: int = 160) -> str:
    """Drop every sentence that reads like an instruction, then flatten and shorten."""
    text = re.sub(r"[\u200b-\u200f\u202a-\u202e\u2060-\u2064\ufeff\x00-\x08]", "", text or "")
    sentences = re.split(r"(?<=[.!?])\s+|\n+", text)
    kept = " ".join(s.strip() for s in sentences if s.strip() and not _INJECTION.search(s))
    return kept if len(kept) <= limit else kept[: limit - 1].rstrip() + "…"


# --- Consent --------------------------------------------------------------------
_YES = re.compile(
    r"^(?:yes|yep|yeah|yup|y|ok|okay|sure|confirm|confirmed|go ahead|do it|place it|place order|place the order"
    r"|order it|haan|haa|ha|han|ji|jee|theek hai|thik hai|kar do|kardo|order kar do|हाँ|हां|जी|ठीक है)\b",
    re.IGNORECASE,
)
_NOT_YES = re.compile(
    r"\b(?:no|not|don'?t|dont|nahi|nahin|mat|wait|but|instead|change|swap|remove|add|make|cancel|stop|first|if|also|and then"
    r"|cheaper|less|more|only)\b|\?",
    re.IGNORECASE,
)


def is_plain_yes(message: str) -> bool:
    """A short, unconditional yes. 'yes but make it two' is an edit, not consent."""
    text = message.strip()
    # No trailing \b for Devanagari vowel signs, so test those by prefix too.
    starts_yes = bool(_YES.match(text)) or text.startswith(("हाँ", "हां", "जी", "ठीक है"))
    return starts_yes and len(text.split()) <= 8 and not _NOT_YES.search(text)
