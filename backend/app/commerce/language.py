"""Reads food requests in English and Hinglish without an LLM.

"do paneer biryani 300 ke andar, bina moongphali" becomes: 2 x paneer biryani, at most 300 rupees, no peanut.

The same reader is used by the search tool, so any assistant can pass the user's words straight through, and by
Genie. It is fast, free and always gives the same answer, which makes it easy to test.
"""

import json
import re
import unicodedata
from dataclasses import dataclass, field
from difflib import get_close_matches

from app.commerce.safety import ALLERGEN_WORDS
from app.config import BACKEND_DIR

# ---------------------------------------------------------------- what we know about the menu

_dishes = json.loads((BACKEND_DIR / "data" / "dishes.json").read_text(encoding="utf-8"))
_restaurants = json.loads((BACKEND_DIR / "data" / "restaurants.json").read_text(encoding="utf-8"))


def base_name(name: str) -> str:
    """'Veg Thali (Coastal) (Combo)' becomes 'Veg Thali'."""
    return re.sub(r"\s*\([^)]*\)", "", name).strip()


BASE_DISHES = sorted({base_name(d["name"]) for d in _dishes})
SIZES = {"regular", "large", "combo", "special"}

# What kind of food each dish is. The dataset has no such field, so it is written by hand for the 46 dishes.
TAGS: dict[str, set[str]] = {
    "Aloo Paratha": {"meal", "breakfast", "bread", "filling"},
    "Bhel Puri": {"snack", "chaat", "crispy"},
    "Butter Chicken": {"meal", "curry", "meat", "filling"},
    "Chettinad Chicken": {"meal", "curry", "meat"},
    "Chicken Kathi Roll": {"meal", "snack", "roll", "meat"},
    "Chilli Paneer": {"meal", "crispy"},
    "Chocolate Brownie": {"dessert"},
    "Chole Bhature": {"meal", "breakfast", "bread", "filling"},
    "Crab Masala": {"meal", "curry", "seafood"},
    "Dabeli": {"snack"},
    "Dal Makhani": {"meal", "curry"},
    "Egg Biryani": {"meal", "rice", "filling"},
    "Egg Fried Rice": {"meal", "rice"},
    "Fish Fry": {"meal", "seafood", "crispy"},
    "Fruit Custard": {"dessert"},
    "Grilled Chicken Bowl": {"meal", "light", "meat", "filling"},
    "Gulab Jamun": {"dessert"},
    "Hyderabadi Chicken Biryani": {"meal", "rice", "meat", "filling"},
    "Idli Sambar": {"meal", "light", "breakfast"},
    "Jeera Rice": {"side", "rice"},
    "Kadai Paneer": {"meal", "curry"},
    "Kung Pao Chicken": {"meal", "meat", "crispy"},
    "Lemon Rice": {"meal", "rice", "light"},
    "Masala Dosa": {"meal", "breakfast", "crispy"},
    "Medu Vada": {"snack", "breakfast", "crispy"},
    "Millet Khichdi": {"meal", "light", "rice"},
    "Mutton Biryani": {"meal", "rice", "meat", "filling"},
    "Mysore Masala Dosa": {"meal", "breakfast", "crispy"},
    "Paneer Biryani": {"meal", "rice", "filling"},
    "Paneer Butter Masala": {"meal", "curry"},
    "Paneer Tikka Salad": {"meal", "light"},
    "Pani Puri": {"snack", "chaat", "crispy"},
    "Pav Bhaji": {"meal", "snack", "filling"},
    "Peanut Chikki": {"dessert", "snack"},
    "Prawn Curry": {"meal", "curry", "seafood"},
    "Quinoa Salad": {"meal", "light"},
    "Rasmalai": {"dessert"},
    "Rava Upma": {"meal", "light", "breakfast"},
    "Rogan Josh": {"meal", "curry", "meat", "filling"},
    "Schezwan Fried Rice": {"meal", "rice"},
    "Sprouts Chaat": {"snack", "light", "chaat"},
    "Vada Pav": {"snack", "crispy"},
    "Veg Dum Biryani": {"meal", "rice", "filling"},
    "Veg Hakka Noodles": {"meal"},
    "Veg Manchurian": {"meal", "crispy"},
    "Veg Thali": {"meal", "filling"},
}
_CUISINE_TAGS = {"Desserts": {"dessert"}, "Street Food": {"snack"}, "Healthy": {"meal", "light"}}


def tags_for(dish_name: str, cuisine: str) -> set[str]:
    return TAGS.get(base_name(dish_name)) or _CUISINE_TAGS.get(cuisine, {"meal"})


CUISINES = sorted({r["cuisine"] for r in _restaurants})
_CUISINE_PHRASES = {
    "south indian": "South Indian", "southindian": "South Indian",
    "north indian": "North Indian", "northindian": "North Indian", "punjabi": "North Indian", "mughlai": "North Indian",
    "indo chinese": "Chinese", "indochinese": "Chinese", "chinese": "Chinese", "chineese": "Chinese",
    "street food": "Street Food", "streetfood": "Street Food",
    "sea food": "Seafood", "seafood": "Seafood",
}  # fmt: skip
_CATEGORY_WORDS = {
    "dessert": "dessert", "desserts": "dessert", "desert": "dessert", "sweet": "dessert", "sweets": "dessert",
    "meetha": "dessert", "mitha": "dessert", "mithai": "dessert",
    "snack": "snack", "snacks": "snack", "nashta": "breakfast", "breakfast": "breakfast",
    "crispy": "crispy", "crunchy": "crispy", "crisp": "crispy", "karara": "crispy",
    "filling": "filling", "heavy": "filling", "hearty": "filling",
    "healthiest": "light", "healthier": "light", "lighter": "light", "light": "light", "healthy": "light", "halka": "light", "lite": "light", "nutritious": "light",
    "lunch": "meal", "dinner": "meal", "meal": "meal", "supper": "meal", "brunch": "meal",
}  # fmt: skip

_RESTAURANT_FIRST = {r["name"].split()[0].lower() for r in _restaurants}
_RESTAURANT_SECOND = {r["name"].split()[1].lower() for r in _restaurants}
_RESTAURANT = re.compile(
    rf"\b({'|'.join(sorted(_RESTAURANT_FIRST))}) ({'|'.join(sorted(_RESTAURANT_SECOND))})\b(?: (\d+)\b)?"
)

