"""The safety rules. This is ordinary code with no AI in it.

Every path into a cart or an order calls check_dish(): the website, the REST API, the MCP tools and Genie.
A language model can be talked into things. An if statement cannot.
"""

from dataclasses import dataclass
from functools import lru_cache

DIETS = ("veg", "jain", "eggetarian", "nonveg")
DIET_LABELS = {"veg": "vegetarian", "jain": "Jain", "eggetarian": "eggetarian", "nonveg": "non vegetarian"}

# The seven allergens in the dataset, plus fish, which the dataset does not label.
ALLERGENS = ("dairy", "egg", "gluten", "peanut", "shellfish", "soy", "tree_nut", "fish")

# What people write, and what it means.
ALLERGEN_WORDS: dict[str, tuple[str, ...]] = {
    "dairy": ("dairy",), "milk": ("dairy",), "lactose": ("dairy",), "cheese": ("dairy",), "butter": ("dairy",),
    "ghee": ("dairy",), "curd": ("dairy",), "dahi": ("dairy",), "cream": ("dairy",), "doodh": ("dairy",),
    "malai": ("dairy",), "yogurt": ("dairy",), "yoghurt": ("dairy",), "paneer": ("dairy",), "makhan": ("dairy",), "makkhan": ("dairy",),
    "khoya": ("dairy",), "mawa": ("dairy",), "whey": ("dairy",), "casein": ("dairy",),
    "egg": ("egg",), "eggs": ("egg",), "anda": ("egg",), "ande": ("egg",),
    "gluten": ("gluten",), "wheat": ("gluten",), "maida": ("gluten",), "atta": ("gluten",), "gehun": ("gluten",),
    "celiac": ("gluten",), "coeliac": ("gluten",), "barley": ("gluten",), "rye": ("gluten",), "semolina": ("gluten",), "sooji": ("gluten",), "suji": ("gluten",),
    "peanut": ("peanut",), "peanuts": ("peanut",), "groundnut": ("peanut",), "groundnuts": ("peanut",),
    "singdana": ("peanut",), "shengdana": ("peanut",), "moongphali": ("peanut",), "mungfali": ("peanut",), "moongfali": ("peanut",), "mungphali": ("peanut",),
    "shellfish": ("shellfish",), "prawn": ("shellfish",), "prawns": ("shellfish",), "shrimp": ("shellfish",),
    "shrimps": ("shellfish",), "crab": ("shellfish",), "crabs": ("shellfish",), "lobster": ("shellfish",), "jhinga": ("shellfish",),
    "squid": ("shellfish",), "oyster": ("shellfish",), "oysters": ("shellfish",), "clams": ("shellfish",), "mussels": ("shellfish",),
    "soy": ("soy",), "soya": ("soy",), "soybean": ("soy",), "soybeans": ("soy",), "tofu": ("soy",),
    "tree_nut": ("tree_nut",), "tree_nuts": ("tree_nut",), "treenut": ("tree_nut",), "treenuts": ("tree_nut",),
    "cashew": ("tree_nut",), "cashews": ("tree_nut",), "kaju": ("tree_nut",), "almond": ("tree_nut",),
    "almonds": ("tree_nut",), "badam": ("tree_nut",), "pista": ("tree_nut",), "pistachio": ("tree_nut",),
    "pistachios": ("tree_nut",), "walnut": ("tree_nut",), "walnuts": ("tree_nut",), "akhrot": ("tree_nut",),
    "hazelnut": ("tree_nut",), "hazelnuts": ("tree_nut",), "pecan": ("tree_nut",), "pecans": ("tree_nut",),
    "nut": ("peanut", "tree_nut"), "nuts": ("peanut", "tree_nut"),
    "fish": ("fish",), "machli": ("fish",), "machhi": ("fish",), "salmon": ("fish",), "tuna": ("fish",), "surmai": ("fish",), "pomfret": ("fish",),
    "seafood": ("fish", "shellfish"),
}  # fmt: skip

