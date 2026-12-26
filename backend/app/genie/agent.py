"""Genie, Twiggy's own ordering agent.

One message goes through three steps:

  1. Read    understand.py turns the words into a Turn. What the rules cannot read, the LLM may (llm.py).
  2. Decide  _act() below picks one path. It asks a question only when acting would mean guessing.
  3. Act     every action is an MCP tool call, and every number in the reply comes from a tool's answer.

When does Genie ask instead of act? Only in these cases, and never twice in a row:
  * nothing to search with, such as "something nice"
  * an edit with nothing to edit, such as "make it two" with an empty cart
  * a restaurant name that does not exist
  * the user's own limit would be broken
  * a cart with several dishes would have to go, because the new dish comes from somewhere else
  * a placed order might be cancelled, but nobody plainly said so, such as "can I still cancel?"

Money: place_order is called in exactly one place, _confirm(). That code runs only when the last thing Genie said was
the question about this preview, and the whole answer means yes.
"""

import asyncio
import re
import time
from itertools import zip_longest

from sqlalchemy.ext.asyncio import AsyncSession

from app.commerce import cart
from app.commerce.catalog import rupees
from app.commerce.language import FoodRequest, WantedDish, base_name, is_hinglish, normalise, read_request, tags_for
from app.commerce.safety import ALLERGEN_WORDS, ALLERGENS, DIET_LABELS, clean_allergens, label
from app.config import settings
from app.genie.llm import Usage, providers, read_with_llm
from app.genie.tools import Emit, Toolbox
from app.genie.understand import Turn, beyond_twiggy, understand, wants_food
from app.models import Chat, ChatMessage, User

MAX_MESSAGE = 500
WORD_SECONDS = 0.012  # the pause between words, so an answer reads like somebody typing