# ---------------------------------------------------------------- spelling and synonyms

_PHRASES = {
    "too heavy": "lighter", "less heavy": "lighter", "too filling": "lighter",
    "gol gappe": "pani puri", "gol gappa": "pani puri", "golgappe": "pani puri", "golgappa": "pani puri",
    "golgappas": "pani puri", "puchka": "pani puri", "panipuri": "pani puri", "bhelpuri": "bhel puri",
    "chow mein": "noodles", "chowmein": "noodles", "chow min": "noodles", "hakka noodle": "hakka noodles",
    "pao bhaji": "pav bhaji", "pavbhaji": "pav bhaji", "vada pao": "vada pav", "wada pav": "vada pav",
    "wada pao": "vada pav", "vadapav": "vada pav", "ras malai": "rasmalai", "gulab jamoon": "gulab jamun",
    "gulabjamun": "gulab jamun", "gulab jamuns": "gulab jamun", "kathi rolls": "kathi roll",
    "chole bhatura": "chole bhature", "chhole bhature": "chole bhature", "chola bhatura": "chole bhature",
    "non vegetarian": "nonveg", "non veg": "nonveg", "nonvegetarian": "nonveg",
    "tree nuts": "tree_nut", "tree nut": "tree_nut", "shell fish": "shellfish", "ground nut": "peanut",
}  # fmt: skip
_WORDS = {
    "panner": "paneer", "panir": "paneer", "paner": "paneer", "biriyani": "biryani", "briyani": "biryani",
    "biriani": "biryani", "biryanis": "biryani", "chiken": "chicken", "chikan": "chicken", "murgh": "chicken",
    "murg": "chicken", "chicked": "chicken", "gosht": "mutton", "lamb": "mutton", "shrimp": "prawn",
    "shrimps": "prawn", "jhinga": "prawn", "machli": "fish", "machhi": "fish", "macchi": "fish", "anda": "egg",
    "ande": "egg", "kekda": "crab", "alu": "aloo", "potato": "aloo", "parantha": "paratha", "parathe": "paratha",
    "parathas": "paratha", "wada": "vada", "vadai": "vada", "vade": "vada", "dosai": "dosa", "dose": "dosa",
    "khichri": "khichdi", "noodle": "noodles", "szechuan": "schezwan", "sichuan": "schezwan", "shezwan": "schezwan",
    "manchuria": "manchurian", "frankie": "roll", "wrap": "roll", "chawal": "rice", "daal": "dal", "dhal": "dal",
    "sambhar": "sambar", "chana": "chole", "chhole": "chole", "chickpea": "chole", "chickpeas": "chole",
    "gravy": "curry", "sabzi": "curry", "sabji": "curry", "choco": "chocolate", "chilly": "chilli",
    "chili": "chilli", "jeera": "jeera", "cumin": "jeera", "idly": "idli", "puris": "puri", "poori": "puri",
}  # fmt: skip
# Hindi speech recognition writes everything in Devanagari, English words included. These are the words whose usual
# spelling cannot be guessed from the letters. _romanise() below spells out all the others.
_DEVANAGARI = {
    "पनीर": "paneer", "बिरयानी": "biryani", "चिकन": "chicken", "अंडा": "egg", "अंडे": "egg", "एग": "egg", "मटन": "mutton",
    "मछली": "fish", "फिश": "fish", "झींगा": "prawn", "झींगे": "prawn", "प्रॉन": "prawn", "केकड़ा": "crab", "क्रैब": "crab",
    "मसाला": "masala", "डोसा": "dosa", "दोसा": "dosa", "इडली": "idli", "सांभर": "sambar", "मैसूर": "mysore", "मेदु": "medu", "मेदू": "medu",
    "वड़ा": "vada", "वडा": "vada", "पाव": "pav", "भाजी": "bhaji", "पूरी": "puri", "पुरी": "puri", "पानी": "pani", "रवा": "rava",
    "भेल": "bhel", "चावल": "rice", "राइस": "rice", "फ्राइड": "fried", "फ्राई": "fry", "दाल": "dal", "मखनी": "makhani", "बटर": "butter",
    "पराठा": "paratha", "परांठा": "paratha", "आलू": "aloo", "छोले": "chole", "भटूरे": "bhature", "खिचड़ी": "khichdi", "मिलेट": "millet",
    "नूडल्स": "noodles", "मंचूरियन": "manchurian", "शेजवान": "schezwan", "चिली": "chilli", "कुंग": "kung", "पाओ": "pao", "रोल": "roll",
    "गुलाब": "gulab", "जामुन": "jamun", "रसमलाई": "rasmalai", "चॉकलेट": "chocolate", "ब्राउनी": "brownie", "फ्रूट": "fruit", "कस्टर्ड": "custard",
    "चाट": "chaat", "थाली": "thali", "दम": "dum", "जीरा": "jeera", "लेमन": "lemon", "नींबू": "lemon", "कढ़ाई": "kadai", "कड़ाही": "kadai", "करी": "curry",
    "सलाद": "salad", "बाउल": "bowl", "ग्रिल्ड": "grilled", "क्विनोआ": "quinoa", "स्प्राउट्स": "sprouts", "जोश": "josh", "पीनट": "peanut",
    "नट": "nut", "नट्स": "nuts", "डेयरी": "dairy", "लैक्टोज": "lactose", "सीफूड": "seafood", "शेलफिश": "shellfish", "मूंगफली": "peanut", "दूध": "milk", "सोया": "soy", "प्याज": "pyaz", "प्याज़": "pyaz", "लहसुन": "lehsun", "एलर्जी": "allergy", "ग्लूटेन": "gluten",
    "मीठा": "meetha", "तीखा": "teekha", "स्पाइसी": "spicy", "शाकाहारी": "veg", "वेज": "veg", "नॉनवेज": "nonveg", "मांसाहारी": "nonveg",
    "पिज्जा": "pizza", "पिज़्ज़ा": "pizza", "बर्गर": "burger", "केक": "cake", "कॉफी": "coffee", "कॉफ़ी": "coffee", "चाय": "chai", "ड्रिंक": "drinks",
    "एक": "ek", "दो": "do", "तीन": "teen", "चार": "char", "पांच": "paanch", "पाँच": "paanch", "छह": "6", "सात": "7", "आठ": "8", "नौ": "9", "दस": "das",
    "कुछ": "kuch", "कम": "kam", "ज्यादा": "zyada", "नहीं": "nahi", "नही": "nahi", "ना": "nahi", "न": "nahi", "मत": "mat", "हां": "haan", "हाँ": "haan", "यस": "yes", "नो": "no",
    "ओके": "ok", "प्लीज": "please", "प्लीज़": "please", "थैंक": "thank", "थैंक्स": "thanks", "थैंक्यू": "thanks", "यू": "you", "शुक्रिया": "shukriya",
    "चाहिए": "chahiye", "चाहिये": "chahiye", "मुझे": "mujhe", "खाना": "khana", "में": "mein", "मैंने": "maine", "मैं": "main", "हूं": "hoon", "हूँ": "hoon",
    "ऑर्डर": "order", "आर्डर": "order", "कैंसल": "cancel", "कैंसिल": "cancel", "कैन्सल": "cancel", "कैंसेल": "cancel", "रद्द": "cancel", "कन्फर्म": "confirm",
    "कंफर्म": "confirm", "पक्का": "pakka", "ट्रैक": "track", "राइडर": "rider", "डिलीवरी": "delivery", "रिफंड": "refund", "कार्ट": "cart", "बजट": "budget",
    "रुपये": "rupees", "रुपए": "rupees", "रुपया": "rupees", "मिनट": "minute", "घंटे": "ghante", "वाला": "wala", "वाली": "wali", "वाले": "wale",
    "मंगवाओ": "mangwao", "मंगाओ": "mangao", "मंगवा": "mangwa", "मंगा": "manga", "वही": "wahi", "वो": "wo", "वह": "wo", "यह": "ye", "भूख": "bhookh",
    "प्लेट": "plate", "ठीक": "theek", "कहां": "kahan", "कहाँ": "kahan", "जल्दी": "jaldi", "बढ़िया": "badhiya",
}  # fmt: skip
_DEVANAGARI = {unicodedata.normalize("NFKC", word): latin for word, latin in _DEVANAGARI.items()}
_CONSONANTS = dict(
    zip("कखगघङचछजझञटठडढणतथदधनपफबभमयरलळवशषसह", "k kh g gh n ch chh j jh n t th d dh n t th d dh n p ph b bh m y r l l v sh sh s h".split(), strict=True)
)
_VOWELS = dict(zip("अआइईउऊऋएऐओऔऑऍ", "a aa i i u u ri e ai o au o e".split(), strict=True))
_VOWEL_SIGNS = dict(zip("ािीुूृेैोौॉॅ", "a i i u u ri e ai o au o e".split(), strict=True))


