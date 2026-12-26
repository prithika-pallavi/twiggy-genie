"""Works out what the user means in a conversation: a yes, an edit, a question or a new order.

language.py reads food words. This file reads intentions. Both are plain rules, so the same message always gets the
same reading. When no rule fits, Genie may ask an LLM (see llm.py), which fills in this same Turn object.
"""

import re
from dataclasses import dataclass, field

from app.commerce.language import _NO_ALLERGIES, _NUMBERS, FoodRequest, normalise, read_request
from app.commerce.safety import ALLERGEN_WORDS


@dataclass
class Turn:
    """One message, understood. kind is one of the names in the actions table in agent.py."""

    kind: str
    food: FoodRequest = field(default_factory=FoodRequest)
    target: str = ""  # words that point at something already in the cart, such as "the paneer"
    number: int | None = None
    adding: bool = False  # "also", "add": keep what is in the cart
    order_id: str | None = None
    topic: str = ""  # for questions about a dish
    reply: str = ""  # only set by the LLM, for small talk
    parts: list["Turn"] = field(default_factory=list)  # "make the idli two and drop the dosa" has two parts


_YES = {
    "yes", "y", "yeah", "yep", "yup", "yess", "sure", "ok", "okay", "okey", "confirm", "confirmed", "proceed", "haan", "han",
    "haa", "ha", "ji", "bilkul", "theek", "thik", "perfect", "alright", "absolutely", "definitely", "pakka",
}  # fmt: skip
_YES_PHRASES = (
    "go ahead", "place it", "place the order", "place order", "place my order", "order it", "do it", "book it", "buy it", "get it", "sounds good",
    "looks good", "bhej do", "send it", "kar do", "kardo", "mangwa do", "manga do", "order kar do", "order kar lo", "le lo", "manga lo", "mangwa lo", "kar lo", "set it up", "that works", "i confirm", "go for it", "lets do it", "chalo theek",
)  # fmt: skip
_YES_FILLER = {
    "please", "pls", "plz", "it", "the", "order", "my", "do", "kar", "karo", "de", "now", "that", "this", "good", "go", "ahead", "place", "hai",
    "chalo", "chalega", "bhai", "yaar", "i", "am", "thanks", "thank", "you", "for", "me", "sounds", "looks", "great", "abhi",
    "bhej", "bhejo", "bhijwa", "send", "genie", "again", "both", "times", "also", "mangwa", "manga", "book", "get", "buy", "works", "lets", "s", "let", "done",
    "fine", "anyway", "le", "lo", "set", "up", "with", "all", "right", "so", "m", "im",
}  # fmt: skip
_NO = {"no", "n", "nope", "nah", "nahi", "nahin", "na", "mat", "stop", "dont", "don", "never", "rehne", "rahne", "skip", "not", "cancel", "nothing", "none"}
_NO_FILLER = {
    "thanks", "thank", "you", "do", "t", "it", "the", "order", "please", "now", "mind", "leave", "karo", "kar", "want", "i", "that",
    "this", "yet", "wait", "hold", "on", "bhai", "yaar", "rehne", "de", "later", "place", "genie", "anymore", "chahiye",
    "m", "am", "im", "s", "good", "fine", "all", "need", "abhi", "aaj", "ab", "bas", "ji", "theek", "thik", "hai",
    "keep", "them", "else", "of", "these", "more",
}  # fmt: skip
_NO_PHRASES = ("i m good", "im good", "i am good")
_PRAISE = {
    "great", "nice", "cool", "awesome", "amazing", "excellent", "superb", "brilliant", "loved", "love", "delicious", "yummy", "tasty", "best",
    "lovely", "wonderful", "fantastic", "wow", "lol", "haha", "mast", "badhiya", "badiya", "zabardast", "shandar", "kamaal",
}  # fmt: skip
_PRAISE_FILLER = {
    "that", "it", "this", "you", "the", "is", "was", "s", "are", "re", "were", "so", "very", "really", "just", "oh", "genie", "good", "job", "work", "well",
    "done", "ekdum", "khana", "tha", "hai", "ho", "tum", "bhai", "yaar", "thanks", "thank", "a", "an", "i", "my", "ok", "okay", "and", "one", "order", "service", "app", "bahut",
}  # fmt: skip

_N = rf"(\d{{1,2}}|{'|'.join(_NUMBERS)}|do|das|char)"
_HINDI_NUMBERS = {"do": 2, "das": 10, "char": 4}
_ORDINALS = {
    "first": 0, "1 st": 0, "pehla": 0, "pehli": 0, "second": 1, "2 nd": 1, "doosra": 1, "dusra": 1, "doosri": 1, "dusri": 1,
    "third": 2, "3 rd": 2, "teesra": 2, "tisra": 2, "fourth": 3, "4 th": 3, "fifth": 4, "5 th": 4, "last": -1, "aakhri": -1,
}  # fmt: skip

