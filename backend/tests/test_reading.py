import json
from pathlib import Path

import pytest

from app.commerce.language import BASE_DISHES, is_hinglish, normalise, read_request
from app.genie.understand import understand


@pytest.mark.parametrize(
    "text, expected",
    [
        ("order something spicy under ₹300 that arrives in 30 minutes, no peanuts, I'm vegetarian", {"min_spice": 3, "max_price": 300, "max_minutes": 30, "avoid": ["peanut"], "diet": "veg"}),
        ("do paneer biryani 300 ke andar, bina moongphali", {"dish": "paneer biryani", "quantity": 2, "max_price": 300, "avoid": ["peanut"]}),
        ("पनीर बिरयानी दो प्लेट, तीखा, ३०० रुपये के अंदर", {"dish": "paneer biryani", "quantity": 2, "min_spice": 3, "max_price": 300}),
        ("chicken biryani for two", {"dish": "chicken biryani", "people": 2}),
        ("cheap panner biriyani", {"dish": "paneer biryani", "sort": "price"}),
        ("under 30 minutes and under 200 rupees", {"max_minutes": 30, "max_price": 200}),
        ("2 veg thalis under ₹1,500", {"dish": "thali", "quantity": 2, "max_price": 1500}),
        ("no spicy food", {"max_spice": 2}),
        ("not too spicy chicken curry", {"dish": "chicken curry", "max_spice": 2}),
        ("nothing with nuts or milk", {"avoid": ["peanut", "tree_nut", "dairy"]}),
        ("gluten-free south indian breakfast", {"cuisine": "South Indian", "avoid": ["gluten"]}),
        ("I want pizza", {"not_sold": ["pizza"]}),
        ("large masala dosa from dosa junction 97", {"dish": "masala dosa", "size": "large", "restaurant": "dosa junction 97"}),
        ("isko hatao aur idli sambar daalo", {"dish": "idli sambar"}),
        ("please don't send me anything with prawns", {"avoid": ["shellfish"], "dish": None}),
        ("should not have any nuts in it", {"avoid": ["peanut", "tree_nut"]}),
        ("skip the onions", {"avoid_words": ["onion"]}),
        ("veg hakka noodles and kung pao chicken", {"diet": None}),  # "veg" is part of a name here
        ("veg biryani", {"diet": "veg"}),
        ("order me lunch within my budget", {"my_budget": True}),
        ("we're 4 friends watching the match, need chicken biryani for all of us, max 1500", {"dish": "chicken biryani", "people": 4, "max_price": 1500}),
        ("dinner for a family of 5", {"people": 5}),
        ("my partner will finish work and carry the paper to Hyderabad", {"dish": None, "categories": []}),  # real words, not typos
        ("something medium spicy", {"dish": None}),
        ("NOTHING SPICY PLEASE. CHICKEN.", {"max_spice": 2, "min_spice": None}),
        ("something crispy", {"categories": ["crispy"]}),
        ("aloo paratha x2", {"dish": "aloo paratha", "quantity": 2}),
    ],
)  # fmt: skip
def test_food_requests(text, expected):
    request = read_request(text)
    found = {
        "dish": request.dishes[0].text if request.dishes else None,
        "quantity": request.dishes[0].quantity if request.dishes else None,
        **{k: getattr(request, k) for k in expected if hasattr(request, k)},
    }
    assert {k: found[k] for k in expected} == expected


@pytest.mark.parametrize(
    "text, dishes",
    [
        ("1 masala dosa 1 rava upma 2 medu vada", [("masala dosa", 1), ("rava upma", 1), ("medu vada", 2)]),
        ("masala dosa 2 idli sambar 3", [("masala dosa", 2), ("idli sambar", 3)]),
        ("2 plates dosa 1 plate idli", [("dosa", 2), ("idli", 1)]),
        ("dal makhani aur jeera rice, dono do do", [("dal makhani", 2), ("jeera rice", 2)]),
        ("butter chicken and jeera rice, two each", [("butter chicken", 2), ("jeera rice", 2)]),
    ],
)  # fmt: skip
def test_lists_with_numbers(text, dishes):
    assert [(d.text, d.quantity) for d in read_request(text).dishes] == dishes


@pytest.mark.parametrize("vague", ["something nice", "I'm hungry", "order food", "food", "make it two", "order lunch"])
def test_vague_requests_give_nothing_to_search_with(vague):
    assert not read_request(vague).says_something_about_food


@pytest.mark.parametrize("text, hindi", [("bhai kuch teekha khana hai", True), ("मुझे डोसा चाहिए", True), ("something spicy please", False), ("masala dosa", False)])
def test_language(text, hindi):
    assert is_hinglish(text) is hindi