def _romanise(word: str) -> str:
    """Spells out a Hindi word the way people type it: मत becomes "mat", कितना becomes "kitna".

    A word that is not understood must still be there. If it silently disappeared, "don't cancel" would say "cancel"."""
    sounds: list[list[str]] = []  # pairs of consonant and vowel. A consonant without a sign carries a short "a"
    for ch in word:
        if ch in _CONSONANTS:
            sounds.append([_CONSONANTS[ch], "a"])
        elif ch in _VOWELS:
            sounds.append(["", _VOWELS[ch]])
        elif sounds and ch in _VOWEL_SIGNS:
            sounds[-1][1] = _VOWEL_SIGNS[ch] + " "  # the space marks a vowel that was written, not implied
        elif sounds and ch == "्":
            sounds[-1][1] = ""
        elif sounds and ch == "़":
            sounds[-1][0] = {"j": "z", "ph": "f"}.get(sounds[-1][0], sounds[-1][0])
        elif sounds and ch in "ंँ":
            sounds.append(["n", ""])
    if len(sounds) > 1 and sounds[-1][0] and sounds[-1][1] == "a":
        sounds[-1][1] = ""  # कब is "kab", not "kaba"
    for i in range(len(sounds) - 2, 0, -1):
        if sounds[i][0] and sounds[i][1] == "a" and sounds[i - 1][1] and sounds[i + 1][1]:
            sounds[i][1] = ""  # कितना is "kitna", not "kitana"
    return "".join(c + v for c, v in sounds).replace(" ", "")


_UNREADABLE = "zzz"  # stands for a word in a script we cannot read, so that "ok" plus such a word is not a plain ok

_NUMBERS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "eleven": 11, "twelve": 12, "fifteen": 15, "twenty": 20, "dozen": 12, "couple": 2, "ek": 1, "teen": 3,
    "chaar": 4, "paanch": 5, "panch": 5, "chhe": 6, "saat": 7, "aath": 8,
}  # fmt: skip
# These Hindi numbers look like English words, so they only count right before a dish or "plate".
_SHY_NUMBERS = {"do": 2, "char": 4, "das": 10, "a": 1, "an": 1}
_UNITS = {"plate", "plates", "portion", "portions", "serving", "servings", "piece", "pieces", "x", "nos", "boxes"}