_RULES = {
    "address": r"\b(change|update|set|different|new|galat)\b.*\b(address|location|city|pata)\b|\b(deliver|send|bhejo)\b (?:it |this |the order )?(?:to|at)\b",
    "profile": r"\b(change|update|set|switch|remove|delete|turn off|ignore)\b.*\b(diet|allergy|allergies|allergen|allergens|budget|profile|preferences)\b"
    r"|\b(not|no longer|nahi) (allergic|vegetarian|veg|jain)\b|\bi (now eat|eat|started eating) (meat|nonveg|chicken|egg|eggs)\b",
    "their_menu": r"\bwhat else\b.*\b(?:they|there|them|place|restaurant)\b|\banything else (?:from|at|on) (?:them|there|their|the same|this|that)\b|\baur kya (?:hai|milega|milta|kya)\b"
    r"|\b(?:from|at) the same (?:place|restaurant)\b|\b(?:usi|same) (?:place|restaurant|jagah) se\b|\b(?:their|unka|full) menu\b",
    "clear": r"\b(clear|empty|reset)\b.*\b(cart|basket|everything|all)\b|\bstart (?:over|again|fresh)\b|\bsab (?:hatao|hata do|nikal do)\b|\bcart khali\b|\bremove (?:everything|all)\b",
    "cart": r"\b(show|view|see|what s|what is|whats|check|open|dikhao)\b.*\b(cart|basket)\b|\b(cart|basket) (?:dikhao|mein kya|me kya)\b|^ (?:my )?(?:cart|basket) $",
    "usual": r"\b(usual|usuals|reorder|hamesha|hameshaa)\b|\bsame (?:thing |one |food |order )?as (?:last|before|always|yesterday)\b|\b(?:last|previous|pichla|pichli) (?:order|time|baar)\b"
    r"|\border again\b|\brepeat\b|\bphir se wahi\b|\bwahi (?:wala|jo)\b|\bsame (?:thing |one |order |food |dish )?again\b|\bagain the same\b",
    "suggest": r"\b(suggest|recommend|surprise)\b|\b(?:you (?:choose|pick|decide)|your choice|up to you|kuch bhi|tum batao|aap batao)\b|\bwhat (?:should|can|do) (?:i|we|you) (?:eat|order|get|have|recommend|suggest)\b|\bwhat ?s good\b|\bwhat is good\b"
    r"|\bkya (?:khau|khaun|khaye|khaaye|mangau|mangaun|order karu)\b|\bany (?:ideas|suggestions|recommendations)\b|\bsuggestions?\b",
    "another": r"\b(?:something|anything|someplace|somewhere) else\b|\b(?:other|more|different|another|aur|dusre|doosre) (?:options?|dishes|dish|one|places?|restaurants?|choices?)\b"
    r"|\bshow (?:me )?(?:more|others?|another)\b|\baur (?:dikhao|batao)\b|\bkuch aur\b|\bkoi aur\b|\bwhat else\b|\bnot this\b",
    "checkout": r"\b(checkout|check out|finali[sz]e|pay|bill)\b|\b(?:place|confirm|complete) (?:the |my |this )?order\b|\border (?:now|karo|kar do|this|these)\b|\bthat s (?:all|it)\b|\bthats (?:all|it)\b|\bbas itna\b|\bpreview\b",
    "places": r"\b(?:which|what|kaun ?se|kaunse|show|list|any|open|nearby|all)\b.*\brestaurants?\b|\brestaurants? (?:near|nearby|open|around|in|list|dikhao|khule)\b|\b(?:what|which) places\b|\bplaces (?:near|open|around)\b|^ restaurants? $",
    "browse": r"\b(show|list|browse|dikhao|which|options for|got any|is there|are there|do you have|menu|kya kya|popular|best ?sellers?|most ordered|famous)\b|\bwhat (?:do |does )?(?:most )?(?:people|others|everyone|everybody)\b|\bwhat (?:all|do you have|have you got|are the|kinds? of)\b",
    "diet": r"^ (?:i am|i m|im|main|we are|we re|hum) (?:a |an |pure |strictly |strict |totally )*(?:veg|vegetarian|jain|vegan|eggetarian)(?: hoon| hu| hai| hain| person| only| ,)* $",
    "help": r"^ (?:help|help me|menu|how does (?:this|it) work|what can you do|what do you do|who are you|kya kar sakte ho|tum kaun ho) $",
    "greet": r"^ (?:hi+|hello+|hey+|namaste|namaskar|hola|yo|good (?:morning|afternoon|evening)|kaise ho|how are you|whats up)(?: (?:genie|there|bhai|yaar|ji|,|how are you))* $",
    "thanks": r"^ (?:ok |okay |great |perfect |, )*(?:thanks|thank you|thankyou|thx|shukriya|dhanyavad|dhanyawad)(?: (?:genie|so much|a lot|bhai|yaar|you|,))* $",
}  # fmt: skip
_RULES = {kind: re.compile(rule) for kind, rule in _RULES.items()}

# ---------------------------------------------------------------- orders that are already placed