CONVERSATION = json.loads((Path(__file__).parent / "conversation.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("case", CONVERSATION, ids=lambda c: c["say"])
def test_what_the_user_means(case):
    turn = understand(case["say"], case.get("waiting"), case.get("options", False), case.get("cart_empty", True))
    assert turn.kind == case["means"]
    if "number" in case:
        assert turn.number == case["number"]
    if "target" in case:
        assert turn.target == case["target"]
    if "topic" in case:
        assert turn.topic == case["topic"]


@pytest.mark.parametrize("word", ["मत", "लेकिन", "रुको", "झकास", "வேண்டாம்", "না", "ਨਹੀਂ", "不要", "нет", "لا", "όχι", "ない"])
def test_no_word_disappears(word):
    """Hindi speech arrives in Devanagari. When an unknown word was dropped, "cancel it" lost its verb and became a yes."""
    assert normalise(f"ok {word}").split() != ["ok"]
    assert understand(f"yes {word}", "confirm", False, False).kind != "yes"
    assert understand(f"{word} yes", "confirm", False, False).kind != "yes"


def test_every_dish_can_be_said_in_hindi():
    """What a browser writes down when somebody says these dishes in Hindi."""
    spoken = {
        "आलू पराठा": "Aloo Paratha", "भेल पूरी": "Bhel Puri", "बटर चिकन": "Butter Chicken", "चेट्टीनाड चिकन": "Chettinad Chicken",
        "चिकन काठी रोल": "Chicken Kathi Roll", "चिली पनीर": "Chilli Paneer", "चॉकलेट ब्राउनी": "Chocolate Brownie", "छोले भटूरे": "Chole Bhature",
        "केकड़ा मसाला": "Crab Masala", "दाबेली": "Dabeli", "दाल मखनी": "Dal Makhani", "अंडा बिरयानी": "Egg Biryani", "एग फ्राइड राइस": "Egg Fried Rice",
        "फिश फ्राई": "Fish Fry", "फ्रूट कस्टर्ड": "Fruit Custard", "ग्रिल्ड चिकन बाउल": "Grilled Chicken Bowl", "गुलाब जामुन": "Gulab Jamun",
        "हैदराबादी चिकन बिरयानी": "Hyderabadi Chicken Biryani", "इडली सांभर": "Idli Sambar", "जीरा राइस": "Jeera Rice", "कढ़ाई पनीर": "Kadai Paneer",
        "कुंग पाओ चिकन": "Kung Pao Chicken", "लेमन राइस": "Lemon Rice", "मसाला डोसा": "Masala Dosa", "मेदु वड़ा": "Medu Vada",
        "मिलेट खिचड़ी": "Millet Khichdi", "मटन बिरयानी": "Mutton Biryani", "मैसूर मसाला डोसा": "Mysore Masala Dosa", "पनीर बिरयानी": "Paneer Biryani",
        "पनीर बटर मसाला": "Paneer Butter Masala", "पनीर टिक्का सलाद": "Paneer Tikka Salad", "पानी पूरी": "Pani Puri", "पाव भाजी": "Pav Bhaji",
        "मूंगफली चिक्की": "Peanut Chikki", "झींगा करी": "Prawn Curry", "क्विनोआ सलाद": "Quinoa Salad", "रसमलाई": "Rasmalai", "रवा उपमा": "Rava Upma",
        "रोगन जोश": "Rogan Josh", "शेजवान फ्राइड राइस": "Schezwan Fried Rice", "स्प्राउट्स चाट": "Sprouts Chaat", "वड़ा पाव": "Vada Pav",
        "वेज दम बिरयानी": "Veg Dum Biryani", "वेज हक्का नूडल्स": "Veg Hakka Noodles", "वेज मंचूरियन": "Veg Manchurian", "वेज थाली": "Veg Thali",
    }  # fmt: skip
    assert set(spoken.values()) == set(BASE_DISHES)
    for words, dish in spoken.items():
        understood = read_request(words).dishes
        assert understood and set(dish.lower().split()) - {"veg", "hyderabadi"} <= set(understood[0].words), words


@pytest.mark.parametrize("text, limit", [("kuch teekha teen sau ke andar", 300), ("biryani dhai sau tak", 250), ("under three hundred rupees", 300), ("तीन सौ रुपये के अंदर पनीर", 300), ("ek hazaar tak thali", 1000), ("sau rupaye ke andar snack", 100)])  # fmt: skip
def test_hundreds_in_words(text, limit):
    assert read_request(text).max_price == limit


@pytest.mark.parametrize(
    "text, allergens",
    [
        ("I have a peanut and dairy allergy", "peanut dairy"), ("my son has egg, soy and peanut allergies", "egg soy peanut"), ("gluten and dairy free", "gluten dairy"),
        ("do you have gluten free options", "gluten"), ("dairy, egg & gluten free lunch", "dairy egg gluten"), ("allergic to peanuts and dairy", "peanut dairy"),
        ("allergies: egg, soy", "egg soy"), ("food allergy: shellfish", "shellfish"), ("मूंगफली और दूध से एलर्जी है", "peanut dairy"), ("peanut aur soya se allergy hai", "peanut soy"),
        ("penut allergy", "peanut"), ("I have a diary allergy", "dairy"), ("allergic to shelfish", "shellfish"), ("gluten-free, dairy-free pasta", "gluten dairy"),
        ("shellfish allergy, prawn curry", "shellfish"), ("egg biryani, peanut allergy", "peanut"), ("I love egg biryani but I'm allergic to soy", "soy"),
        ("allergic to sesame", "sesame"), ("I have a kiwi and mustard allergy", "kiwi mustard"), ("no allergies", ""), ("free delivery paneer", ""),
    ],
)  # fmt: skip
def test_allergies_in_every_word_order(text, allergens):
    """ "Peanut and dairy allergy" once kept only the dairy, and then searched for a dish with peanut."""
    request = read_request(text)
    assert set(request.avoid) == set(allergens.split())
    assert not any(word in ("peanut", "dairy", "gluten", "soy") for dish in request.dishes for word in dish.words)


def test_a_yes_must_be_the_whole_message():
    for almost in ("yes but make it two", "yes and add a dosa", "ok what about biryani", "sure, is it spicy?"):
        assert understand(almost, "confirm", False, False).kind != "yes", almost