class Genie:
    def __init__(self, db: AsyncSession, user: User, chat: Chat, token: str, emit: Emit):
        self.db, self.user, self.chat, self.token, self.emit = db, user, chat, token, emit
        self.state: dict = dict(chat.state or {})
        self.sentences: list[str] = []
        self.cards: list[dict] = []
        self.chips: list[str] = []
        self.usage = Usage()
        self.quiet = False  # true while several edits are applied before one preview
        self.stuck = False  # true when an edit had to stop and ask
        self.asked = False  # true when this answer ends with a question that a yes can answer
        self.beyond: list[str] = []  # things they asked for that Twiggy does not have

    # ---------------------------------------------------------------- one message in, one answer out

    async def answer(self, message: str) -> dict:
        started = time.perf_counter()
        message = message.strip()[:MAX_MESSAGE]
        self._choose_language(message)
        self.cart = (await cart.view(self.db, self.user)).model_dump(mode="json")
        known = [*self.cart["items"], *(self.state.get("options") or []), self.state.get("focus")]
        async with Toolbox(self.token, self.emit, known) as self.tools:
            self.tools.names[self.cart["restaurant_id"]] = self.cart["restaurant_name"]
            turn = await self._read(message)
            await self._act(turn)
        if not self.asked and (self.state.get("waiting") or {}).get("for") in ("confirm", "cancel", "which_order"):
            self._wait(None)  # they were told something else since, so an "ok" now is not about the order any more

        text = " ".join(self.sentences)
        for word in text.split(" "):
            await self.emit({"type": "text", "delta": word + " "})
            await asyncio.sleep(WORD_SECONDS)
        for card in self.cards:
            await self.emit({"type": "card", "card": card})
        await self.emit({"type": "chips", "chips": self.chips})

        content = {
            "text": text, "cards": self.cards, "chips": self.chips, "trace": self.tools.trace,
            "stats": {
                "ms": round((time.perf_counter() - started) * 1000), "tool_calls": len(self.tools.trace), "intent": turn.kind,
                "read_by": self.usage.provider or "rules", "llm_calls": self.usage.calls,
                "tokens": self.usage.input_tokens + self.usage.output_tokens, "cost_usd": round(self.usage.cost_usd, 6),
            },
        }  # fmt: skip
        self.chat.state = self.state
        self.db.add(ChatMessage(chat_id=self.chat.id, role="user", content={"text": message}))
        self.db.add(ChatMessage(chat_id=self.chat.id, role="genie", content=content))
        await self.db.commit()
        await self.emit({"type": "done", "stats": content["stats"]})
        return content

    # ---------------------------------------------------------------- step 1: read

    async def _read(self, message: str) -> Turn:
        pending = self.state.get("waiting") or {}
        waiting = pending.get("for")
        turn = understand(message, waiting, bool(self.state.get("options")), not self.cart["items"], pending.get("total"))
        self.raw = message
        self.beyond = beyond_twiggy(message)
        if self.beyond and (turn.kind in ("unknown", "vague", "address", "checkout") or (turn.kind == "order" and not turn.food.says_something_about_food)):
            turn.kind = "beyond"
        if (turn.kind == "unknown" or _half_read(turn)) and settings.genie_mode != "rules" and providers():
            line = ", ".join(f"{i['quantity']} x {i['name']}" for i in self.cart["items"])
            reading = await read_with_llm(message, line, self.usage)
            if reading and reading.kind == "vague" and self.cart["items"]:
                reading = None  # with food on the table, "I can't tell" is no reason to start over
            if reading and (turn.kind == "unknown" or reading.kind not in ("vague", "unknown")):
                turn = _keep_limits(reading, turn.food)
        if turn.kind == "unknown" and not turn.reply and (waiting in ("mood", "dish") or (not self.cart["items"] and wants_food(message))):
            turn.kind = "vague"  # we just asked, so "anything" means "you choose". Otherwise ask what they feel like
        return turn

    # ---------------------------------------------------------------- step 2: decide

    async def _act(self, turn: Turn) -> None:
        if turn.food.has_allergy and turn.food.avoid and turn.kind != "allergy":  # whatever else they say, never lose this
            await self._remember_allergy(turn.food.avoid)
        for topic in self.beyond:
            self.say(*_BEYOND[topic])
        needs_cart = {"quantity", "more", "remove", "swap", "refine", "checkout", "several"}
        if turn.kind in needs_cart and not self.cart["items"]:
            return await self._ask_what(turn)
        actions = {
            "yes": self._yes, "no": self._no, "order": self._order, "vague": self._vague, "quantity": self._quantity,
            "more": self._more, "remove": self._remove, "swap": self._swap, "pick": self._pick, "another": self._another,
            "refine": self._refine, "usual": self._usual, "suggest": self._suggest, "cart": self._show_cart,
            "clear": self._clear, "checkout": self._checkout, "track": self._track, "cancel_order": self._cancel_order,
            "allergy": self._allergy, "address": self._not_from_chat, "profile": self._not_from_chat,
            "about_dish": self._about_dish, "places": self._places, "greet": self._greet, "thanks": self._thanks, "help": self._help,
            "browse": self._browse, "beyond": self._beyond, "problem": self._problem, "diet": self._diet, "several": self._several, "their_menu": self._their_menu, "wait": self._wait_for_you,
        }  # fmt: skip
        await actions.get(turn.kind, self._unknown)(turn)

    async def _ask_what(self, turn: Turn) -> None:
        """ "Make it two" with an empty cart. There is nothing to point at, so ask."""
        if self.state.get("ordered"):  # right after ordering, "it" is the order that was just placed
            return await (self._thanks(turn) if turn.kind == "checkout" else self._track(Turn("track", topic="change")))
        number = turn.number or turn.food.people
        self.say(
            f"{number} of what? Tell me the dish and I'll set it up." if number else "Your cart is empty. What would you like to eat?",
            f"{number} kya? Dish ka naam batao." if number else "Cart khali hai. Kya khaoge?",
        )
        self._wait("dish", quantity=number)
        self._offer("Something spicy", "Something light", "What do you suggest?")

    async def _beyond(self, turn: Turn) -> None:
        """Coupons, notes for the kitchen and so on. _act() has already said that Twiggy does not have them."""
        if self._is_waiting("confirm"):
            self.say("Shall I order it as it is?", "Aise hi order kar doon?")
            return self._still_asking("Yes, order it", "Other options", "No")
        if self.cart["items"]:
            return self._offer("Order it", "Other options", "Show my cart")
        if self.state.get("ordered"):
            return self._offer("Track my order")
        self.say("What would you like to eat?", "Kya khaoge?")
        self._wait("mood")
        self._offer("Something spicy", "Something light", "What do you suggest?")

    async def _vague(self, turn: Turn) -> None:
        """ "Something nice" gives nothing to search with. Ask once. If the answer is still open, choose for them."""
        if (self.state.get("waiting") or {}).get("for") in ("mood", "dish"):
            return await self._suggest(turn)
        self.say(
            "Happy to. What are you in the mood for: something spicy, light or sweet? Or name a dish.",
            "Zaroor. Kya khane ka mann hai: kuch teekha, halka ya meetha? Ya dish ka naam batao.",
        )
        self._wait("mood", quantity=turn.food.people or turn.food.number)
        self._offer("Something spicy", "Something light", "Something sweet", "You choose")

    async def _unknown(self, turn: Turn) -> None:
        if turn.reply:
            self.say(turn.reply, turn.reply)
        else:
            self.say(
                "I didn't catch that. Tell me a dish, a craving or a limit, like \"something spicy under 300 in 30 minutes\".",
                'Samajh nahi aaya. Dish ya craving batao, jaise "kuch teekha 300 ke andar".',
            )
        if self._is_waiting("confirm"):
            self.say("Your preview is still open. Say yes to order it.", "Preview abhi khula hai. Order karna ho to haan bolo.")
            return self._still_asking("Yes, order it", "Something else")
        self._offer("Something spicy", "What do you suggest?", "Show my cart")

    # ---------------------------------------------------------------- finding food

    async def _order(self, turn: Turn) -> None:
        food, waiting = turn.food, self.state.get("waiting") or {}
        # "3 vada pav actually", when there are two in the cart, corrects the number. "Add 3 vada pav" does not come here.
        more = turn.adding or re.search(r"\b(?:more|another|extra|aur)\b", normalise(self.raw))
        if not more and food.dishes and all(d.quantity and any(_named(i, d) for i in self.cart["items"]) for d in food.dishes):
            return await self._several(Turn("several", parts=[Turn("quantity", number=d.quantity, target=d.text) for d in food.dishes]))
        # Answering "two of what?" with "masala dosa": keep the two.
        if waiting.get("for") in ("mood", "dish") and waiting.get("quantity") and not food.people:
            food.people = waiting["quantity"]
        # Picking an option by name: "the kadai paneer".
        if waiting.get("for") == "choice" and food.dishes and not food.max_price:
            for option in self.state.get("options", []):
                if _named(option, food.dishes[0]):
                    return await self._take(option, food.dishes[0].quantity or waiting.get("quantity") or 1, waiting.get("limit"))

        if self.cart["items"] and (food.avoid or food.avoid_words) and _only_avoids(food):
            return await self._keep_out(food)
        if food.diet == "nonveg" and self.user.profile.diet != "nonveg":
            diet = DIET_LABELS[self.user.profile.diet]
            self.say(f"Your profile says {diet}, so I only look at {diet} food.", f"Tumhare profile mein {diet} hai, to sirf wahi dikha sakta hoon.")

        count = _quantity(food)
        if max((d.quantity or 0 for d in food.dishes), default=0) > cart.MAX_QUANTITY:
            self.say(
                f"One order can have up to {cart.MAX_QUANTITY} of a dish, so I've set it to {cart.MAX_QUANTITY}.",
                f"Ek order mein ek dish {cart.MAX_QUANTITY} tak ho sakti hai, to {cart.MAX_QUANTITY} rakha hai.",
            )
        here = ""
        if self.cart["items"] and food.dishes and not food.restaurant and (turn.adding or not self._is_waiting("mood")):
            here = self.cart["restaurant_name"]  # building a cart: look in the same restaurant first
        found = await self._search(food, count, inside=here)
        if here and not found["results"]:
            if turn.adding:
                self.say(
                    f"{here} doesn't have that, and one order comes from one restaurant. You can order it separately after this one.",
                    f"{here} mein ye nahi hai, aur ek order ek hi restaurant se hota hai. Isse alag order kar sakte ho.",
                )
                return await self._checkout(turn)
            found = await self._search(food, count)
        self.state["request"] = _pack(food)

        if found["results"]:
            return await self._add_best(found, food, count)
        await self._nothing_found(found, food, count)

    async def _search(self, food: FoodRequest, count: int = 1, inside: str = "", **extra) -> dict:
        """Turn a FoodRequest into one search_restaurants call."""
        words = " and ".join(d.text for d in food.dishes) or " ".join([*food.categories, *food.not_sold])
        if food.dishes and "light" in food.categories:
            words = f"light {words}"
        if food.my_budget and not food.max_price:
            food.max_price = self.user.profile.budget
        if food.size:
            words = f"{food.size} {words}"
        stated = food.diet or self.state.get("diet")
        diet = stated if stated in ("veg", "jain", "eggetarian") and stated != self.user.profile.diet else None
        if diet in ("jain", "eggetarian"):
            words = f"{diet} {words}"
        if food.avoid_words:
            words += " " + " ".join(f"no {w}" for w in food.avoid_words)
        place = food.restaurant or inside
        query = " ".join(f"{words} {place}".split())
        limit = food.max_price
        if limit and len(food.dishes) <= 1:
            limit //= count  # 600 rupees for two people means 300 each
        filters = {
            "query": query, "cuisine": food.cuisine, "veg_only": diet == "veg" and self.user.profile.diet != "jain",
            "max_price": limit, "max_eta_minutes": food.max_minutes, "min_spice": food.min_spice, "max_spice": food.max_spice,
            "avoid_allergens": [a for a in self._avoid(food) if a not in (self.user.profile.allergens or [])], "sort_by": food.sort,
        }  # fmt: skip
        return await self._call("search_restaurants", **(filters | extra))

    async def _add_best(self, found: dict, food: FoodRequest, count: int) -> None:
        """Put the best match in the cart and show a preview. Nothing is ordered yet."""
        limit = food.max_price or (self.state.get("limit") if self.cart["items"] else None)
        place, picks, missing, total = self._best_basket(found["results"], food, count, limit)
        if limit and total > limit:  # look again, cheapest first, before bothering the user
            cheaper = await self._search(food, count, sort_by="price", limit=10)
            place, picks, missing, total = self._best_basket(cheaper["results"] or found["results"], food, count, limit)
        if limit and total > limit:
            return self._ask_over_limit(total, limit, adds=[[d["dish_id"], q] for d, q in picks])
        switching = bool(self.cart["items"]) and self.cart["restaurant_id"] != place["restaurant_id"]
        before = [i["name"] for i in self.cart["items"]]
        if switching and len(before) > 1:  # one dish is quickly found again, but a cart somebody has built up is not
            self.say(
                f"{picks[0][0]['name']} comes from {place['name']}, and one order comes from one restaurant. Start a new cart with it, without your {_either(before[:3], 'and')}?",
                f"{picks[0][0]['name']} {place['name']} se aata hai, aur ek order ek hi restaurant se hota hai. {_either(before[:3], 'aur')} hatakar naya cart banaun?",
            )
            self._wait("replace", adds=[[d["dish_id"], q] for d, q in picks], limit=limit)
            return self._offer("Yes, that's fine", "No")

        for i, (dish, quantity) in enumerate(picks):
            added = await self._call("add_to_cart", dish_id=dish["dish_id"], quantity=quantity, replace_cart=switching and i == 0)
            if not added["ok"]:
                self.say(added["message"], added["message"])
                return self._offer("Something else", "Show my cart")
            self.state["focus"] = dish
        if switching:
            old = " and ".join(before[:2])
            self.say(f"I took {old} out, because one order comes from one restaurant.", f"{_aur(old)} hata diya, kyunki ek order ek hi restaurant se hota hai.")
        if self.state.get("ordered") and re.search(r"\b(?:add|also|too|bhi|aur|more|another|extra|instead|actually|changed?)\b", normalise(self.raw)):
            self.say("Your last order is already placed, so this is a separate one.", "Pichla order place ho chuka hai, to ye alag order hoga.")
        if missing:
            names = " or ".join(missing)
            self.say(f"{place['name']} has no {names}, so that part is not in the cart.", f"{place['name']} mein {_aur(names)} nahi hai, wo cart mein nahi hai.")
        if food.not_sold:
            names = " or ".join(food.not_sold)
            self.say(f"Nobody on Twiggy sells {names} here.", f"Yahan Twiggy par {_aur(names)} koi nahi bechta.")

        self.state["options"] = [d for r in found["results"] for d in r["matching_dishes"] if d["dish_id"] != picks[0][0]["dish_id"]][:6]
        await self._preview(limit=limit, reason=self._why(picks[0][0], food))

    def _best_basket(self, places: list[dict], food: FoodRequest, count: int, limit: int | None) -> tuple:
        """The first restaurant that has what they asked for within the limit. If none does, the cheapest basket."""
        baskets = []
        for place in places:
            already = self.cart["total"] if self.cart["restaurant_id"] == place["restaurant_id"] else 0
            for menu in (place["matching_dishes"], sorted(place["matching_dishes"], key=lambda d: d["price"])):
                picks, missing = _match_dishes(menu, food, count)
                total = already + sum(d["price"] * q for d, q in picks)
                if not limit or (total <= limit and not missing):
                    return place, picks, missing, total
                baskets.append((place, picks, missing, total))
        within = [b for b in baskets if b[3] <= limit]
        return min(within or baskets, key=lambda b: (len(b[2]), b[3]))

    async def _nothing_found(self, found: dict, food: FoodRequest, count: int, question: bool = False) -> None:
        if found.get("did_you_mean"):
            asked = (food.restaurant or "that restaurant").title()
            names = [r["name"] for r in found["did_you_mean"] if r["is_open"]]
            self.say(
                f"I can't find {asked} in {self.user.profile.city}. Did you mean {_either(names)}?",
                f"{self.user.profile.city} mein {asked} nahi mila. Kya {_aur(_either(names))} chahiye?",
            )
            self._wait("restaurant", options=names, request=_pack(food))
            return self._offer(*names)

        blocked, options = found.get("blocked_matches", []), found.get("alternatives", [])
        if count > 1 and food.max_price and "within those limits" in found["message"]:
            each = rupees(food.max_price // count)
            self.say(f"For {count}, your limit leaves {each} each.", f"{count} ke liye limit mein ek ka {each} banta hai.")
        if blocked and not found.get("closed_matches") and question:
            self.say(f"{blocked[0]['reason']} So I can't order it for you.", f"{blocked[0]['reason']} Isliye main ye order nahi kar sakta.")
        elif blocked and not found.get("closed_matches"):
            self.say(f"I can't order that for you. {blocked[0]['reason']}", f"Ye order nahi kar sakta. {blocked[0]['reason']}")
        else:
            self.say(found["message"], found["message"])
        if options:
            self.say("These are close, and they fit your diet and allergies. Want one of them?", "Ye milte julte hain aur tumhare liye theek hain. Inme se koi?")
            return self._show_options(options, count, food.max_price)
        self._wait("mood", quantity=count if count > 1 else None)
        self._offer("Something spicy", "Something light", "What do you suggest?")

    async def _browse(self, turn: Turn) -> None:
        """ "Show me biryanis under 300". They want to look, so show choices and leave the cart alone."""
        food = turn.food
        count = _quantity(food)
        found = await self._search(food, count, limit=8)
        self.state["request"] = _pack(food)
        if not found["results"]:
            return await self._nothing_found(found, food, count)
        # One dish per restaurant first, then second choices.
        rounds = zip_longest(*(r["matching_dishes"] for r in found["results"]))
        dishes = [d for group in rounds for d in group if d][:6]
        self.say(
            f"Here {'is 1 dish' if len(dishes) == 1 else f'are {len(dishes)} dishes'} that fit{'s' if len(dishes) == 1 else ''}. Which one should I set up?",
            "Ye rahe kuch options. Kaunsa chahiye?",
        )
        self._show_options(dishes, count, food.max_price)

    async def _places(self, turn: Turn) -> None:
        """ "Which restaurants are open?" Names a few, with one dish from each, so the next step is one tap away."""
        found = await self._search(FoodRequest(), limit=6)
        places = found["results"]
        if not places:
            return await self._nothing_found(found, turn.food, 1)
        listed = _either([f"{p['name']} ({p['cuisine']})" for p in places], "and")
        self.say(
            f"Open in {self.user.profile.city} now, with food that suits you: {listed}. Here is a good dish from each. Which one should I set up?",
            f"{self.user.profile.city} mein abhi khule hain: {_aur(listed)}. Har ek se ek achhi dish ye rahi. Kaunsi chahiye?",
        )
        self._show_options([p["matching_dishes"][0] for p in places])

    async def _take(self, option: dict, quantity: int, limit: int | None = None) -> None:
        """The user picked one of the options we showed."""
        switching = bool(self.cart["items"]) and self.cart["restaurant_id"] != option["restaurant_id"]
        added = await self._call("add_to_cart", dish_id=option["dish_id"], quantity=quantity, replace_cart=switching)
        if not added["ok"]:
            self.say(added["message"], added["message"])
            return self._offer("Something else")
        self.state["focus"] = option
        self.state["options"] = [o for o in self.state.get("options", []) if o["dish_id"] != option["dish_id"]]
        await self._preview(limit=limit)

    # ---------------------------------------------------------------- preview and confirm

    async def _preview(self, limit: int | None = None, reason: str = "") -> None:
        if self.quiet:
            return
        preview = await self._call("preview_order", max_total=limit)
        if not preview["ok"]:
            if preview["error"]["code"] == "OVER_LIMIT":
                return self._ask_over_limit((await self._call("view_cart"))["total"], limit)
            self.say(preview["message"], preview["message"])
            self._wait(None)
            return self._offer("Something else", "Show my cart")
        self.state["limit"] = limit
        self.state.pop("ordered", None)  # from here on, "it" is this cart and not the last order
        self._wait("confirm", confirmation_id=preview["confirmation_id"], total=preview["total"])
        self.cards.append({"type": "preview", **preview})

        first = preview["items"][0]
        names = [f"{i['quantity']} x {i['name']}" if i["quantity"] > 1 else i["name"] for i in preview["items"]]
        what = _either(names if len(names) <= 3 else [*names[:2], f"{len(names) - 2} more"], "and")
        reason = reason if len(names) == 1 else ""
        price, eta = rupees(preview["total"]), preview["eta_minutes"]
        self.say(
            f"{what} from {preview['restaurant_name']}. {price}, about {eta} minutes.{' ' + reason if reason else ''}",
            f"{_aur(what)}, {preview['restaurant_name']} se. {price}, lagbhag {eta} minute.",
        )
        for warning in preview.get("warnings", []):
            self.say(warning, warning)
        self.say("Shall I order it?", "Order kar doon?")
        lead = "Something less spicy" if first["spice_level"] >= 3 else "Other options"
        self._offer("Yes, order it", "Make it two" if first["quantity"] == 1 else "Show my cart", lead, "No")

    def _ask_over_limit(self, total: int, limit: int, **change) -> None:
        """The user set this limit, so only the user can lift it. A pending change waits for the answer."""
        self.say(
            f"That comes to {rupees(total)}, which is over your limit of {rupees(limit)}. Go ahead anyway?",
            f"Total {rupees(total)} hoga, jo tumhari limit {rupees(limit)} se zyada hai. Phir bhi karna hai?",
        )
        self._wait("over_limit", **change)
        self._offer("Yes, that's fine", "No")

    async def _yes(self, turn: Turn) -> None:
        waiting = self.state.get("waiting") or {}
        kind = waiting.get("for")
        if kind == "confirm":
            if waiting.get("paused") and _ONLY_OK.match(normalise(self.raw)):
                return await self._preview(limit=self.state.get("limit"))  # "ok" to "take your time" is not a go ahead
            return await self._confirm(waiting)
        if kind == "over_limit":
            if waiting.get("dish_id") and not await self._update(waiting["dish_id"], waiting["quantity"]):
                return
            for i, (dish_id, quantity) in enumerate(waiting.get("adds", [])):
                await self._call("add_to_cart", dish_id=dish_id, quantity=quantity, replace_cart=i == 0 and self._is_elsewhere(dish_id))
            return await self._preview()
        if kind == "replace":
            for i, (dish_id, quantity) in enumerate(waiting["adds"]):
                await self._call("add_to_cart", dish_id=dish_id, quantity=quantity, replace_cart=i == 0)
            return await self._preview(limit=waiting.get("limit"))
        if kind == "choice" and self.state.get("options"):
            return await self._take(self.state["options"][0], waiting.get("quantity") or 1, waiting.get("limit"))
        if kind == "restaurant" and waiting.get("options"):
            return await self._at_restaurant(waiting["options"][0], waiting)
        if kind == "cancel":
            return await self._cancel_order(Turn("cancel_order", number=0))
        if kind == "which_order":
            return await self._cancel_order(Turn("cancel_order", topic="ask"))
        if self.cart["items"]:
            return await self._preview()
        if self.state.get("ordered"):  # "ok" after the order went out
            return await self._thanks(turn)
        await self._vague(turn)

    async def _confirm(self, waiting: dict) -> None:
        """The only place in Genie that spends money."""
        self._wait(None)
        order = await self._call("place_order", confirmation_id=waiting["confirmation_id"])
        if order["ok"]:
            for key in ("focus", "options", "request", "limit"):
                self.state.pop(key, None)
            self.state["ordered"] = True
            self.cards.append({"type": "order", **order})
            self.say(
                f"Ordered. {order['restaurant_name']} has your order {order['order_id']}, and it should arrive in about {order['eta_minutes']} minutes. I'll post updates here.",
                f"Order ho gaya. {order['restaurant_name']} ko order {order['order_id']} mil gaya, lagbhag {order['eta_minutes']} minute mein aa jayega. Updates yahin milenge.",
            )
            return self._offer("Track my order", "Cancel my order")

        code = order["error"]["code"]
        if code == "SECOND_CONFIRMATION_REQUIRED":
            self._wait("confirm", confirmation_id=order["confirmation_id"], total=waiting["total"], second=True)
            total, line = rupees(waiting["total"]), rupees(settings.second_confirm_above)
            self.say(
                f"One more check, because this is above {line}. The total is {total}. Place this order?",
                f"Ek baar aur pooch raha hoon, kyunki ye {line} se zyada hai. Total {total} hai. Order kar doon?",
            )
            return self._offer(f"Yes, order for {total}", "No")
        if code in ("CONFIRMATION_EXPIRED", "CART_CHANGED", "CONFIRMATION_USED") and self.cart["items"]:
            self.say("Something changed since I showed you that, so here is a fresh preview.", "Beech mein kuch badal gaya, to naya preview dekho.")
            return await self._preview()
        self.say(order["message"], order["message"])
        self._offer("Something else", "Show my cart")

    async def _no(self, turn: Turn) -> None:
        waiting = self.state.get("waiting") or {}
        kind = waiting.get("for")
        if kind in ("over_limit", "replace") and self.cart["items"] and (waiting.get("dish_id") or waiting.get("adds")):
            self.say("Okay, I left your cart as it was.", "Theek hai, cart waise hi hai.")
            return await self._preview(limit=self.state.get("limit"))
        if kind in ("cancel", "which_order"):
            self._wait(None)
            self.say("Okay, I won't cancel anything.", "Theek hai, kuch cancel nahi karunga.")
            return self._offer("Track my order")
        if kind is None and not self.cart["items"] and self.state.get("ordered"):
            return await self._thanks(turn)
        self._wait("mood")
        if kind in ("confirm", "over_limit") and self.cart["items"]:
            self.say("Okay, nothing was ordered. It's still in your cart. Want to change something?", "Theek hai, kuch order nahi hua. Cart mein rakha hai. Kuch badalna hai?")
            return self._offer("Something else", "Something cheaper", "Empty my cart")
        self.say("No problem. What would you like instead?", "Koi baat nahi. Phir kya chahiye?")
        self._offer("Something spicy", "Something light", "What do you suggest?")

    async def _checkout(self, turn: Turn) -> None:
        await self._preview(limit=self.state.get("limit"))

    # ---------------------------------------------------------------- editing the cart

    def _line_for(self, target: str) -> dict | None:
        """Which cart line does "the paneer" or "it" mean? Asks if two lines fit. Returns None after asking."""
        lines = self.cart["items"]
        words = [w for d in read_request(target).dishes for w in d.words]
        if words:
            matches = [line for line in lines if all(w in line["name"].lower() for w in words)]
            if not matches:
                self.stuck = True
                names = _either([line["name"] for line in lines], "and")
                self.say(f"There's no {' '.join(words)} in your cart. You have {names}.", f"Cart mein {' '.join(words)} nahi hai. Abhi {_aur(names)} hai.")
                self._offer("Show my cart")
                return None
        else:
            focus = (self.state.get("focus") or {}).get("dish_id")
            matches = [line for line in lines if line["dish_id"] == focus] or lines[-1:]
        if len(matches) > 1:
            self.stuck = True
            self.say(f"Which one: {_either([m['name'] for m in matches])}?", f"Kaunsa wala: {_aur(_either([m['name'] for m in matches]))}?")
            self._offer(*[m["name"] for m in matches[:3]])
            return None
        return matches[0]

    async def _update(self, dish_id: str, quantity: int) -> bool:
        """Change one cart line and make sure it really happened. If the shop refuses, say so and stop."""
        changed = await self._call("update_cart_item", dish_id=dish_id, quantity=quantity)
        now_there = next((i["quantity"] for i in changed["items"] if i["dish_id"] == dish_id), 0)
        if changed["ok"] and now_there == quantity:
            return True
        self.say(f"I couldn't change your cart. {changed['message']}", f"Cart nahi badal paya. {changed['message']}")
        self._wait(None)
        self._offer("Show my cart")
        return False

    async def _set(self, line: dict, quantity: int) -> None:
        """Change a quantity. If that would break the user's own limit, ask before touching the cart."""
        limit = self.state.get("limit")
        total = self.cart["total"] + (quantity - line["quantity"]) * line["price"]
        if limit and total > limit and not self.quiet:
            return self._ask_over_limit(total, limit, dish_id=line["dish_id"], quantity=quantity)
        if await self._update(line["dish_id"], quantity):
            await self._preview(limit=limit)

    async def _quantity(self, turn: Turn) -> None:
        line = self._line_for(turn.target)
        if line and turn.number is None:  # "that's too many"
            self.stuck = True
            self.say(f"How many {line['name']} would you like?", f"{line['name']} kitne chahiye?")
            return self._offer(*[str(n) for n in range(1, min(line["quantity"], 4))] or ["Remove it"])
        if line:
            await self._set(line, turn.number)

    async def _more(self, turn: Turn) -> None:
        if turn.food.dishes and not any(all(w in i["name"].lower() for w in turn.food.dishes[0].words) for i in self.cart["items"]):
            turn.adding = True  # "one more masala dosa" when there is none yet is simply a new dish
            return await self._order(turn)
        line = self._line_for(turn.target)
        if line:
            wanted = line["quantity"] + (turn.number or line["quantity"])  # "one less" is minus one
            if wanted < 1:
                return await self._remove(Turn("remove", target=line["name"]))
            await self._set(line, wanted)

    async def _wait_for_you(self, turn: Turn) -> None:
        """ "Hold on". Nothing changes, and the preview stays open."""
        if not self.cart["items"]:
            return self.say("Take your time.", "Aaram se.")
        self.say("Take your time. I'll order only when you say yes.", "Aaram se. Haan bologe tabhi order karunga.")
        if self._is_waiting("confirm"):
            self.state["waiting"] = self.state["waiting"] | {"paused": True}
            self._still_asking("Yes, order it", "Other options", "No")

    async def _remove(self, turn: Turn) -> None:
        line = self._line_for(turn.target)
        if line is None:
            return
        if not await self._update(line["dish_id"], 0):
            return
        self.say(f"Removed {line['name']}.", f"{line['name']} hata diya.")
        if self.cart["items"] or self.quiet:
            return await self._preview(limit=self.state.get("limit"))
        self._wait("mood")
        self.say("Your cart is empty now. What would you like?", "Cart khali hai. Ab kya chahiye?")
        self._offer("Something spicy", "Something light", "What do you suggest?")

    async def _several(self, turn: Turn) -> None:
        """ "Make the idli two and drop the dosas". Do every part first, then show one preview."""
        self.quiet = True
        for part in turn.parts:
            await self._act(part)
            if self.stuck:  # one part was unclear, and the question has been asked
                return
        self.quiet = False
        if not self.cart["items"]:
            return await self._ask_what(Turn("vague"))
        await self._preview(limit=self.state.get("limit"))

    async def _swap(self, turn: Turn) -> None:
        """ "Swap the paneer for something less spicy". Look in the same restaurant first, so other dishes survive."""
        line = self._line_for(turn.target)
        if line is None:
            return
        if len(turn.food.dishes) > 1:  # one dish out, several in
            if await self._update(line["dish_id"], 0):
                turn.adding = bool(self.cart["items"])
                await self._order(turn)
            return
        await self._replace(line, turn.food)

    async def _refine(self, turn: Turn) -> None:
        """ "Something cheaper" or "less spicy", compared with the dish on the table."""
        line = self._line_for("")
        if line:
            await self._replace(line, turn.food)

    async def _replace(self, line: dict, wish: FoodRequest) -> None:
        said = normalise(self.raw)
        if wish.max_spice is not None:  # "less spicy" means less than this one, "mild" means mild
            milder = max(0, line["spice_level"] - 1)
            wish.max_spice = milder if re.search(r"\b(less|milder|kam|too)\b", said) else min(wish.max_spice, milder)
        if re.search(r"\b(more|spicier|zyada)\b", said) and wish.min_spice is not None:
            wish.min_spice = min(5, line["spice_level"] + 1)
        cheaper = wish.sort == "price" and not wish.max_price
        if wish.sort == "price":
            wish.max_price = wish.max_price or (line["price"] - 1) * line["quantity"]
            if "cheapest" not in said:
                wish.sort = None  # "something cheaper" means good and cheaper, not the cheapest thing in town
        if wish.sort == "eta" and not wish.max_minutes:
            wish.max_minutes = max(1, (self.cart.get("eta_minutes") or 60) - 1)
        limit = self.state.get("limit")
        if limit:
            left = max(limit - (self.cart["total"] - line["line_total"]), 1)
            wish.max_price = min(wish.max_price or left, left)

        # "Is there a mild one?" means the same dish, milder. "Something less spicy" means any dish.
        kinds = [k for k in ("dessert", "snack", "meal") if k in tags_for(line["name"], "")][:1]
        attempts: list[tuple[list, list]] = [(wish.dishes, wish.categories or ([] if wish.dishes or wish.cuisine else kinds))]
        same = WantedDish(words=base_name(line["name"]).lower().replace("veg ", "").split())
        if not wish.dishes and re.search(r"\b(one|it|version|wala|wali|isko|ye)\b", said) and not re.search(r"\b(something|anything|kuch)\b", said):
            attempts.insert(0, ([same], []))

        def usable(found: dict) -> list[dict]:
            dishes = [d for r in found["results"] for d in r["matching_dishes"] if d["dish_id"] != line["dish_id"]]
            # Prefer a different dish over another size of the same one, unless the same dish was wanted.
            return dishes if wish.dishes else sorted(dishes, key=lambda d: base_name(d["name"]) == base_name(line["name"]))

        # Same restaurant first, so other dishes in the cart survive. Elsewhere only if this is the only dish.
        places = [self.cart["restaurant_name"]] + ([""] if len(self.cart["items"]) == 1 else [])
        choices: list[dict] = []
        for wish.dishes, wish.categories in attempts:
            for place in places:
                choices = choices or usable(await self._search(wish, line["quantity"], inside=place))
        if not choices:
            self.stuck = True
            if cheaper and len(places) == 2:
                self.say(
                    f"{rupees(line['price'])} is already the lowest price I can find for something like this that suits you.",
                    f"{rupees(line['price'])} se sasta aisa kuch nahi mila jo tumhare liye theek ho.",
                )
            else:
                self.say(
                    "I couldn't find anything like that which suits you, so your cart is unchanged.",
                    "Waisa kuch nahi mila jo tumhare liye theek ho, to cart wahi hai.",
                )
            return self._offer("Order it", "Other options")

        new = choices[0]
        elsewhere = new["restaurant_id"] != self.cart["restaurant_id"]
        quantity = (wish.dishes[0].quantity if wish.dishes else None) or line["quantity"]
        added = await self._call("add_to_cart", dish_id=new["dish_id"], quantity=quantity, replace_cart=elsewhere)
        if not added["ok"]:
            self.say(added["message"], added["message"])
            return self._offer("Other options")
        if not elsewhere and not await self._update(line["dish_id"], 0):
            return
        self.state["focus"], self.state["options"] = new, choices[1:7]
        details = _compare(line, new)
        self.say(f"Swapped {line['name']} for {new['name']}{details}.", f"{line['name']} ki jagah {new['name']}{details}.")
        await self._preview(limit=limit)

    async def _clear(self, turn: Turn) -> None:
        for line in self.cart["items"]:
            if not await self._update(line["dish_id"], 0):
                return
        for key in ("focus", "options", "request", "limit"):
            self.state.pop(key, None)
        self._wait("mood")
        self.say("Your cart is empty. What would you like?", "Cart khali kar diya. Ab kya chahiye?")
        self._offer("Something spicy", "Something light", "What do you suggest?")

    async def _show_cart(self, turn: Turn) -> None:
        now = await self._call("view_cart")
        if not now.get("items"):
            self.say("Your cart is empty. What would you like?", "Cart khali hai. Kya chahiye?")
            return self._offer("Something spicy", "The usual", "What do you suggest?")
        lines = ", ".join(f"{i['quantity']} x {i['name']}" for i in now["items"])
        self.say(f"You have {lines} from {now['restaurant_name']}. Total {rupees(now['total'])}.", f"Cart mein {lines} hai, {now['restaurant_name']} se. Total {rupees(now['total'])}.")
        if turn.topic == "change":
            self.say("What should I change?", "Kya badalna hai?")
            return self._offer("Something else", "Something cheaper", "Empty my cart")
        if self._is_waiting("confirm"):
            self.say("Shall I order it?", "Order kar doon?")
            return self._still_asking("Yes, order it", "Other options", "Empty my cart")
        self._offer("Order it", "Other options", "Empty my cart")

    # ---------------------------------------------------------------- choosing between options

    def _show_options(self, options: list[dict], quantity: int = 1, limit: int | None = None) -> None:
        self.state["options"] = options[:6]
        self.cards.append({"type": "options", "dishes": options[:6]})
        self._wait("choice", quantity=quantity, limit=limit)
        self._offer("Something else")

    async def _pick(self, turn: Turn) -> None:
        options, waiting = self.state.get("options") or [], self.state.get("waiting") or {}
        index = len(options) - 1 if turn.number == -1 else turn.number
        if not options or not 0 <= index < len(options):
            return await self._another(turn)
        await self._take(options[index], waiting.get("quantity") or 1, waiting.get("limit"))

    async def _another(self, turn: Turn) -> None:
        """Show three different dishes that fit the last request."""
        food = _unpack(self.state.get("request"))
        shown = {i["dish_id"] for i in self.cart["items"]} | set(self.state.get("shown", []))
        kinds = {base_name(i["name"]) for i in self.cart["items"]}
        if not (food.dishes or food.cuisine or food.categories):
            kinds = kinds or {""}
        found = await self._search(food, _quantity(food), limit=8)
        dishes = [d for r in found["results"] for d in r["matching_dishes"] if d["dish_id"] not in shown]
        widened = not dishes
        if widened:  # keep the limits, drop the dish
            food.dishes, food.cuisine, food.restaurant, food.categories = [], None, None, ["meal"]
            found = await self._search(food, _quantity(food), limit=8)
            dishes = [d for r in found["results"] for d in r["matching_dishes"] if d["dish_id"] not in shown]
        picked: list[dict] = []
        for dish in sorted(dishes, key=lambda d: base_name(d["name"]) in kinds):
            if (dish["restaurant_id"], base_name(dish["name"])) not in {(p["restaurant_id"], base_name(p["name"])) for p in picked}:
                picked.append(dish)
            if len(picked) == 3:
                break
        if not picked:
            self.state["shown"] = []
            self.say("That's everything that fits. Want to change a limit or try another dish?", "Bas itna hi mila. Kuch aur try karein?")
            self._wait("mood")
            return self._offer("Something spicy", "Something light", "What do you suggest?")
        self.state["shown"] = [*self.state.get("shown", []), *(d["dish_id"] for d in picked)][-30:]
        if widened:
            self.say("There's nothing else like that, but these suit you too. Which one?", "Waisa aur kuch nahi hai, par ye tumhare liye theek hain. Kaunsa?")
        else:
            self.say("Here's what else fits. Which one?", "Ye bhi hain. Kaunsa?")
        self._show_options(picked, _quantity(food), food.max_price)

    async def _their_menu(self, turn: Turn) -> None:
        """ "What else do they have?" Picking one adds it to the same order."""
        place, had = self.cart["restaurant_name"], {i["dish_id"] for i in self.cart["items"]}
        kinds = {base_name(i["name"]) for i in self.cart["items"]}
        menu = await self._call("get_menu", restaurant_id=self.cart["restaurant_id"], only_safe=True)
        others: dict[str, dict] = {}
        for dish in menu.get("dishes", []):  # one size of each dish, best rated first
            if dish["dish_id"] not in had and base_name(dish["name"]) not in kinds and not set(self._avoid()) & set(dish["allergens"]):
                others.setdefault(base_name(dish["name"]), dish)
        if not others:
            only, are = _either(sorted(kinds), "and"), "are the only dishes" if len(kinds) > 1 else "is the only dish"
            self.say(f"{only} {are} at {place} that suit{'' if len(kinds) > 1 else 's'} you.", f"{place} mein sirf {_aur(only)} tumhare liye theek hai.")
            return await self._preview(limit=self.state.get("limit"))
        self.say(f"{place} also has these, and they suit you. Want to add one?", f"{place} mein ye bhi hai. Kuch add karun?")
        self._show_options(list(others.values())[:6], limit=self.state.get("limit"))
        self._offer("Order it", "Something else")

    async def _keep_out(self, food: FoodRequest) -> None:
        """ "No peanuts, please", said about a cart that is already there. Never a reason to replace the cart."""
        self._avoid(food)
        if {"onion", "garlic", "pyaz", "lehsun"} & set(food.avoid_words):
            self.say(
                "I can't ask a kitchen to change a dish. Only dishes marked Jain friendly promise no onion or garlic. Want to see those?",
                "Main kitchen se dish badalwa nahi sakta. Bina pyaz lehsun sirf Jain friendly dishes hoti hain. Wo dikhaun?",
            )
            self._wait("mood")
            return self._offer("Show me Jain food", "Order it anyway")
        names = _either([*map(label, food.avoid), *food.avoid_words], "and")
        gone = [
            line for line in self.cart["items"]
            if set(line["allergens"]) & set(food.avoid) or any(w in line["name"].lower() for w in food.avoid_words)
        ]  # fmt: skip
        for line in gone:
            if not await self._update(line["dish_id"], 0):
                return
        if gone:
            taken = _either([line["name"] for line in gone], "and")
            self.say(f"I took {taken} out, because of the {names}.", f"{_aur(names)} ki wajah se {_aur(taken)} hata diya.")
        else:
            self.say(f"Noted, no {names}. Nothing in your cart lists it.", f"Theek hai, {_aur(names)} nahi. Cart mein aisa kuch nahi hai.")
        if self.cart["items"]:
            return await self._preview(limit=self.state.get("limit"))
        self._wait("mood")
        self.say("What would you like instead?", "Iski jagah kya chahiye?")
        self._offer("Something spicy", "Something light", "What do you suggest?")

    async def _suggest(self, turn: Turn) -> None:
        ideas = await self._call("get_suggestions")
        dishes = [d for d in ideas.get("dishes", []) if not set(self._avoid()) & set(d["allergens"])]
        if not dishes:
            self.say(ideas["message"], ideas["message"])
            return self._offer("Something spicy", "Something light")
        self.say(f"{ideas['reason']} in {self.user.profile.city}. How about one of these?", "Abhi ke liye ye achhe rahenge. Kaunsa?")
        self._show_options(dishes, (self.state.get("waiting") or {}).get("quantity") or 1)

    async def _usual(self, turn: Turn) -> None:
        past = await self._call("get_usuals")
        usuals = past.get("usuals", [])
        if turn.food.dishes:
            usuals = [u for u in usuals if _named(u, turn.food.dishes[0])] or usuals
        if turn.food.restaurant:
            usuals = [u for u in usuals if turn.food.restaurant in u["restaurant_name"].lower()] or usuals
        if not usuals:
            self.say("You haven't ordered before, so there's no usual yet. What are you in the mood for?", "Abhi tak koi order nahi hai. Kya khane ka mann hai?")
            self._wait("mood")
            return self._offer("Something spicy", "Something light", "What do you suggest?")
        ready = next((u for u in usuals if u["can_order_now"]), None)
        if ready is None:
            top = usuals[0]
            self.say(f"Your usual is {top['name']} from {top['restaurant_name']}, but {top['note']}", f"Tumhara usual {top['name']} hai, par {top['note']}")
            return await self._suggest(turn)
        self.say(
            f"Your usual: {ready['name']} from {ready['restaurant_name']}, ordered {ready['times_ordered']} time{'s' if ready['times_ordered'] > 1 else ''} before.",
            f"Tumhara usual: {ready['name']}, {ready['restaurant_name']} se.",
        )
        switching = bool(self.cart["items"]) and self.cart["restaurant_id"] != ready["restaurant_id"]
        added = await self._call("add_to_cart", dish_id=ready["dish_id"], quantity=turn.number or ready["usual_quantity"], replace_cart=switching)
        if not added["ok"]:
            return self.say(added["message"], added["message"])
        self.state["focus"] = next((i for i in added["items"] if i["dish_id"] == ready["dish_id"]), None)
        self.state["request"] = {}
        await self._preview()

    async def _at_restaurant(self, name: str, waiting: dict) -> None:
        food = _unpack(waiting.get("request"))
        food.restaurant = name.lower()
        await self._order(Turn("order", food=food))

    # ---------------------------------------------------------------- orders that exist

    async def _orders(self, order_id: str | None = None) -> list[dict]:
        """Every order that is on its way, newest first. If there is none, the last order. If there is none at all, nothing."""
        newest = await self._call("track_order", order_id=order_id)
        others = [await self._call("track_order", order_id=other) for other in newest.get("other_active_orders", [])[:3]]
        return [newest, *others] if newest["ok"] else []

    async def _track(self, turn: Turn) -> None:
        orders = await self._orders(turn.order_id)
        if not orders and self.cart["items"]:
            self.say("Nothing is on its way yet, because you haven't ordered.", "Abhi raaste mein kuch nahi hai, kyunki order nahi hua.")
            return await self._preview(limit=self.state.get("limit"))
        if not orders:
            self.say("You have no orders yet. What would you like to eat?", "Abhi tak koi order nahi hai. Kya khaoge?")
            self._wait("mood")
            return self._offer("Something spicy", "What do you suggest?")
        orders = _matching(orders, turn.food) or orders
        order = orders[0]
        moving, can_cancel = order["status"] not in ("DELIVERED", "CANCELLED"), any(o["can_cancel"] for o in orders)
        self.cards += [{"type": "order", **o} for o in orders]
        if turn.topic in ("what", "price"):
            items, total = _items(order), rupees(order["total"])
            self.say(f"You ordered {items} from {order['restaurant_name']}, for {total}.", f"Tumne {_aur(items)} order kiya, {order['restaurant_name']} se, {total} mein.")
        elif turn.topic == "change":
            self.say("I can't change an order once it is placed.", "Order place hone ke baad badal nahi sakta.")
            if can_cancel:
                self.say("I can still cancel it, and then you can order again.", "Cancel karke dobara order kar sakte ho.")
        elif turn.topic == "rider":
            self.say("I can't reach the rider, but I can see where the order is.", "Rider se main baat nahi kar sakta, par order kahan hai ye dikhta hai.")
        elif turn.topic == "keep":
            self.say("Okay, I won't cancel anything.", "Theek hai, kuch cancel nahi karunga.")
        elif turn.topic == "late" and moving:
            self.say("Sorry about the wait.", "Der ke liye sorry.")
        for o in orders:
            self.say(_progress(o), _progress(o, hinglish=True))
        if turn.topic == "history":
            self.say("All your orders are on the Past orders page.", "Saare orders Past orders page par hain.")
        self._offer("Cancel my order" if can_cancel and turn.topic != "keep" else "", "Open past orders" if turn.topic == "history" else "", "Order something else")

    async def _cancel_order(self, turn: Turn) -> None:
        """Cancelling cannot be undone. Plain words act at once. Anything less plain is asked first."""
        waiting = self.state.get("waiting") or {}
        asked = waiting.get("orders", []) if waiting.get("for") in ("cancel", "which_order") else []
        if asked and (turn.topic == "all" or (turn.number is not None and turn.number < len(asked))):
            for order_id in asked if turn.topic == "all" else [asked[turn.number]]:
                await self._cancel(order_id)
            return

        new_order = bool(self.cart["items"])  # there is a preview on the table, so "cancel the order" may mean that one
        plain = not turn.topic and not self.usage.provider and not new_order  # what an LLM understood is never plain enough
        if plain and (turn.order_id or not (turn.food.dishes or turn.food.restaurant)) and await self._cancel(turn.order_id):
            return
        orders = [o for o in await self._orders(turn.order_id) if o["status"] not in ("DELIVERED", "CANCELLED")]
        if not orders:
            return await self._no(turn)
        matching = _matching(orders, turn.food)
        if new_order:
            self.say("Okay, nothing new was ordered.", "Theek hai, naya order nahi hua.")
        can = [o for o in matching or orders if o["can_cancel"]]
        if not can:
            self.cards.append({"type": "order", **orders[0]})
            self.say(f"{_progress(orders[0])} It can't be cancelled any more.", f"{_progress(orders[0], hinglish=True)} Ab cancel nahi ho sakta.")
            self._wait(None)
            return self._offer("Track my order")
        if plain and len(matching) == 1 and matching == can:  # "cancel the dosa", and one order has a dosa
            await self._cancel(can[0]["order_id"])
            return
        self._wait("cancel" if len(can) == 1 else "which_order", orders=[o["order_id"] for o in can])
        if len(can) == 1:
            self.say(
                f"Your order from {can[0]['restaurant_name']}, {_items(can[0])}, can still be cancelled. Should I cancel it?",
                f"{can[0]['restaurant_name']} wala order, {_aur(_items(can[0]))}, abhi cancel ho sakta hai. Cancel kar doon?",
            )
            return self._offer("Yes, cancel it", "No, keep it")
        listed = "; ".join(f"{_items(o)} from {o['restaurant_name']}" for o in can)
        self.say(f"You have {len(can)} orders on the way: {listed}. Which one should I cancel?", f"{len(can)} order raaste mein hain: {_aur(listed)}. Kaunsa cancel karun?")
        self._offer(*[f"Cancel {o['order_id']}" for o in can[:3]], "No, keep them")

    async def _cancel(self, order_id: str | None) -> bool:
        """The only place that cancels an order. Returns False if the shop wants to know which one."""
        order = await self._call("cancel_order", order_id=order_id)
        if order["error"]["code"] == "WHICH_ORDER":
            return False
        self._wait(None)
        if order["ok"]:
            self.state.pop("ordered", None)
            self.cards.append({"type": "order", **order})
            place, total = order["restaurant_name"], rupees(order["total"])
            self.say(order["message"], f"{place} ka order {order['order_id']} cancel kar diya. {total} nahi lagenge.")
        else:
            self.say(order["message"], order["message"])
        self._offer("Order something else")
        return True

    async def _problem(self, turn: Turn) -> None:
        self.say(
            "I'm sorry about that. I can't give refunds, pass on complaints or bring in a person. I can show where your order is, or cancel it before it leaves the kitchen.",
            "Iske liye sorry. Refund, complaint ya kisi insaan se baat main nahi karwa sakta. Order kahan hai ye dikha sakta hoon, ya kitchen se nikalne se pehle cancel kar sakta hoon.",
        )
        self._offer("Track my order", "Order something else")

    # ---------------------------------------------------------------- the profile

    async def _remember_allergy(self, allergens: list[str]) -> None:
        """The one profile change Genie makes by itself, because it can only make things safer."""
        profile = self.user.profile
        new = [a for a in clean_allergens(allergens) if a not in (profile.allergens or [])]
        if not new:
            return
        profile.allergens = [*(profile.allergens or []), *new]
        await self.db.commit()
        names = " and ".join(label(a) for a in new)
        self.say(f"Noted, I've added {names} to your allergies.", f"Theek hai, {_aur(names)} tumhari allergy list mein daal diya.")

    async def _diet(self, turn: Turn) -> None:
        """ "I'm vegetarian". A stricter diet applies for this chat. A looser one needs the Profile page."""
        stated, saved = turn.food.diet, self.user.profile.diet
        order = ("nonveg", "eggetarian", "veg", "jain")
        no_dairy = "dairy" in self._avoid(turn.food) and "vegan" in self.raw.lower()  # vegan also means no dairy
        if order.index(stated) > order.index(saved) or no_dairy:
            self.state["diet"] = stated if order.index(stated) > order.index(saved) else saved
            food = f"{DIET_LABELS[self.state['diet']]} food" + (" without dairy" if no_dairy else "")
            self.say(f"Okay, only {food} in this chat.", f"Theek hai, is chat mein sirf {food}.")
        else:
            self.say(f"Noted. Your profile already says {DIET_LABELS[saved]}.", f"Haan, profile mein {DIET_LABELS[saved]} hai.")
        self._wait("mood")
        self.say("What are you in the mood for?", "Kya khane ka mann hai?")
        self._offer("Something spicy", "Something light", "What do you suggest?")

    async def _allergy(self, turn: Turn) -> None:
        if not turn.food.avoid:
            self.say("What are you allergic to? I'll keep it out of everything.", "Kis cheez se allergy hai? Main use door rakhunga.")
            self._wait("allergy")
            return self._offer("Peanuts", "Dairy", "Gluten")
        await self._remember_allergy(turn.food.avoid)
        if unlisted := " or ".join(label(a) for a in clean_allergens(turn.food.avoid) if a not in ALLERGENS):  # every preview repeats this
            self.say(
                f"Menus say nothing about {unlisted}, so I can't check for it. Please ask the restaurant before you order.",
                f"Menu mein {_aur(unlisted)} ke baare mein kuch nahi likha hota, to main check nahi kar sakta. Order se pehle restaurant se pooch lena.",
            )
        if not self.sentences:
            self.say("That's already on your allergy list, so I keep it out of everything.", "Wo pehle se tumhari allergy list mein hai.")
        for line in self.cart["items"]:
            hits = set(line["allergens"]) & set(turn.food.avoid)
            if hits and not line.get("for_name") and await self._update(line["dish_id"], 0):
                self.say(f"I took {line['name']} out of your cart, because it contains {label(hits.pop())}.", f"{line['name']} cart se hata diya.")
        if self.cart["items"]:  # the rest is still fine
            return await self._preview(limit=self.state.get("limit"))
        self._wait("mood")
        self.say("What would you like to eat?", "Ab kya khaoge?")
        self._offer("Something spicy", "Something light", "What do you suggest?")

    async def _not_from_chat(self, turn: Turn) -> None:
        """No tool can change an address or relax a diet. So nothing Genie reads can trick it into doing so."""
        what = "address" if turn.kind == "address" else "diet, allergies or budget"
        self.say(
            f"I can't change your {what} from chat. That's on purpose, so nothing I read can redirect your food or loosen your safety rules. You can change it on the Profile page.",
            "Address, diet ya allergy chat se nahi badal sakta, taaki koi galat message use badal na de. Profile page par badal sakte ho.",
        )
        self._offer("Open my profile")

    async def _about_dish(self, turn: Turn) -> None:
        if turn.food.dishes:
            return await self._about_named_dish(turn)
        dish = self.state.get("focus") or next(iter(self.state.get("options") or []), None) or (self.cart["items"] or [None])[-1]
        if not dish:
            return await self._unknown(turn)
        self.say(*self._facts(dish, turn.topic, normalise(self.raw)))
        if self._is_waiting("confirm"):
            self.say("Shall I order it?", "Order kar doon?")
            return self._still_asking("Yes, order it", "Something else")
        self._offer("Order it", "Something else")

    async def _about_named_dish(self, turn: Turn) -> None:
        """ "Is the pav bhaji vegetarian?" Answers from the menu. Nothing goes into the cart."""
        wanted = turn.food.dishes[0]
        known = [*self.cart["items"], *(self.state.get("options") or [])]
        dish = next((d for d in known if _named(d, wanted)), None)
        if dish:
            self.say(*self._facts(dish, turn.topic, turn.target))
            if any(i["dish_id"] == dish["dish_id"] for i in self.cart["items"]) and self._is_waiting("confirm"):
                self.say("Shall I order it?", "Order kar doon?")
                return self._still_asking("Yes, order it", "Something else")
            return self._offer("Show my cart" if self.cart["items"] else "", "Something else")
        found = await self._search(turn.food)
        if not found["results"]:
            return await self._nothing_found(found, turn.food, 1, question=True)
        dish = found["results"][0]["matching_dishes"][0]
        self.say(*self._facts(dish, turn.topic, turn.target))
        if self.cart["items"]:
            return self._offer("Show my cart", "Something else")
        self.say(f"Shall I set one up from {dish['restaurant_name']}?", f"{dish['restaurant_name']} se ek mangwaun?")
        self.state["options"] = [d for r in found["results"] for d in r["matching_dishes"]][:6]
        self._wait("choice")
        self._offer("Yes, set it up", "Something else")

    def _facts(self, dish: dict, topic: str, asked_about: str) -> tuple[str, str]:
        """One sentence about a dish, in both languages. Every fact comes from the menu."""
        name, listed, price = dish["name"], [label(a) for a in dish.get("allergens", [])], rupees(dish["price"])
        if topic == "allergens":
            in_name = name.lower().split()
            asked = [a for word in asked_about.split() if word not in in_name for a in ALLERGEN_WORDS.get(word, ())]
            if asked:
                hits = [label(a) for a in dict.fromkeys(asked) if a in dish.get("allergens", [])]
                if hits:
                    return f"Yes, {name} contains {_either(hits, 'and')}.", f"Haan, {name} mein {_aur(_either(hits, 'and'))} hai."
                wanted = _either(list(dict.fromkeys(label(a) for a in asked)))
                return f"No {wanted} is listed for {name}.", f"{name} mein {_aur(wanted)} nahi likha hai."
            if not listed:
                return f"{name} lists no allergens.", f"{name} mein koi allergen nahi likha hai."
            return f"{name} lists {_either(listed, 'and')}.", f"{name} mein {_aur(_either(listed, 'and'))} hai."
        spice, rating = dish["spice_level"], dish.get("rating")
        minutes = dish.get("eta_minutes") or self.cart.get("eta_minutes")
        heat = ["not spicy at all", "very mild", "mild", "medium hot", "hot", "very hot"][spice]
        teekha = ["bilkul teekha nahi", "bahut kam teekha", "kam teekha", "thoda teekha", "teekha", "bahut teekha"][spice]
        kind, kism = {"veg": ("vegetarian", "vegetarian hai"), "egg": ("made with egg", "mein egg hai"), "nonveg": ("not vegetarian", "vegetarian nahi hai")}[dish["veg_type"]]
        if topic == "veg" and "jain_friendly" in dish and "jain" in normalise(self.raw).split():
            kind, kism = ("marked Jain friendly", "Jain friendly hai") if dish["jain_friendly"] else ("not marked Jain friendly", "Jain friendly nahi hai")
        return {
            "spice": (f"{name} is {heat}, {spice} out of 5.", f"{name} {teekha} hai, 5 mein se {spice}."),
            "price": (f"{name} is {price} each.", f"{name} {price} ka hai."),
            "why": (
                f"{name} came out on top for rating, delivery time and price among the dishes that fit what you asked.",
                f"Rating, time aur price mila kar {name} sabse achha nikla.",
            ),
            "time": (f"About {minutes} minutes to your door.", f"Lagbhag {minutes} minute mein pahunchega."),
            "rating": (f"{name} is rated {rating} out of 5.", f"{name} ki rating 5 mein se {rating} hai.") if rating
            else (f"I don't have a rating for {name} here.", f"{name} ki rating mere paas nahi hai."),
            "veg": (f"{name} is {kind}.", f"{name} {kism}."),
            "nutrition": (f"The menu doesn't list calories or nutrition for {name}.", f"Menu mein {name} ki calories nahi likhi hain."),
            "what": (
                f"{name} is {kind} and {heat}. It lists {_either(listed, 'and') if listed else 'no allergens'}, and costs {price}.",
                f"{name} {kism}, {teekha} hai, aur {price} ka hai.",
            ),
        }.get(topic, (f"{name} is {price}.", f"{name} {price} ka hai."))  # fmt: skip

    # ---------------------------------------------------------------- small talk

    async def _greet(self, turn: Turn) -> None:
        name = f" {self.user.name}" if self.user.name else ""
        past = await self._call("get_usuals")
        ready = next((u for u in past.get("usuals", []) if u["can_order_now"]), None)
        if ready:
            self.say(f"Hi{name}. Your usual {ready['name']} from {ready['restaurant_name']}, or something new?", f"Namaste{name}. Wahi {ready['name']}, ya kuch naya?")
            self._offer("The usual", "Something new", "What do you suggest?")
        else:
            self.say(f"Hi{name}. What would you like to eat?", f"Namaste{name}. Kya khaoge?")
            self._offer("Something spicy", "Something light", "What do you suggest?")
        self._wait("mood")

    async def _thanks(self, turn: Turn) -> None:
        if self._is_waiting("confirm"):  # "great" is friendly, but it is not a yes
            if turn.topic == "bye":
                return self.say("Bye. Nothing was ordered, and your cart will be here when you come back.", "Bye. Kuch order nahi hua, cart yahin milega.")
            self.say("Shall I order it?", "Order kar doon?")
            return self._still_asking("Yes, order it", "Other options", "No")
        if self._is_waiting("choice") and turn.topic != "bye":
            return self.say("Which one should I set up?", "Kaunsa chahiye?")
        opening = {"bye": ("Bye.", "Bye."), "praise": ("Glad to hear it.", "Achha laga sunkar.")}.get(turn.topic, ("You're welcome.", "Koi baat nahi."))
        self.say(*opening)
        if self.state.get("ordered") and turn.topic != "praise":
            self.say("Enjoy your food.", "Maze se khao.")

    async def _help(self, turn: Turn) -> None:
        self.say(
            "Tell me what you want in your own words, with any limits. I check your diet and allergies, show you a preview, and order only after you say yes. "
            'Try "2 masala dosa under 600", "something light in 30 minutes" or "the usual".',
            'Apne shabdon mein batao, jaise "do masala dosa 600 ke andar" ya "kuch halka 30 minute mein". Pehle preview dikhega, order haan bolne par hi hoga.',
        )
        self._offer("Something spicy", "The usual", "What do you suggest?")

    # ---------------------------------------------------------------- helpers

    async def _call(self, tool: str, **arguments) -> dict:
        """Call a tool and fill in the optional fields it left out, so the code above can read them directly."""
        await self.db.commit()  # the tool uses its own connection, so give ours back while we wait for it
        answer = await self.tools.call(tool, **arguments)
        if answer["ok"] and tool in ("add_to_cart", "update_cart_item", "view_cart"):
            self.cart = {"items": [], "total": 0, "restaurant_id": None, "restaurant_name": None, **answer}
        for key, empty in {"results": [], "items": [], "total": 0, "message": "", "error": {"code": "", "message": ""}, "warnings": []}.items():
            answer.setdefault(key, empty)
        return answer

    def _is_elsewhere(self, dish_id: str) -> bool:
        """Is this dish from a different restaurant than the cart? Uses the options we already have."""
        known = {o["dish_id"]: o["restaurant_id"] for o in self.state.get("options") or []}
        return bool(self.cart["items"]) and known.get(dish_id, self.cart["restaurant_id"]) != self.cart["restaurant_id"]

    def say(self, english: str, hinglish: str) -> None:
        self.sentences.append(hinglish if self.state.get("lang") == "hi" else english)

    def _offer(self, *chips: str) -> None:
        self.chips = [c for c in chips if c][:4]

    def _wait(self, kind: str | None, **details) -> None:
        self.state["waiting"] = {"for": kind, **{k: v for k, v in details.items() if v}} if kind else None
        self.asked = bool(kind)

    def _still_asking(self, *chips: str) -> None:
        """This answer repeats the question about the open preview, so a yes to it still counts."""
        self.asked = True
        self._offer(*chips)

    def _is_waiting(self, kind: str) -> bool:
        return (self.state.get("waiting") or {}).get("for") == kind

    def _avoid(self, food: FoodRequest | None = None) -> list[str]:
        """Anything the user asked to avoid in this chat stays avoided until the chat ends."""
        kept = self.state.get("avoid", [])
        self.state["avoid"] = list(dict.fromkeys([*kept, *(food.avoid if food else [])]))
        return self.state["avoid"]

    def _choose_language(self, message: str) -> None:
        if is_hinglish(message):
            self.state["lang"] = "hi"
        elif len(message.split()) >= 3:
            self.state["lang"] = "en"  # short answers such as "2" or "ok" keep the current language

    def _why(self, dish: dict, food: FoodRequest) -> str:
        """Say why this dish was chosen, using only facts from the search result."""
        facts = [f"Rated {dish['rating']}"]
        if food.min_spice is not None or food.max_spice is not None:
            facts.append(f"spice {dish['spice_level']} of 5")
        avoiding = [a for a in dict.fromkeys([*(self.user.profile.allergens or []), *self._avoid()]) if a in ALLERGENS]
        if avoiding:
            facts.append(f"no {' or '.join(label(a) for a in avoiding[:3])} listed")
        return ", ".join(facts) + "."


# ---------------------------------------------------------------- small pure functions

_BEYOND = {
    "payment": ("Twiggy takes no payments yet, so there is nothing to pay. The total only shows what it would cost.", "Twiggy abhi payment nahi leta, to kuch pay nahi karna. Total sirf dikhane ke liye hai."),
    "offers": ("There are no offers or coupons on Twiggy. The price you see is the price.", "Twiggy par offer ya coupon nahi hain. Jo price dikhta hai, wahi hai."),
    "later": ("I can't order for later. The kitchen starts as soon as you say yes.", "Baad ke liye order nahi kar sakta. Haan bolte hi kitchen shuru ho jata hai."),
    "note": ("I can't send notes to the kitchen, so the food comes the way the menu says.", "Kitchen ko note nahi bhej sakta, khana menu jaisa hi aayega."),
}  # fmt: skip
_ONLY_OK = re.compile(r"^ (?:(?:ok|okay|okey|alright|theek|thik|hai|sure|thanks|thank|you|,) )+$")


def _only_avoids(food: FoodRequest) -> bool:
    """ "No peanuts" says what to leave out, and nothing about what to order."""
    return not (
        food.dishes or food.categories or food.cuisine or food.restaurant or food.not_sold or food.max_price or food.max_minutes
        or food.sort or food.min_spice is not None or food.max_spice is not None or food.my_budget
    )  # fmt: skip


def _half_read(turn: Turn) -> bool:
    """The rules found something to search for, but a good part of the message meant nothing to them."""
    food = turn.food
    unread = len(food.unknown) + sum(len(d.unknown) for d in food.dishes) + len(food.not_sold)
    return turn.kind in ("order", "vague", "browse", "swap") and (unread >= 2 or bool(food.not_sold and food.dishes))


def _keep_limits(turn: Turn, rules: FoodRequest) -> Turn:
    """An allergy, a diet or a limit that the rules did read still counts, whatever the LLM made of the message."""
    food = turn.food
    food.avoid = list(dict.fromkeys([*rules.avoid, *food.avoid]))
    food.avoid_words = list(dict.fromkeys([*rules.avoid_words, *food.avoid_words]))
    food.has_allergy, food.diet = rules.has_allergy, rules.diet
    food.max_price, food.max_minutes = rules.max_price or food.max_price, rules.max_minutes or food.max_minutes
    return turn


def _quantity(food: FoodRequest) -> int:
    first = food.dishes[0].quantity if food.dishes else None
    return min(first or food.people or food.number or 1, cart.MAX_QUANTITY)


def _fits(dish: dict, words: list[str]) -> bool:
    known = set(dish["name"].lower().replace("(", " ").replace(")", " ").split()) | tags_for(dish["name"], "")
    return all(w in known for w in words)


def _named(dish: dict, wanted: WantedDish) -> bool:
    return bool(wanted.words) and _fits(dish, wanted.words)


def _match_dishes(menu: list[dict], food: FoodRequest, count: int) -> tuple[list[tuple[dict, int]], list[str]]:
    """Pair every dish the user asked for with the best one on this menu. Also returns what could not be found."""
    if not food.dishes:
        return [(menu[0], count)], []
    picks, missing, used = [], [], set()
    for wanted in food.dishes:
        dish = next((d for d in menu if d["dish_id"] not in used and _fits(d, wanted.words)), None)
        if dish:
            used.add(dish["dish_id"])
            picks.append((dish, min(wanted.quantity or food.people or 1, cart.MAX_QUANTITY)))
        else:
            missing.append(wanted.text)
    return picks or [(menu[0], count)], missing


def _either(names: list[str], word: str = "or") -> str:
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} {word} {names[-1]}" if names else "one of these"