_CANCEL = re.compile(r"\bcancel(?:led|ling|lation)?\b")
_KEEP_IT = re.compile(r"\b(?:don t|dont|do not|never|not|no need to)(?: \w+){0,2} cancel\b|\bmat cancel\b|\bcancel (?:mat|nahi|nahin|na)\b")
_MAY_I = re.compile(r"\b(?:can|could|may|should) (?:i|we)\b|\btoo late\b|\bpossible\b|\bhow (?:do|can|to)\b|\bif\b|\bsak(?:ta|te|ti)\b|\bho jayega\b")
_SECOND_THOUGHTS = re.compile(  # nobody said "cancel", so Genie asks before it cancels anything
    r"\bchang(?:e|ed|ing) (?:my|our) mind\b|\bmood change\b|\bby mistake\b|\baccident(?:ally)?\b|\bgalti se\b"
    r"|\border(?:ed)? (?:the |a )?wrong\b|\bwrong (?:order|thing|one)\b|\b(?:stop|hold|call off) (?:the |my |this |that )?order\b"
    r"|\b(?:don t|dont|do not|no longer) (?:want|need|send|deliver|make|cook|bring) (?:it|this|that|(?:the|my) (?:food|order))\b"
    r"|\b(?:mujhe|ab|order) (?:ab |ye |yeh |wo )*nahi chahiye\b"
)
_PROBLEM = re.compile(
    r"\b(?:refund|money back|paise? wapas|paisa wapas|complain\w*|customer (?:care|support|service)|human|real person)\b"
    r"|\b(?:was|were|came|arrived|reached|got|tha|thi|aaya|aayi) (?:\w+ ){0,2}(?:cold|stale|spoil\w*|rotten|burnt|raw|awful|terrible|horrible|disgusting|thanda|thandi|kharab|basi)\b"
    r"|\b(?:got|received|sent|delivered|brought) .{0,12}\bwrong\b|\bwrong (?:\w+ )?(?:delivered|came|received|aaya)\b|\b(?:item|items|dish|dishes) (?:\w+ )?missing\b|\bmissing (?:item|items|dish)\b"
)
_TRACK = re.compile(  # says itself that it is about an order
    r"\b(?:track|tracking|status)\b|\border (?:details?|id|number|update|history)\b|\b(?:any|got any) (?:updates?|news)\b"
    r"|\bwhere(?: is| s| are)? (?:my |the )?(?:order|food|delivery|rider|driver)\b|\b(?:kahan|kaha|kidhar) (?:hai|tak|pahuncha|aaya)\b|\bkab (?:tak|aayega|ayega|aaega|milega|pahunchega)\b"
    r"|\bhas my (?:order|food)\b|\b(?:did|has|have) (?:they|it|he|she|the (?:restaurant|food|rider))\b.{0,24}\b(?:accept|start|cook|leave|left|arriv|reach|ready|deliver|pick)"
    r"|\b(?:my|all|past|previous|old|earlier|recent|purane|pichle) (?:my |past |previous |old |recent )?orders\b"
    r"|\bwhat (?:did|have) (?:i|we) (?:just )?order(?:ed)?\b|\bwhat (?:was|is|s) my (?:last |latest |current )?order\b|\bmaine kya order\b|\border (?:ka|mein) kya\b"
)
_TRACK_IT = re.compile(  # only with nothing on the table, because "it" could also be the dish there
    r"\bwhere(?: is| s| are)? (?:it|they|you)\b|\bwhere (?:is|s|are) my\b|\bhow (?:far|close|much longer|long now|long more|much more time)\b|\bstill (?:waiting|nothing|not here)\b"
    r"|\bhow (?:long|much time)\b.*\b(?:order|food|left|reach|arrive)\b|\bis (?:it|(?:my|the) .{2,30}) (?:ready|cooked|here|coming|on (?:the|its) way|close|near|late|delivered)\b"
    r"|\bwhen(?: is| s| will| are)? (?:it|they|(?:my|the) .{2,30}) (?:com|arriv|reach|due|here|get here|be here)|\b(?:so|too|very) long\b|\btaking (?:long|forever|ages|time)\b"
    r"|\b(?:order|food|khana|delivery) (?:is |s |was )?(?:so |very |too |really |running |still )*(?:late|delayed)\b|^ (?:it s|its|it is) (?:so |very |really |too |still |running )*late(?: now| yaar| bhai| ,)* $"
    r"|\b(?:hasn t|has not|not|didn t|did not|never|nahi|nahin)(?: yet)? (?:arrived?|come|reach(?:ed)?|delivered|received?|aaya|aya|mila|pahuncha)\b|\b(?:didn t|haven t|not|never) (?:get|got|receive|received|gotten) (?:my|the) (?:food|order)\b"
    r"|\bwhat(?: s| is| has)? (?:happening|going on|up|happened) (?:with|to) (?:my |the )?(?:order|food)\b|\bkya hua\b|\b(?:aa raha|aa rahi|nikla|nikal gaya|pahuncha|aaya) (?:hai )?(?:kya|ya nahi|na)\b"
    r"|\b(?:show|see|view|check|open)\b.{0,8}\b(?:my|the|last|latest|current) order\b|\border dikhao\b|^ (?:my|mera|meri) (?:last |latest )?order(?: please| ,)* $|\bupdate (?:me|please)\b|\border ka kya\b"
    r"|^ (?:please |can you |bhai )*(?:hurry(?: up)?|jaldi (?:karo|bhejo|lao)|speed (?:it )?up)(?: please| bhai| yaar| ,)* $"
)
_CHANGE_IT = re.compile(r"\b(?:change|modify|edit|alter|badal\w*)\b.{0,12}\border\b|\badd (?:something |more |stuff )?(?:more )?to (?:my |the |that |this )?order\b")
_LATE = re.compile(
    r"\b(?:late|delayed|waiting|forever|ages|hasn t|haven t|has not|didn t|did not|never|nahi|nahin|still (?:not|nothing))\b|\b(?:so|too|very) long\b|\bnot (?:yet )?(?:arrived|come|here|reached|delivered)\b"
)
_RIDER = re.compile(r"\b(?:rider|driver|delivery (?:boy|guy|man|person|partner))\b|\bwho (?:is |s )?(?:delivering|bringing)\b")
_REACH_RIDER = re.compile(r"\b(?:call|ask|tell|number|phone|contact|message|hurry|faster|speed|jaldi|who|name|bolo|kaho|speak|talk)\b")