_FILLER = set(
    """
    a about actually again all also am an and any anything are around arrive arrives as ask at available b back be
    because been before below best bhai bhaiya bill bit book bring but buy by can cant chalega chahiye chahie check
    choose come comes could craving craves d day de deliver delivered delivery dena did didnt dish dishes do does doing
    dont down eat eating else enjoy even every feel feeling few fine first food for foods friend friends from fresh fun
    gaya get gets getting gimme give go going gonna good got great guys had hai hain has have having he hello help her
    here hey hi him his ho home hona hoon hot how hu hungry hum hoga i id if ill im in inside is it item items its
    iski iska isko itna ive just ka kar karo karna karwa karwao ke khana khane khao khaana khaane khilao ki kind
    kindly ko koi kr kro kuch kuchh kya la lao laga lagao lagi lagti lagta lagaa le lekar let lets like list ll lo look
    looking love lunchtime ma made mai main maine make man mangwa mangwao mangwana manga mangao mangana may maybe me
    mein mera mere meri mil mila milega mood more most much mujhe mujhko my nahi nahin naya na name near nearby need
    needs new next nice not now of off office ok okay on once online only open option options or order ordered ordering
    orders our out over paisa people per person persons pick place places plate please plus pls plz pe par prefer
    preferably price prices priced pura put quick quickly rakh rakho ready really recommend recommended recommends rest
    restaurant restaurants right s sa sab sahi same saath sath say se see send serve served serving she should show sir
    so some somebody someone something somewhere soon sounds spice still stuff such sure t take tasty tak talk tell
    than thank thanks that thats the their them then there these they thing things think this those time to today
    tonight total tum try twiggy type u up ur us used using usually v ve very wala wale wali walaa want wanted wanting
    wants was way we well were whatever what whats when where whether which while who whole why will wise wish with
    without wo work working would wud ya yaar yahan yar ye yeh yes you your yours yummy zara zyada team colleagues
    family kids mom dad wife husband party guests rupees rs rupaye rupay inr bucks minutes minute mins min hour
    hours half under within budget max maximum upto less andar tasty delicious amazing awesome nicest super lovely town city world
    too long late daalo dalo daal do dalna daalna laga lagana morning evening afternoon night week weekend aaj abhi raat subah shaam din fir phir thoda thodi bahut kaafi ekdum
    andhra watching match everybody changed mind same again meant mean sorry matlab galti haal khila khilana khilado badiya mazedar mazedaar zabardast swadisht impressive fancy decent proper seller sellers bestseller bestsellers others everyone
    each both dono sabhi otherwise mast badhiya accha acha achha bana banao dedo dikhao chalo bhook bhookh lagi suggest suggestion suggestions idea
    ideas recommendation recommendations surprise random anyone genie assistant yourself self thinking wondering allergic
    allergy allergies intolerant intolerance free diet no yep nope sirf bas bus hoti hota batao btao guest single
    """.split()
)

# Real foods that nobody on Twiggy sells. Knowing them lets us say "nobody sells pizza" instead of guessing.
_NOT_SOLD = set(
    """
    pizza burger burgers sushi pasta momo momos sandwich sandwiches icecream cake cakes pastry coffee tea chai juice
    lassi shake milkshake smoothie fries taco tacos burrito ramen pho kebab kebabs kabab shawarma falafel hummus maggi
    samosa samosas kachori jalebi kulfi halwa ladoo laddu barfi poha uttapam appam naan roti kulcha rajma kofta korma
    tandoori soup steak bacon pork beef cheesecake donut donuts waffle waffles pancake pancakes omelette omelet toast
    lasagna nachos quesadilla dimsum dimsums spaghetti macaroni cookie cookies muffin croissant paan beer wine cola
    coke pepsi soda mojito duck turkey keema haleem nihari dhokla thepla modak payasam kheer raita papad pickle
    """.split()
)

_DISH_TOKENS = {t for name in BASE_DISHES for t in name.lower().split()} - {"veg"}
_TAG_TOKENS = {"curry", "rice", "seafood", "meat", "bread", "roll", "chaat"}
_KNOWN = _DISH_TOKENS | _TAG_TOKENS | set(_WORDS) | set(_CATEGORY_WORDS)

# ---------------------------------------------------------------- the result


@dataclass
class WantedDish:
    words: list[str]
    quantity: int | None = None
    unknown: list[str] = field(default_factory=list)

    @property
    def text(self) -> str:
        return " ".join(self.words)


@dataclass
class FoodRequest:
    dishes: list[WantedDish] = field(default_factory=list)
    cuisine: str | None = None
    categories: list[str] = field(default_factory=list)
    min_spice: int | None = None
    max_spice: int | None = None
    max_price: int | None = None
    max_minutes: int | None = None
    sort: str | None = None  # price, eta or rating
    size: str | None = None
    diet: str | None = None
    avoid: list[str] = field(default_factory=list)  # allergens
    avoid_words: list[str] = field(default_factory=list)  # "no paneer"
    has_allergy: bool = False  # said "allergic", not just "no peanuts"
    my_budget: bool = False  # "within my budget", the one saved in the profile
    restaurant: str | None = None
    people: int | None = None
    number: int | None = None  # a bare number, such as "make it two"
    not_sold: list[str] = field(default_factory=list)  # real food that no restaurant here makes
    unknown: list[str] = field(default_factory=list)

    @property
    def says_something_about_food(self) -> bool:
        """Is there anything here to search with? If not, Genie asks instead of guessing."""
        return bool(
            self.dishes or self.not_sold or self.cuisine or self.restaurant or self.max_price or self.max_minutes or self.sort
            or self.min_spice is not None or self.max_spice is not None or self.avoid or self.avoid_words or self.my_budget
            or self.diet in ("veg", "jain", "eggetarian") or set(self.categories) - {"meal"}
        )  # fmt: skip


# ---------------------------------------------------------------- reading


_UPTO_NINE = {
    "ek": 1, "one": 1, "a": 1, "do": 2, "two": 2, "teen": 3, "tin": 3, "three": 3, "char": 4, "chaar": 4, "four": 4, "paanch": 5, "panch": 5,
    "five": 5, "chhe": 6, "che": 6, "six": 6, "saat": 7, "seven": 7, "aath": 8, "eight": 8, "nau": 9, "nine": 9, "dedh": 1.5, "dhai": 2.5,
}  # fmt: skip
_HUNDREDS = re.compile(rf"(?<= )(?:(\d|{'|'.join(_UPTO_NINE)}) (sau|hundred|hazaa?r|thousand)|(sau)(?= (?:rs|rupees|rupaye|rupay|ke|tak|se)))(?= )")


def _hundreds(match: re.Match) -> str:
    """ "teen sau" is 300, and "dhai sau" is 250."""
    if match.group(3):
        return "100"
    count = _UPTO_NINE.get(match.group(1)) or int(match.group(1))
    return str(int(count * (100 if match.group(2) in ("sau", "hundred") else 1000)))


def _from_hindi(word: str) -> str:
    word = word.replace("\u200c", "").replace("\u200d", "")
    return _DEVANAGARI.get(word) or _romanise(word) or _UNREADABLE