def _aur(text: str) -> str:
    """The same list in Hinglish: "Idli Sambar aur Medu Vada"."""
    return text.replace(" and ", " aur ").replace(" or ", " ya ")


def _items(order: dict) -> str:
    return _either([f"{i['quantity']} x {i['name']}" for i in order["items"]], "and")


def _matching(orders: list[dict], food: FoodRequest) -> list[dict]:
    """The orders that "the dosa" or "the one from Royal Co 19" can mean."""
    return [
        o for o in orders
        if any(_named(i, wanted) for wanted in food.dishes for i in o["items"]) or (food.restaurant and food.restaurant in o["restaurant_name"].lower())
    ]  # fmt: skip


def _progress(order: dict, hinglish: bool = False) -> str:
    """Where an order is, in one or two short sentences. Only facts from track_order."""
    place, left = order["restaurant_name"], order.get("minutes_left")
    english, hindi = {
        "PLACED": (f"{place} has your order {order['order_id']} and still has to accept it.", f"{place} ko order {order['order_id']} mil gaya hai, bas accept hona baaki hai."),
        "ACCEPTED": (f"{place} has accepted your order {order['order_id']}.", f"{place} ne order {order['order_id']} accept kar liya hai."),
        "PREPARING": (f"{place} is cooking your order {order['order_id']}.", f"{place} mein order {order['order_id']} ban raha hai."),
        "OUT_FOR_DELIVERY": (f"Your order {order['order_id']} from {place} is out for delivery.", f"{place} se order {order['order_id']} nikal chuka hai."),
        "DELIVERED": (f"Your order {order['order_id']} from {place} has been delivered.", f"{place} ka order {order['order_id']} deliver ho gaya hai."),
        "CANCELLED": (f"Your order {order['order_id']} from {place} was cancelled.", f"{place} ka order {order['order_id']} cancel ho gaya tha."),
    }[order["status"]]
    if left:
        english, hindi = f"{english} About {left} minute{'s' if left > 1 else ''} left.", f"{hindi} Lagbhag {left} minute aur."
    return hindi if hinglish else english