def _about_an_order(text: str, raw: str, waiting_for: str | None, cart_empty: bool) -> Turn | None:
    """Returns None if this is not about an order that exists already."""
    found = re.search(r"\bTW-[2-9A-HJ-NP-Z]{8}\b", raw.upper())
    turn = Turn("track", food=read_request(text), order_id=found.group() if found else None)
    names_food = bool(turn.food.dishes or turn.food.not_sold)

    if waiting_for in ("cancel", "which_order") and not turn.order_id:
        if _KEEP_IT.search(text) or re.search(r"\b(?:keep|no|nahi|nope|rehne)\b", text):
            return Turn("no")
        if waiting_for == "cancel" and _CANCEL.search(text) and not names_food:
            return Turn("yes")
    if waiting_for == "which_order" and not turn.order_id:
        if re.search(r"\b(?:both|all|dono|sab)\b", text):
            return Turn("cancel_order", topic="all")
        place = next((i for word, i in _ORDINALS.items() if f" {word} " in text), None)
        digit = re.search(r"^ (?:option |number )?(\d) $", text)
        if place is not None or digit:
            return Turn("cancel_order", number=place if place is not None else int(digit.group(1)) - 1)
        if (turn.food.dishes or turn.food.restaurant) and not _ADDS.search(text):  # "the dosa"
            return Turn("cancel_order", food=turn.food)

    if _CANCEL.search(text) and (cart_empty or turn.order_id or " order " in text):
        turn.kind = "cancel_order"
        a_question = _MAY_I.search(text) or ("?" in raw and not re.search(r"\b(?:can|could|will|would) you\b", text))
        talking_of_something_else = waiting_for not in (None, "cancel", "which_order") and " order " not in text and not turn.order_id
        if _KEEP_IT.search(text):
            turn.kind, turn.topic = "track", "keep"
        elif a_question or talking_of_something_else:
            turn.topic = "ask"
        return turn
    if _PROBLEM.search(text):
        return Turn("problem")
    if turn.order_id:
        return turn
    if cart_empty and waiting_for in (None, "cancel", "which_order") and not names_food and _SECOND_THOUGHTS.search(text):
        turn.kind, turn.topic = "cancel_order", "ask"
        return turn
    if cart_empty and not names_food and _CHANGE_IT.search(text):
        turn.topic = "change"
        return turn

    if _RIDER.search(text) and not names_food:
        turn.topic = "rider" if _REACH_RIDER.search(text) else ""
        return turn
    mine = cart_empty and re.search(r"\bmy\b", text)  # "where is my dosa" is about an order, "where is dosa sold" is not
    if (_TRACK.search(text) or (cart_empty and _TRACK_IT.search(text))) and (mine or not (names_food or turn.food.says_something_about_food)):
        if re.search(r"\borders\b|\bhistory\b", text):
            turn.topic = "history"
        elif re.search(r"\b(?:hurry|speed|jaldi)\b", text):
            turn.topic = "rider"
        elif re.search(r"\bwhat\b.*\border|\bkya\b.*\border|\border (?:ka|mein) kya\b", text) and "happen" not in text and "going on" not in text and "hua" not in text:
            turn.topic = "what"
        elif _LATE.search(text):
            turn.topic = "late"
        return turn
    return None