def normalise(text: str) -> str:
    """Lower case, plain ASCII words, one space between them, common phrases unified."""
    text = unicodedata.normalize("NFKC", text or "").lower()
    text = "".join(str(unicodedata.digit(ch)) if ch.isdigit() and not ch.isascii() else ch for ch in text)
    text = text.replace("₹", " rs ").replace("&", " and ").replace("+", " and ")
    text = re.sub(r"[।॥]", " , ", text)
    text = re.sub(r"[\u0900-\u097f\u200c\u200d]+", lambda m: f" {_from_hindi(m.group())} ", text)
    text = "".join(ch for ch in unicodedata.normalize("NFKD", text) if not unicodedata.combining(ch))  # purée becomes puree
    text = re.sub(r"[^\W\d_a-z]+", f" {_UNREADABLE} ", text)
    text = re.sub(r"(?<=\d),(?=\d{3}\b)", "", text)  # 2,000 becomes 2000
    text = re.sub(r"\brs\.?(?=\s*\d)", " rs ", text)
    text = re.sub(r"(\d+)(?=[a-z])", r"\1 ", text)  # 30min becomes 30 min
    text = re.sub(r"\bx(?=\d{1,2}\b)", "x ", text)  # x2 becomes x 2
    text = re.sub(r"(?<=[a-z]{3}) n (?=[a-z]{3})", " and ", text)  # "dosa n idli"
    text = re.sub(r"[,;.!?]+", " , ", text)
    text = re.sub(r"[^a-z0-9_, ]+", " ", text)
    text = _HUNDREDS.sub(_hundreds, " " + " ".join(text.split()) + " ")
    for phrase, meaning in _PHRASES.items():
        text = text.replace(f" {phrase} ", f" {meaning} ")
    return text


# Ordinary words that look like a misspelled dish. Without this list, "my partner" would ask for paneer, "I'll finish
# work at 8" for fish, and "in Hyderabad" for a biryani. Found by running the 30,000 most common English words through
# _word() and keeping every one that came out as food.
_REAL_WORDS = frozenset(
    """
    agenda alonso alonzo aloof amanda anders andes andhra andre andrea andrei andres andrew batter beads beard bethel
    better bitter bored bowel bowels bowie bowled bowler bowles brady braid branch brand breadth break breaks breast
    breed brian broad brown browne browning brownish bryan bunch buster butler butte butterfly cahill canal carat
    carry chain chandra chang chant chart chats cheat checked chiang chick chicks chico child chill chilling chills
    china chloe choke cholera chore chose chuckled clicked cocoa coles comin cumming cummins curly curvy deserted
    desperate dianne dorsal dorset dorsey dosage dresser dresses fared fetish field fiend filed fined finish fired
    fished fisher fishy fixed frank franken franklin freed freud fritz ghost grady grave gravely gravity halal healy
    heath hyderabad jammu jazeera jeter joseph joshua josiah kathy katie kawhi kyung lambda lambs leigh leone lifted
    lighted lighten listed listen lister liter liters litre litres litter little lynch mallet means meant medal medals
    medial medium medusa mental metal metals miller millie mitch mutation mutations nodes paine painter pairs panel
    panic panned panther paper parasite paris partner pawns payer payne plane planner planners planter pours prank
    prism prius purify purity purse regan richer riches richie rohan rolled roller rollin roman ronan rowan sabha
    sacks salah salam salsa samba scala shack sheet sheets ships slack slade smack smacks snake snakes sneak sneaks
    snuck spots spout stack stacks superb supplier suppliers supporter sweat sweats swede swedes sweep sweeps sweetly
    swept vader wanda
    """.split()
)


def _word(token: str) -> str:
    """Fix spelling and plurals: 'biriyanis' becomes 'biryani'."""
    if token in _REAL_WORDS:
        return token
    if token in _WORDS:
        return _WORDS[token]
    if any(token in known for known in (_DISH_TOKENS, _TAG_TOKENS, _FILLER, _CATEGORY_WORDS, _NOT_SOLD)):
        return token
    if token.endswith("ies") and token[:-3] + "y" in _KNOWN:
        return token[:-3] + "y"
    if token.endswith("s") and token[:-1] in _KNOWN:
        return _WORDS.get(token[:-1], token[:-1])
    if len(token) >= 5:
        close = [c for c in get_close_matches(token, _KNOWN, n=3, cutoff=0.8) if c[0] == token[0]]
        if close:
            return _WORDS.get(close[0], close[0])
    return token


_AMOUNT_WORDS = r"(?: (?:is|of|around|about|approx|approximately|roughly|nearly|only|just|max))*"
_LIMIT = r"(?:under|below|within|less than|cheaper than|max|maximum|maximum of|up to|upto|at most|not more than|no more than|budget|budget of|budget is|around|about|for|in)"
_PRICE = [
    re.compile(rf"\b(?:my )?(?:total )?budget{_AMOUNT_WORDS} (?:rs )?(\d{{2,5}})\b(?! ?(?:min|minute|hour|km))"),
    re.compile(r"\b(?:should|must|do|can|does)?(?: not|n t| t)? ?(?:cross|exceed|go (?:above|over|beyond)|be more than|cost more than) (?:rs )?(\d{2,5})\b"),
    re.compile(rf"\b{_LIMIT} (?:rs |rupees |inr )(\d{{2,5}})\b(?: rupees| rs)?"),
    re.compile(rf"\b{_LIMIT} (\d{{2,5}}) (?:rs|rupees|rupaye|bucks|inr)\b"),
    re.compile(
        r"\b(?:under|below|within|less than|cheaper than|max|maximum|up to|upto|at most|not more than|no more than|budget|budget of|budget is) (\d{2,5})\b(?! ?(?:min|minute|hour|km))"
    ),
    re.compile(r"\b(?:rs )?(\d{2,5}) (?:rs |rupees |rupaye )?(?:se kam|ke andar|ke under|ke neeche|se neeche|tak|or less|and below|max|budget)\b"),
    re.compile(r"\brs (\d{2,5})\b"),
    re.compile(r"\b(\d{2,5}) (?:rs|rupees|rupaye|bucks)\b"),
]  # fmt: skip
_MINUTES = [
    re.compile(
        r"\b(?:in|within|under|less than|max|by|below|upto|up to|at most)?(?: the)?(?: next)? ?(\d{1,3}) (?:min|mins|minute|minutes)\b(?: (?:mein|me|ke andar|or less|max|tak|se kam|delivery))?"
    ),
]
_HALF_HOUR = re.compile(r"\b(?:in |within |under )?(?:half an hour|half hour|aadhe ghante)\b(?: mein| me)?")
_ONE_HOUR = re.compile(r"\b(?:in |within |under )?(?:an hour|1 hour|one hour|ek ghante)\b(?: mein| me)?")