def _compare(old: dict, new: dict) -> str:
    """Only mentions what actually got better."""
    better = []
    if new["spice_level"] < old["spice_level"]:
        better.append(f"spice {new['spice_level']} instead of {old['spice_level']}")
    if new["price"] < old["price"]:
        better.append(f"{rupees(old['price'] - new['price'])} cheaper each")
    return f" ({', '.join(better)})" if better else ""


def _pack(food: FoodRequest) -> dict:
    """Keep the last request in the chat's saved state, so "other options" knows what it is about."""
    return {
        "dishes": [{"words": d.words, "quantity": d.quantity} for d in food.dishes], "cuisine": food.cuisine,
        "categories": food.categories, "min_spice": food.min_spice, "max_spice": food.max_spice, "max_price": food.max_price,
        "max_minutes": food.max_minutes, "sort": food.sort, "diet": food.diet, "avoid_words": food.avoid_words,
        "restaurant": food.restaurant, "people": food.people, "number": food.number,
    }  # fmt: skip


def _unpack(saved: dict | None) -> FoodRequest:
    saved = dict(saved or {})
    dishes = [WantedDish(words=d["words"], quantity=d["quantity"]) for d in saved.pop("dishes", [])]
    return FoodRequest(dishes=dishes, **{k: v for k, v in saved.items() if v is not None})