_SWAP = re.compile(
    r"\b(?:swap|replace|exchange|switch|change|badal do|badlo)\b (?:the |my |this |that )?(?P<old>.*?) (?:for|with|to|by|se) (?P<new>.+)"
    r"|(?P<new2>.+?) (?:instead of|ki jagah|in place of) (?:the |my |this |that )?(?P<old2>.+)"
    r"|\binstead of (?:the |my )?(?P<old3>.*?) (?:get|give|add|i want|give me|get me|make it|,) (?P<new3>.+)"
    r"|(?P<old4>.+?) (?:hatao|hata do|hata ke|nikal do) (?:aur |, |and )?(?P<new4>.+?) (?:daalo|dalo|daal do|add karo|kar do|laga do|lagao|le lo|do)\b"
)
_REMOVE = re.compile(r"\b(?:remove|delete|drop|take (?:out|off)|get rid of|scrap|cancel)\b (?P<a>.*)|(?P<b>.*) (?:hatao|hata do|nikal do|nikalo|hata de)\b")
_MAKE_IT = re.compile(
    rf"\bmake (?:it|that|them|this|those|the (?P<what>.*?)|(?P<what2>[a-z ]+?)) (?:to |into )?{_N}\b"
    rf"|\b{_N} (?:kar do|kardo|kar de|kar dena|karo|plate kar do)\b|\b(?:only|just|sirf|bas) {_N}\b|\b(?:i want|need|give me|get me|get|want) {_N}(?: of (?:it|them|those|these|that))?(?: please)? $"
    rf"|^ {_N}(?: of (?:it|them|those|these|that)| plates?| please| portions?)* $|\bquantity (?:to |of )?{_N}\b"
    rf"|\b{_N} (?:is|are|will be|would be|ll be|s) (?:enough|fine|ok|okay|good|plenty)\b|\b{_N} (?:kaafi|bas|hi chahiye|will do)\b"
)
_MORE = re.compile(rf"\b(?:{_N} more|another|one more|ek aur|aur ek|{_N} aur)\b(?P<what>.*)")
_LESS = re.compile(
    rf"\b(?:reduce|decrease|cut|lower)\b (?:it |that |them |the quantity |the number )?(?:by )?{_N}\b|\b{_N} (?:less|fewer|kam)\b|\b(?:remove|take off|minus) (?:just |only )?{_N}(?: of (?:them|those|it))? $"
)
_WAIT = re.compile(
    r"^ (?:ok |okay |please |wait |hmm |, )*(?:hold on|hang on|wait|ruko|ruk|thehro|let me (?:think|check|see|ask)|(?:one|ek|a|just a|give me a) (?:sec|second|moment|minute|min))(?: (?:please|yaar|bhai|a|one|sec|second|minute|moment|,))* $"
)
_DOUBLE = re.compile(r"\bdouble (?:it|that|the order|this|up)?\b")
_ABOUT = {
    "spice": r"\b(how spicy|is (?:it|this|that) (?:very |too )?(?:spicy|hot)|spice level|teekha hai kya|kitna teekha)\b",
    "allergens": r"\b(?:does|do|is|are|any|kya) (?:it|this|that|they|there|isme|ismein|iss mein)\b.*\b(?:have|contain|has|with|in it|any|hai)\b|\ballergens?\b|\bwhat s in (?:it|this)\b|\bisme .* hai\b",
    "why": r"\bwhy (?:this|that|did you|is it|sweet)\b|\bkyu+n?\b",
    "price": r"\b(how much|price|cost|kitne ka|kitna|total)\b",
    "time": r"\b(how long|how soon|how much time|when will|delivery time|eta|kitni der|kitna time|kab tak)\b",
    "rating": r"\b(rating|reviews?|is (?:it|this|that) (?:any )?good|kaisa hai)\b",
    "veg": r"\bis (?:it|this|that) (?:pure )?(?:veg|vegetarian|jain|nonveg)\b",
}  # fmt: skip
_ABOUT = {topic: re.compile(rule) for topic, rule in _ABOUT.items()}
_RARE_ALLERGENS = set(  # understood as an answer on their own. After "allergic to", any word is
    """
    sesame til mustard sarson rai kiwi corn makka mushroom mushrooms coconut nariyal tomato tamatar banana kela strawberry strawberries besan chickpeas oats
    onion garlic pyaz lehsun ginger adrak cinnamon capsicum brinjal baingan potato msg ajinomoto celery pineapple mango citrus papaya haldi turmeric sulphites
    """.split()
)
_WANTS_FOOD = re.compile(
    r"\b(order|eat|hungry|food|khana|khaana|something|anything|kuch|bhook|bhookh|lunch|dinner|meal|snack|crave|craving|want|get|send|mangao|mangwao|mangwa|chahiye|deliver|starving)\b"
)


def _number(word: str | None) -> int | None:
    if not word:
        return None
    return int(word) if word.isdigit() else _NUMBERS.get(word) or _HINDI_NUMBERS.get(word)


def _is_food_word(word: str) -> bool:
    return word in ALLERGEN_WORDS or bool(read_request(word).dishes)


def _strip_the(words: str) -> str:
    return re.sub(r"^(?:the|my|this|that|a|an) ", "", words.strip())


def _is(text: str, core: set[str], filler: set[str], phrases: tuple[str, ...] = ()) -> bool:
    """True only if the whole message says this. "Yes but make it two" is an edit, not a yes."""
    tokens = [t for t in text.split() if t != ","]
    if not tokens or len(tokens) > 8 or not all(t in core or t in filler for t in tokens):
        return False
    return any(t in core for t in tokens) or any(f" {p} " in f" {' '.join(tokens)} " for p in phrases)