_AVOID_BEFORE = re.compile(
    # "don't send me anything with prawns": any run of neutral words between the "don't" and the food
    r"\b(?:(?:don t|dont|do not|never|shouldn t|should not|must not|mustn t|won t)(?: (?:please|ever|want|need|give|send|get|order|add|put|use|include|bring|serve"
    r"|pick|choose|eat|have|like|take|me|us|any|anything|something|food|a|dish|dishes|it|in|with|that|has|having|contain|contains|containing|includes|including))+"
    r"|no|without|avoid|avoiding|minus|skip|exclude|excluding|except|hold the|leave out|bina|allergic to|allergy to|allergies to|allergy of|allergy from"
    r"|(?:doesn|does not|didn|won|don) ?t? (?:eat|have|like|want|take)"
    r"|allergic|allergies|allergy|intolerant to|can t eat|can t have|cannot eat|cannot have|cant eat|cant have|don t eat|dont eat"
    r"|anything but|everything but|other than|do not eat|don t want|dont want|do not want|don t like|dont like|nothing with|free from|free of|not containing|not have|not contain)\b"
)
# The same the other way round: "peanut and dairy allergy", "gluten free", "pyaz lehsun nahi".
_AVOID_AFTER = re.compile(
    r"(?:(?: (?:oil|products?|based|items?|food))? free(?! (?:from|of|delivery|home)\b)"
    r"|(?: (?:se|ki|ka|ke|ko))? (?:allergy|allergies|allergic|intolerance|intolerant)(?! (?:to|of|from|is|are)\b)"
    r"|(?P<no> nahi| nahin| mat| na ho| ke bina))\b"
)
_AND = {"and", "or", "aur", "ya", "nor", "bhi", ","}
_INGREDIENTS = {"onion", "garlic", "mushroom", "pyaz", "lehsun"}  # not in any dish name, and no allergen the menus list
_NO_ALLERGEN = set(
    """
    severe severely serious bad badly mild strong food foods many things thing stuff lots nothing none anything everything few couple
    certain following kuch cheez cheezon don does not very quite terrible sorry
    """.split()
)
_NO_ALLERGIES = re.compile(r"\b(?:no|not|don t have|dont have|without|zero|koi)(?: any| a| food| known| special| nahi)* allerg\w*\b(?! to\b)|\ballerg\w* (?:nahi|nahin)\b|\ballergic to (?:nothing|none|anything)\b")
_JOINERS = {"any", "the", "or", "and", "nor", "aur", "ya", ",", "to", "have", "eat", "of", "products", "product", "kind", "like"}  # fmt: skip


def _avoid(text: str, request: FoodRequest) -> str:
    """Find "no peanuts", "allergic to soy and egg", "gluten free", "bina moongphali"."""

    def note(word: str) -> bool:
        if word in ALLERGEN_WORDS:
            request.avoid += [a for a in ALLERGEN_WORDS[word] if a not in request.avoid]
            return True
        fixed = _word(word)
        if word.rstrip("s") in _INGREDIENTS:
            fixed = word.rstrip("s")
        elif fixed not in _DISH_TOKENS:
            return False
        request.avoid_words.append(fixed)
        return True

    def misspelled(word: str) -> str:
        """Next to the word "allergy", a near miss such as "penut" or "diary" is taken for the real thing."""
        close = [] if word in ALLERGEN_WORDS or len(word) < 4 else get_close_matches(word, ALLERGEN_WORDS, n=1, cutoff=0.78)
        return close[0] if close and word not in _KNOWN | _FILLER | _AND else word

    def unlisted(word: str) -> bool:
        """"Allergic to sesame". No menu says anything about sesame. Keep the word, so that the preview can warn about it."""
        known = _FILLER | _AND | _JOINERS | _NO_ALLERGEN | _DISH_TOKENS | _TAG_TOKENS | set(_NUMBERS)
        if not word.isalpha() or len(word) < 3 or word in known:
            return False
        request.avoid += [word] if word not in request.avoid else []
        return True

    out = _NO_ALLERGIES.sub(" , ", text)
    for match in reversed(list(_AVOID_AFTER.finditer(out))):
        after = out[match.end() :].split()[:1]
        if not match.group("no") and after and after[0] in ALLERGEN_WORDS:
            continue  # "allergies: egg and soy". The list comes after the word, see below
        start, first = match.start(), True
        for token in reversed(list(re.finditer(r"\S+", out[: match.start()]))):  # walk back through the list
            word = token.group()
            if word in _AND:
                continue
            if not match.group("no"):
                word = misspelled(word) if first or word in ALLERGEN_WORDS else word
            ingredient = word in ALLERGEN_WORDS or word.rstrip("s") in _INGREDIENTS
            allergy = "allerg" in match.group() or "intoler" in match.group()
            taken = note(word) if ingredient or (first and match.group("no")) else allergy and unlisted(word)
            if allergy and word.rstrip("s") in _INGREDIENTS:
                request.avoid.append(word.rstrip("s"))  # no menu lists mushrooms either
            if not taken:
                break
            start, first = token.start(), False
        if start < match.start():
            out = f"{out[:start]} , {out[match.end() :]}"

    while match := _AVOID_BEFORE.search(out):
        end, taken = match.end(), 0
        allergy = "allerg" in match.group() or "intoler" in match.group()
        for token in re.finditer(r"\S+", out[match.end() :]):
            word = token.group()
            if note(misspelled(word)) or unlisted(word) if allergy else note(word):
                if allergy and word.rstrip("s") in _INGREDIENTS:
                    request.avoid.append(word.rstrip("s"))
                taken += 1
                end = match.end() + token.end()
            elif token.group() not in _JOINERS:
                break
        if taken or "allerg" in match.group():
            out = out[: match.start()] + " , " + out[end:]
        else:  # "no" on its own, or "without delay": blank the word so the loop moves on
            out = out[: match.start()] + " " * (match.end() - match.start()) + out[match.end() :]

    if re.search(r"\beggless\b", out):
        request.avoid += [] if "egg" in request.avoid else ["egg"]
        out = re.sub(r"\beggless\b", " ", out)
    return out