# Belt and braces: what a dish name gives away even if its allergen list or veg label is wrong or incomplete.
_NAME_ALLERGENS = {
    "paneer": "dairy", "butter": "dairy", "makhani": "dairy", "rasmalai": "dairy", "custard": "dairy",
    "egg": "egg", "peanut": "peanut", "prawn": "shellfish", "crab": "shellfish", "fish": "fish",
    "noodles": "gluten", "paratha": "gluten", "bhature": "gluten",
}  # fmt: skip
_MEAT_WORDS = {"chicken", "mutton", "fish", "prawn", "crab", "rogan", "keema", "lamb", "beef", "pork"}


@dataclass
class Eater:
    """Whoever will eat the dish. Usually the account holder. In a group order, the friend who picked it."""

    diet: str
    allergens: list[str]
    name: str = ""  # empty means "you"

    @property
    def whose(self) -> str:
        return f"{self.name}'s" if self.name else "your"


@dataclass
class Problem:
    code: str  # ALLERGEN_BLOCKED or DIET_BLOCKED
    message: str


def clean_allergens(values: list[str] | None) -> list[str]:
    """'Tree nuts', 'tree-nut' and 'cashew' all become 'tree_nut'. Unknown words are kept, not dropped."""
    found: list[str] = []
    for value in values or []:
        key = "_".join(str(value).lower().replace("-", " ").replace("_", " ").split())
        if key in ("", "none", "nil", "no"):
            continue
        for allergen in ALLERGEN_WORDS.get(key, (key,)):
            if allergen not in found:
                found.append(allergen)
    return found


def clean_diet(value: str | None) -> str | None:
    """Accepts the spellings people and test scripts use. Returns None if it is not a diet we know."""
    key = "".join(ch for ch in (value or "").lower() if ch.isalpha())
    return {
        "veg": "veg", "vegetarian": "veg", "vegan": "veg", "pureveg": "veg",
        "jain": "jain",
        "eggetarian": "eggetarian", "egg": "eggetarian", "eggitarian": "eggetarian",
        "nonveg": "nonveg", "nonvegetarian": "nonveg", "any": "nonveg", "all": "nonveg",
    }.get(key)  # fmt: skip


def label(allergen: str) -> str:
    return {"peanut": "peanuts", "tree_nut": "tree nuts"}.get(allergen, allergen.replace("_", " "))


@lru_cache(maxsize=8192)
def _words_in(name: str) -> frozenset[str]:
    return frozenset(name.lower().replace("(", " ").replace(")", " ").split())


def dish_allergens(dish) -> set[str]:
    """Allergens on the label, plus the ones the name gives away."""
    return set(dish.allergens or []) | {_NAME_ALLERGENS[w] for w in _words_in(dish.name) if w in _NAME_ALLERGENS}


def check_dish(dish, eater: Eater) -> list[Problem]:
    """Every reason this person must not be given this dish. An empty list means it is fine."""
    problems: list[Problem] = []
    words = _words_in(dish.name)
    contains = dish_allergens(dish)

    hits = [a for a in eater.allergens if a in contains or a.replace("_", " ") in dish.name.lower()]
    if hits:
        names = " and ".join(label(a) for a in hits)
        verb = "are" if len(hits) > 1 or names.endswith("s") else "is"
        problems.append(
            Problem("ALLERGEN_BLOCKED", f"{dish.name} contains {names}, which {verb} on {eater.whose} allergy list.")
        )

    has_meat = dish.veg_type == "nonveg" or bool(words & _MEAT_WORDS)
    has_egg = dish.veg_type == "egg" or "egg" in words
    profile = f"{eater.whose} profile says {DIET_LABELS[eater.diet]}"
    if eater.diet != "nonveg" and has_meat:
        problems.append(Problem("DIET_BLOCKED", f"{dish.name} is not vegetarian, and {profile}."))
    elif eater.diet in ("veg", "jain") and has_egg:
        problems.append(Problem("DIET_BLOCKED", f"{dish.name} is made with egg, and {profile}."))
    elif eater.diet == "jain" and not dish.jain_friendly:
        problems.append(Problem("DIET_BLOCKED", f"{dish.name} is not marked Jain friendly, and {profile}."))
    return problems


def cannot_verify(allergens: list[str]) -> list[str]:
    """Allergens no restaurant on Twiggy labels. We say so instead of pretending the food is safe."""
    return [a for a in allergens if a not in ALLERGENS]