def understand(
    raw: str, waiting_for: str | None = None, has_options: bool = False, cart_empty: bool = True, total: int | None = None
) -> Turn:
    text = normalise(raw)
    if waiting_for == "confirm" and total:  # "yes, ₹3,410 is fine" repeats the total. It is not a new limit.
        text = re.sub(rf" (?:for )?(?:rs )?{total} (?:rs |rupees )?(?:is )?", " ", text)
    if "👍" in raw and not text.strip():
        return Turn("yes")
    hindi_count = re.match(rf"^ (?:do (?=do ))?{_N} (?:kar do|kardo|kar de|kar dena) $", text)  # "do kar do" is "make it two"
    if hindi_count:
        return Turn("quantity", number=_number(hindi_count.group(1)))
    if about_order := _about_an_order(text, raw, waiting_for, cart_empty):
        return about_order
    if _KEEP_IT.search(text) and not cart_empty:  # "don't cancel" keeps the preview open. It is not a yes
        return Turn("wait")
    if _is(text, _NO, _NO_FILLER, _NO_PHRASES):
        return Turn("no")
    if question := _question_about_a_dish(text):
        return question
    if waiting_for == "allergy":  # Genie just asked "What are you allergic to?"
        if text.strip() in ("nothing", "none", "nil", "kuch nahi"):
            return Turn("vague")
        named = [a for word in text.split() for a in ALLERGEN_WORDS.get(word, [word] if word in _RARE_ALLERGENS else ())]
        if named:
            return Turn("allergy", food=FoodRequest(avoid=list(dict.fromkeys(named)), has_allergy=True))
    if _NO_ALLERGIES.search(text) and len(text.split()) <= 6 and not read_request(text).says_something_about_food:
        return Turn("vague")
    agreed = re.sub(r" (?:(?:is|iss|mera|mere) )?(?:order|isko|ise) ko ", " it ", text)  # "is order ko confirm karo"
    if "?" not in raw and _is(agreed, _YES, _YES_FILLER, _YES_PHRASES):  # "confirm?" is a question, never a yes
        return Turn("yes")

    if re.match(r"^ (?:ok |okay |thanks |thank you |, )*(?:bye|bye bye|goodbye|good night|see you|cya|tata|alvida)(?: (?:genie|then|bhai|yaar|later|,))* $", text):
        return Turn("thanks", topic="bye")
    if _is(text, _PRAISE, _PRAISE_FILLER) or re.match(r"^ (?:the |my )?(?:food|khana|order|it|that) (?:was|is|s|tha) (?:so |very |really |bahut )*(?:good|great|nice|amazing|awesome|achha|accha|acha|delicious|tasty|mast)(?: ,| thanks| thank you| tha)* $", text):
        return Turn("thanks", topic="praise")

    if re.match(r"^ not (?:this|that)(?: one)? $", text.replace(" ,", "")):
        return Turn("another")
    if _WAIT.match(text):
        return Turn("wait")

    # "no, make it two" and "ok but less spicy": drop the first word, keep the real request.
    # "no paneer" stays as it is, because there "no" belongs to the paneer.
    lead = re.match(r"^ (not (?:that|this)(?: one)?(?= ,| \w)|(?:ye|yeh|wo|woh) nahi|no|nahi|nope|nah|yes|haan|ok|okay|actually|wait|sorry|hmm|umm|oh|and|but|so)((?: ,| but| and| lekin| par| actually| yaar| bhai| the)*) (?=\S)", text)
    pointed = bool(lead) and lead.group(1).split()[0] in ("not", "ye", "yeh", "wo", "woh")  # "not that one, the veg one"
    negative = bool(lead) and (pointed or lead.group(1) in ("no", "nahi", "nope", "nah"))
    if lead and not (negative and not pointed and not lead.group(2) and (_is_food_word(text.split()[1]) or text.split()[1].startswith("allerg"))):
        text = text[lead.end() - 1 :]
        if "cancel" in text.split() and _is(text, _NO, _NO_FILLER):  # "ok cancel it"
            return Turn("no")
    # "no, the mysore one", "actually biryani", "get me crab masala instead": a new dish in place of this one.
    corrects = (bool(lead) and (negative or lead.group(1) in ("actually", "wait", "sorry"))) or bool(
        re.search(r"\b(instead|i meant|i mean|matlab|mera matlab|leave it|leave that|forget it|forget that|rehne do|chhodo|chodo)\b", text)
    )

    # "That's too many, 2 is enough": the complaint only matters when nothing follows it.
    fewer = re.sub(r" (?:(?:that|this|it|its|thats)(?: s| is)? )?too (?:many|much food)\b(?: ,)*", "", text)
    if fewer != text and not cart_empty:
        if not fewer.strip():
            return Turn("quantity")  # no number yet, so Genie asks for one
        text = fewer

    if not cart_empty and (several := _several(text)):
        return several

    if not cart_empty:
        # "Skip the rasmalai" takes it out. "Make it chicken" puts something else in its place.
        skip = re.match(r"^ (?:please |ok |okay |just )*(?:skip|leave out|leave off|hold|forget|no need (?:of|for)|don t need) (?:the |that |my )?(?P<what>[^,]+?)(?: please)?(?: ,)* $", text)
        if skip and read_request(skip.group("what")).dishes:
            return Turn("remove", target=skip.group("what"))
        become = re.match(r"^ (?:please |can you |could you )*make (?:it|that|this) (?:a |an |the |with |into )*(?P<new>[^,]+?)(?: please| instead)?(?: ,)* $", text)
        if become and _number(become.group("new").split()[0]) is None and read_request(become.group("new")).dishes:
            return Turn("swap", food=read_request(become.group("new")))

    turn = Turn("unknown", food=read_request(text))
    food = turn.food
    turn.adding = bool(re.search(r"\b(add|also|bhi|along with|as well)\b|\btoo (?:,|$)", text)) and not cart_empty
    names_food = bool(food.dishes or food.cuisine or food.restaurant or food.not_sold or set(food.categories) - {"meal"})

    def found(kind: str) -> bool:
        return bool(_RULES[kind].search(text))

    if found("their_menu") and not cart_empty and not food.dishes:
        turn.kind = "their_menu"
        return turn

    # Things Genie will not do from chat.
    for kind in ("address", "profile"):
        if found(kind) and not (kind == "address" and names_food):
            turn.kind = kind
            return turn

    # Changing what is in the cart.
    if found("clear"):
        turn.kind = "clear"
        return turn
    swap = _SWAP.search(text)
    if swap and not cart_empty:
        groups = swap.groupdict()
        old = next((groups[k] for k in ("old", "old2", "old3", "old4") if groups[k]), "")
        new = next((groups[k] for k in ("new", "new2", "new3", "new4") if groups[k]), "")
        if _number(new.strip()) is None:
            turn.kind, turn.target, turn.food = "swap", _strip_the(old), read_request(new)
            return turn
    less = _LESS.search(text)
    if less and not cart_empty and not names_food:
        turn.kind, turn.number = "more", -next(n for n in map(_number, less.groups()) if n)
        return turn
    remove = _REMOVE.search(text)
    if remove and not cart_empty:
        turn.kind, turn.target = "remove", _strip_the(remove.group("a") or remove.group("b") or "")
        return turn

    if has_options:
        for word, index in _ORDINALS.items():
            if f" {word} " in text:
                turn.kind, turn.number = "pick", index
                return turn
        option = re.search(r"\b(?:option|number|no) (\d)\b|^ (\d) $", text)
        if option and waiting_for == "choice":
            turn.kind, turn.number = "pick", int(option.group(1) or option.group(2)) - 1
            return turn

    if _DOUBLE.search(text) and not names_food:
        turn.kind, turn.number = "more", 0  # zero means "as many again"
        return turn
    more = _MORE.search(text)
    if more and not found("another") and (not names_food or not cart_empty):
        turn.kind, turn.number = "more", next((n for n in map(_number, more.groups()[:2]) if n), 1)
        turn.target = _strip_the(more.group("what") or "")
        return turn
    make = _MAKE_IT.search(text)
    if make:
        groups = make.groupdict()
        number = next((n for n in (_number(g) for g in make.groups() if g not in groups.values()) if n), None)
        what = (groups["what"] or groups["what2"] or "").strip()
        if number and (what or not names_food):
            turn.kind, turn.number, turn.target = "quantity", number, what
            return turn

    if found("cart"):
        turn.kind = "cart"
        return turn
    if found("usual"):
        turn.kind = "usual"
        return turn

    # Questions about the dish on the table.
    if not cart_empty or has_options:
        for topic, rule in _ABOUT.items():
            if rule.search(text) and not food.dishes:
                turn.kind, turn.topic = "about_dish", topic
                return turn

    elif re.search(r"\b(?:how much|kitna|kitne|what)\b.*\b(?:pay|paid|cost|bill|charged?|spent|spend|hua|total|was it|was that)\b", text) and not names_food:
        turn.kind, turn.topic = "track", "price"  # "how much did I pay?"
        return turn
    elif _ABOUT["time"].search(text) and not food.says_something_about_food:
        turn.kind = "track"  # nothing on the table, so "how long?" is about the order that is on its way
        return turn

    # "something cheaper", "less spicy", "faster": relative to the dish we are talking about.
    lighter = "light" in food.categories and re.search(r"\b(?:lighter|healthier)\b", text)
    relative = lighter or food.max_spice is not None or food.min_spice is not None or food.sort in ("price", "eta")
    names_dish = bool(food.dishes or food.cuisine or food.restaurant or food.not_sold) if lighter else names_food
    if relative and not names_dish and not cart_empty and not food.max_price and not food.max_minutes:
        turn.kind = "refine"
        return turn
    if found("another") and not names_food:
        turn.kind = "another"
        return turn

    for kind in ("greet", "thanks", "help", "places"):
        if found(kind) and not (kind == "places" and (food.says_something_about_food or food.not_sold)):
            turn.kind = kind
            return turn
    if found("suggest") and not food.says_something_about_food:
        turn.kind = "suggest"
        return turn
    if found("diet"):
        turn.kind = "diet"
        return turn
    if food.has_allergy and not (names_food or food.max_price or food.max_minutes):
        turn.kind = "allergy"
        return turn
    if found("checkout") and not food.says_something_about_food:
        turn.kind = "checkout"
        return turn
    if corrects and food.dishes and not cart_empty and not turn.adding:
        turn.kind = "swap"
        return turn
    if food.says_something_about_food:
        turn.kind = "browse" if found("browse") else "order"
        return turn
    if (food.number or (food.people and not cart_empty)) and not food.unknown:
        turn.kind, turn.number = "quantity", food.number or food.people
        return turn
    if not cart_empty:  # nothing else fits, so it may be about the cart as a whole, or about an earlier order
        if _SECOND_THOUGHTS.search(text):
            return Turn("no")
        if _CHANGE_IT.search(text):
            return Turn("cart", topic="change")
        if _TRACK_IT.search(text):
            return Turn("track", topic="late" if _LATE.search(text) else "")
    if _WANTS_FOOD.search(text) and not food.unknown:
        turn.kind = "vague"
    return turn