def _take(pattern: re.Pattern, text: str, blank: str = " , ") -> tuple[re.Match | None, str]:
    match = pattern.search(text)
    return (match, text[: match.start()] + blank + text[match.end() :]) if match else (None, text)


_POINTERS = "this|that|these|those|which|what|the|another|any|other|first|second|third|last|best|cheaper|cheapest|milder|spicier|bigger|smaller|same|new|next|every|each|no|big|small|veg|nonveg"
_FOOD_NEXT = "|".join(sorted(_DISH_TOKENS | _UNITS | {"veg"}))


def read_request(raw: str) -> FoodRequest:
    request = FoodRequest()
    text = normalise(raw)
    request.has_allergy = bool(re.search(r"\ballerg|\bintoleran|\bc(o)?eliac", _NO_ALLERGIES.sub(" ", text)))

    text = re.sub(r" (\d{1,2}|two|three|four|five|ek|do) dozen ", lambda m: f" {12 * int(_NUMBERS.get(m.group(1)) or _SHY_NUMBERS.get(m.group(1)) or m.group(1))} ", text)
    text = re.sub(r" half (?:a )?dozen ", " 6 ", text)
    # In "this one" and "the cheaper one", the "one" is not a number.
    text = re.sub(rf" ({_POINTERS}) one (?!{_FOOD_NEXT})", r" \1 ", text)

    match, text = _take(re.compile(r"\b(?:(?:within|in|under|inside|on) (?:my|our|the) (?:usual )?budget(?! (?:of|is) )|(?:mere |mera )?budget (?:mein|me|ke andar))\b(?! \d)"), text, " ")
    request.my_budget = bool(match)

    # A restaurant name, such as "Spice House 7" or "dosa junction".
    match, text = _take(_RESTAURANT, text, " ")
    if match:
        request.restaurant = " ".join(part for part in match.groups() if part)

    # Limits: time first, so "under 30 minutes" is never read as a price.
    for pattern, minutes in ((_HALF_HOUR, 30), (_ONE_HOUR, 60)):
        match, text = _take(pattern, text)
        if match:
            request.max_minutes = minutes
    match, text = _take(_MINUTES[0], text)
    if match:
        request.max_minutes = int(match.group(1))
    for pattern in _PRICE:
        match, text = _take(pattern, text)
        if match:
            request.max_price = int(match.group(1))
            break

    # Spice. Before "avoid", so that "no spicy food" is read as mild.
    mild = (
        r"\b(less spicy|too spicy|too hot|zyada teekha hai|not (?:too |so |very |that )?spicy|no spicy|non spicy|(?:really |very |super |bahut )?mild|milder|no spice|less spice"
        r"|low spice|kam (?:teekha|tikha|mirch|spicy)|(?:zyada )?(?:teekha|spicy) nahi|less chilli|not hot|bland|bina mirch"
        r"|nothing (?:too |very |that )*(?:spicy|hot)|without (?:any |the )?(?:spice|spices|chilli|chillies|mirch))\b"
    )
    match = re.search(mild, text)
    if match:
        very_mild = re.search(r"(really|very|super|bahut) mild|no spice|non spicy|bland|bina mirch|^not spicy", match.group())
        request.max_spice = 1 if very_mild else 2
        text = re.sub(mild, " ", text)
    elif re.search(r"\b(extra|very|super|really|bahut|zyada) (spicy|teekha|tikha|hot)\b|\bspiciest\b", text):
        request.min_spice = 4
    elif re.search(r"\b(spicy|spicier|teekha|tikha|teekhi|masaledar|chatpata|chatpati|fiery)\b", text):
        request.min_spice = 3
    text = re.sub(r"\b(spicy|spicier|spiciest|teekha|tikha|teekhi|masaledar|chatpata|chatpati|fiery|mirch|extra)\b", " ", text)

    text = _avoid(text, request)

    # Diet. "veg" stays in the text as well, because "Veg Thali" is a dish name.
    veg_is_a_name = not re.search(r"\b(vegan|vegetarian|veggie|veggies|shakahari|pure)\b", text)
    if re.search(r"\bvegan\b", text):
        request.diet = "veg"
        request.avoid += [] if "dairy" in request.avoid else ["dairy"]
    elif re.search(r"\bnonveg\b", text):
        request.diet = "nonveg"
    elif re.search(r"\bjain\b", text):
        request.diet = "jain"
    elif re.search(r"\b(eggetarian|eggitarian)\b", text):
        request.diet = "eggetarian"
    elif re.search(r"\b(veg|vegetarian|veggie|veggies|shakahari)\b", text):
        request.diet = "veg"
    text = re.sub(r"\b(vegan|nonveg|jain|eggetarian|eggitarian|vegetarian|veggie|veggies|shakahari|pure)\b", " ", text)

    # Order of preference.
    if re.search(r"\b(?:most|sabse) (?:expensive|costly|mehn?ga|mehenga|pricey)\b|\b(?:costliest|priciest|fanciest|highest price)\b", text):
        request.sort = "price_high"
        text = re.sub(r"\b(?:most|sabse|costliest|priciest|fanciest|price)\b", " ", text)
    elif re.search(r"\b(cheap|cheaper|cheapest|sasta|saste|affordable|inexpensive|lowest price|expensive|costly|pricey|mehenga|mehnga)\b|\btoo much (?:money |for (?:me|that|this|it) )?(?:,|$)", text):
        request.sort = "price"
    elif re.search(r"\b(fast|faster|fastest|quick|quickest|quickly|asap|jaldi|urgent|hurry|soonest|too (?:slow|late|long))\b", text):
        request.sort = "eta"
    elif re.search(r"\b(best|top rated|highest rated|top|popular|famous|best rated|rated|best ?sellers?|most ordered)\b|\bwhat (?:do |does )?(?:most )?(?:people|others|everyone|everybody)\b", text):
        request.sort = "rating"
    text = re.sub(
        r"\b(cheap|cheaper|cheapest|sasta|saste|affordable|inexpensive|expensive|costly|pricey|mehenga|mehnga|lowest|slow|fast|faster|fastest|quickest|asap|jaldi|urgent|hurry|soonest|top|rated|highest|popular|famous)\b",
        " ", text,
    )  # fmt: skip

    # Cuisine and kind of meal.
    text = " " + " ".join(text.split()) + " "
    for phrase, cuisine in _CUISINE_PHRASES.items():
        if f" {phrase} " in text:
            request.cuisine = cuisine
            text = text.replace(f" {phrase} ", " ")
            break

    # "for two", "for 3 people"
    count = rf"(\d{{1,2}}|{'|'.join(_NUMBERS)})"
    who = "(?: of us| people| persons| log| friends| guests| kids| adults| colleagues)"
    for pattern in (rf"\bfor (?:the )?{count}{who}?\b", rf"\b(?:we are|we re|we r|there are|hum) (?:about )?{count}{who}?\b", rf"\b(?:party|family|group|team) of {count}\b", rf"\b{count}{who}\b"):
        match, text = _take(re.compile(pattern), text)
        if match:
            request.people = int(_NUMBERS.get(match.group(1), 0) or match.group(1))
            break

    each, text = _take(re.compile(rf"\b(?:dono |sab |both |all )*(?:(\d{{1,2}}|{'|'.join(_NUMBERS)}) (?:of )?each|(do|ek|teen|char) \2)\b"), text)

    _read_dishes(text, request)
    if veg_is_a_name and request.diet == "veg" and any(w in _MEAT for d in request.dishes for w in d.words):
        request.diet = None  # in "veg noodles and chicken" the "veg" belongs to the noodles
    if each and len(request.dishes) > 1:  # "dal and rice, two each"
        word = each.group(1) or each.group(2)
        for dish in request.dishes:
            dish.quantity = dish.quantity or (int(word) if word.isdigit() else _NUMBERS.get(word) or _SHY_NUMBERS.get(word))
    return request