_THE = r"(?:the |your |my |a |an |one |their )?"
_ASKS_ABOUT_DISH = [
    ("allergens", rf"(?:does|do|did|will) (?!you |they |we |u ){_THE}(?P<dish>.+?) (?:have|has|contain|contains|include|use)(?P<thing>(?: .+)?)"),
    ("nutrition", rf"(?:how (?:many|much) )?(?:calories|protein|carbs|fat|sugar)(?: is| are)?(?: there)? in {_THE}(?P<dish>.+)"),
    ("allergens", rf"(?:is|are) there (?P<thing>.+?) in {_THE}(?P<dish>.+)"),
    ("allergens", rf"(?:what(?: all)?(?: s| is| are| goes)?|whats|ingredients|allergens) (?:the )?(?:in|of|ingredients of|ingredients in|allergens in) {_THE}(?P<dish>.+)"),
    ("allergens", r"(?:kya )?(?P<dish>.+?) (?:mein|me) (?P<thing>.+?) (?:hai|hota|hoti|hote|hoga|dala)(?: hai| hain)?(?: kya)?"),
    ("spice", rf"how (?:spicy|hot) (?:is|are) {_THE}(?P<dish>.+)|(?:is|are) {_THE}(?P<dish2>.+?) (?:too |very |really )*(?:spicy|hot|mild|teekha)|(?P<dish3>.+?) (?:kitna |kitni )?(?:teekha|teekhi|spicy) hai(?: kya)?"),
    ("veg", rf"(?:is|are) {_THE}(?P<dish>.+?) (?:pure )?(?:veg|vegetarian|vegan|jain|nonveg|eggless)|(?:kya )?(?P<dish2>.+?) (?:veg|jain|nonveg) hai(?: kya)?"),
    ("price", rf"how much (?:is|are|does|do|for) {_THE}(?P<dish>.+?)(?: cost)?|(?:what(?: s| is) the )?(?:price|cost|rate) (?:of|for) {_THE}(?P<dish2>.+)|(?P<dish3>.+?) (?:ka |ki |ke )?(?:price|rate|cost|kitne ka|kitne ki|kitne ke)(?: kya)?(?: hai)?"),
    ("rating", rf"(?:is|are) {_THE}(?P<dish>.+?) (?:any |really )?(?:good|tasty|nice|famous)(?: here| there)?|how (?:is|s|are) {_THE}(?P<dish2>.+)|(?P<dish3>.+?) (?:kaisa|kaisi|kaise) hai"),
    ("what", r"what(?: s| is| are) (?:a |an )?(?P<dish>.+)|(?P<dish2>.+?) kya (?:hai|hota hai)"),
]  # fmt: skip
_ASKS_ABOUT_DISH = [(topic, re.compile(rf"^ (?:hey |hi |ok |so |and |but |please |, )*(?:{rule})(?: please| bhai| yaar| ,)* $")) for topic, rule in _ASKS_ABOUT_DISH]


def _question_about_a_dish(text: str) -> Turn | None:
    """ "Is the pav bhaji vegetarian?" wants an answer, not an order. Only when the whole message is that question."""
    for topic, rule in _ASKS_ABOUT_DISH:
        if match := rule.match(text):
            named = next((match[k] for k in ("dish", "dish2", "dish3") if k in rule.groupindex and match[k]), "")
            dishes = read_request(named).dishes
            if len(dishes) == 1 and not dishes[0].unknown and dishes[0].quantity is None:
                thing = (match["thing"] or "").strip() if "thing" in rule.groupindex else ""
                return Turn("about_dish", food=FoodRequest(dishes=dishes), topic=topic, target=thing)
    return None


def wants_food(raw: str) -> bool:
    """"My boss is coming, order something impressive": we do not know what, but they do want to order."""
    return bool(_WANTS_FOOD.search(normalise(raw)))


_EXTRAS = "coriander|dhania|capsicum|tomato(?:es)?|cucumber|salt|namak|oil|tel|oily|sugar|cheeni|sev|chutney|sauce|mayo|ginger|adrak|mint|pudina|curry leaves|ice|gravy|cream|cheese"
_BEYOND = {
    "payment": r"\b(?:upi|gpay|google pay|phonepe|paytm|cod|cash|net ?banking|(?:credit|debit) card|by card|payment|pay (?:by|with|through|using|online|later|via)|how (?:do|can|should) i pay)\b",
    "offers": r"(?<!you )(?<!they )\b(?:offers?|coupons?|promo(?: code)?|discounts?|vouchers?|cashback|deals)\b",
    "later": r"\b(?:schedule|pre ?order|tomorrow|kal ke liye|for later|later today|at \d{1,2}(?: \d\d)? ?(?:am|pm|baje|o clock)|\d{1,2} baje)\b",
    "note": rf"\b(?:no|without|less|extra|more|light|bina|kam|zyada|thoda) (?:{_EXTRAS})\b|\b(?:no|without|extra) (?:cutlery|spoons?|plates?|tissues?|napkins?|sambar|raita)\b"
    r"|\b(?:add|leave|send|give|write) (?:a |the |them |this )?(?:note|message|instructions?)\b|\bwrite (?:happy|on|my|something)\b|\b(?:tell|ask) the (?:kitchen|chef|cook|restaurant)\b|\bhalf plate\b|\bgift ?wrap",
}
_BEYOND = {topic: re.compile(rule) for topic, rule in _BEYOND.items()}


def beyond_twiggy(raw: str) -> list[str]:
    """What people expect from a food app and this one does not have. Genie says so instead of ignoring it."""
    text = normalise(raw)
    return [topic for topic, rule in _BEYOND.items() if rule.search(text)]


_ADDS = re.compile(r"\b(add|get|order|give|want|also|bring|send|put|daalo|dalo|mangao|chahiye|lagao)\b")


def _several(text: str) -> Turn | None:
    """ "Make the idli two and drop the dosas" is two edits. Returns None if this is a single request."""
    edits = ("quantity", "remove", "more", "swap")
    clauses = [f" {c.strip()} " for c in re.split(r" (?:and|aur|then|phir|,)(?: (?:and|aur|then|phir|,))* ", text) if c.strip()]
    if len(clauses) < 2:
        return None
    parts: list[Turn] = []
    for clause in clauses:
        part = understand(clause, cart_empty=False)
        if part.kind == "order" and part.food.dishes:
            wanted = part.food.dishes[0]
            if _ADDS.search(clause):
                part.adding = True
            elif parts and parts[-1].kind == "remove":  # "remove the dosa and the idli"
                part = Turn("remove", target=" ".join(wanted.words))
            elif parts and parts[-1].kind == "quantity" and wanted.quantity:  # "make the dosa two and the idli three"
                part = Turn("quantity", number=wanted.quantity, target=" ".join(wanted.words))
        parts.append(part)
    if not any(p.kind in edits for p in parts) or not all(p.kind in edits or p.adding for p in parts):
        return None
    if [p.kind for p in parts] == ["remove", "order"]:  # "take out the paneer and add a dosa" is a swap
        return Turn("swap", target=parts[0].target, food=parts[1].food)
    return Turn("several", parts=parts)