_MEAT = {"chicken", "mutton", "fish", "prawn", "crab", "meat", "egg", "seafood"}


def _read_dishes(text: str, request: FoodRequest) -> None:
    def finish(dish: WantedDish) -> None:
        if dish.words:
            request.dishes.append(dish)
        else:
            request.unknown += dish.unknown
            if dish.quantity and request.number is None:
                request.number = dish.quantity

    for part in re.split(r",| and | aur | plus | with | or | ya | saath ", f" {text} "):
        tokens = part.split()
        # "1 dosa 1 idli" has no comma. A number starts the next dish, unless the list goes "dosa 2 idli 3".
        first_number = next((i for i, t in enumerate(tokens) if t.isdigit() or t in _NUMBERS), len(tokens))
        first_dish = next((i for i, t in enumerate(tokens) if _word(t) in _DISH_TOKENS), len(tokens))
        dish = WantedDish(words=[])
        for i, token in enumerate(tokens):
            following = _word(tokens[i + 1]) if i + 1 < len(tokens) else ""
            next_is_food = following in _UNITS or following in _DISH_TOKENS or following in _TAG_TOKENS
            if dish.words and (token.isdigit() or token in _NUMBERS):
                after = next((t for t in tokens[i + 1 :] if t not in _UNITS and t not in SIZES and t != "veg"), "")
                if _word(after) in _DISH_TOKENS:
                    count = int(token) if token.isdigit() else _NUMBERS[token]
                    if first_number > first_dish:
                        dish.quantity, count = count, None
                    finish(dish)
                    dish = WantedDish(words=[], quantity=count)
                    continue
            if token.isdigit():
                number = int(token)
                if next_is_food or following in ("veg", *SIZES) or number < 60:
                    dish.quantity = number
                elif request.max_price is None:  # "healthy food, 350" is money, not 350 plates
                    request.max_price = number
            elif token in _NUMBERS:
                dish.quantity = _NUMBERS[token]
            elif token in _SHY_NUMBERS and next_is_food:
                dish.quantity = dish.quantity or _SHY_NUMBERS[token]
            elif token in _UNITS:
                continue
            elif token in SIZES:
                request.size = token
            elif token in _CATEGORY_WORDS:
                if _CATEGORY_WORDS[token] not in request.categories:
                    request.categories.append(_CATEGORY_WORDS[token])
            elif token == "veg":
                continue
            else:
                word = _word(token)
                if word in _CATEGORY_WORDS and word not in _DISH_TOKENS:
                    request.categories.append(_CATEGORY_WORDS[word])
                elif word in _DISH_TOKENS or word in _TAG_TOKENS:
                    dish.words.append(word)
                elif word in _NOT_SOLD or word.rstrip("s") in _NOT_SOLD:
                    request.not_sold.append(word)
                elif word not in _FILLER and len(word) > 1:
                    dish.unknown.append(word)
        finish(dish)


_HINGLISH = set(
    """
    mujhe mujhko chahiye chahie kuch kuchh khana khaana khane khao mangwa mangwao mangao mangana manga karo kardo karna
    hai hain hoon nahi nahin aur bhai yaar teekha tikha meetha sasta jaldi kahan kab kya kyun mein ke ki ka ko wala wali
    haan thoda bahut accha acha achha badhiya theek thik abhi aaj rehne hatao badlo dikhao lao dedo bina andar mera mere
    meri iska iski isko phir wahi khilao bhookh bhook lagi kar chalega bolo batao
    """.split()
)


def is_hinglish(raw: str) -> bool:
    """Decides which language Genie answers in."""
    if re.search(r"[\u0900-\u097f]", raw or ""):
        return True
    tokens = re.findall(r"[a-z]+", (raw or "").lower())
    hits = sum(t in _HINGLISH for t in tokens)
    return hits >= 2 or (hits == 1 and len(tokens) <= 3)
