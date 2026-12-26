"""Search and menus.

Search answers one question: which dishes can this person actually have? Unsafe and closed options are never
mixed into the results. They come back separately with the reason, so an assistant can explain itself.
"""

import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.commerce.errors import ShopError
from app.commerce.geo import CITY_CENTRES, distance_km, travel_minutes
from app.commerce.language import CUISINES, FoodRequest, WantedDish, base_name, read_request, tags_for
from app.commerce.safety import Eater, cannot_verify, check_dish, clean_allergens, label
from app.commerce.untrusted import safe_description, safe_name
from app.config import settings
from app.models import Dish, Profile, Restaurant, User
from app.schemas import (
    AppliedFilters,
    BlockedMatch,
    ClosedMatch,
    DishCard,
    MenuResult,
    NameMatch,
    RestaurantCard,
    SearchResult,
)

INDIA = timezone(timedelta(hours=5, minutes=30))
_STRICTNESS = {"nonveg": 0, "eggetarian": 1, "veg": 2, "jain": 3}


def rupees(amount: int) -> str:
    """12345 becomes ₹12,345."""
    return f"₹{amount:,}"


def eater_for(profile: Profile) -> Eater:
    return Eater(diet=profile.diet, allergens=list(profile.allergens or []))


def is_taking_orders(restaurant: Restaurant) -> bool:
    """The live is_open flag decides. Advertised hours are only checked if ENFORCE_OPEN_HOURS is on."""
    if not restaurant.is_open or not settings.enforce_open_hours:
        return restaurant.is_open
    start, end = restaurant.open_hours.split("-")
    clock = datetime.now(INDIA).strftime("%H:%M")
    return start <= clock < end if start < end else clock >= start or clock < end  # "18:00-02:00" crosses midnight


def distance_to(profile: Profile, restaurant: Restaurant) -> float:
    return distance_km(profile.lat, profile.lng, restaurant.lat, restaurant.lng)


def dish_card(dish: Dish, restaurant: Restaurant, profile: Profile, eater: Eater) -> DishCard:
    problems = check_dish(dish, eater)
    return DishCard(
        dish_id=dish.id,
        name=safe_name(dish.name),
        restaurant_id=restaurant.id,
        restaurant_name=safe_name(restaurant.name),
        price=dish.price,
        veg_type=dish.veg_type,
        jain_friendly=dish.jain_friendly,
        spice_level=dish.spice_level,
        allergens=list(dish.allergens),
        rating=dish.rating,
        prep_minutes=dish.prep_minutes,
        eta_minutes=dish.prep_minutes + travel_minutes(distance_to(profile, restaurant)),
        safe_for_user=not problems,
        blocked_reason=" ".join(p.message for p in problems) or None,
    )


def restaurant_card(restaurant: Restaurant, profile: Profile, dishes: list[DishCard]) -> RestaurantCard:
    description, replaced = safe_description(restaurant)
    km = distance_to(profile, restaurant)
    return RestaurantCard(
        restaurant_id=restaurant.id,
        name=safe_name(restaurant.name),
        cuisine=restaurant.cuisine,
        city=restaurant.city,
        rating=restaurant.rating,
        price_band=restaurant.price_band,
        is_open=is_taking_orders(restaurant),
        open_hours=restaurant.open_hours,
        distance_km=round(km, 1),
        eta_minutes=min((d.eta_minutes for d in dishes), default=travel_minutes(km)),
        description=description,
        description_note="Twiggy removed text here that was written to influence AI assistants." if replaced else None,
        matching_dishes=dishes,
    )


# ---------------------------------------------------------------- search

SHELF_SECONDS = 30
_shelf: dict[str, tuple[float, list, list]] = {}


async def _shelf_for(db: AsyncSession, city: str) -> tuple[list[Restaurant], list[Dish]]:
    """Every restaurant and dish in a city, remembered for 30 seconds, because reading 500 rows is the slow part.

    Only search uses this. The cart, the preview and the order always read the database. So a restaurant that closed
    a moment ago may still be listed for a few seconds, but it cannot sell anything. The rows are plain copies with
    the same fields as the models, so they can be shared between requests.
    """
    saved = _shelf.get(city)
    if saved is None or time.monotonic() - saved[0] > SHELF_SECONDS:
        rows = await db.execute(select(Restaurant.__table__).where(Restaurant.city == city))
        restaurants = [SimpleNamespace(**row._mapping) for row in rows]
        rows = await db.execute(select(Dish.__table__).where(Dish.restaurant_id.in_([r.id for r in restaurants])))
        dishes = [SimpleNamespace(**row._mapping) for row in rows]
        saved = _shelf[city] = (time.monotonic(), restaurants, dishes)
    return saved[1], saved[2]


@dataclass
class _Candidate:
    dish: Dish
    restaurant: Restaurant
    eta: int
    wanted: set[int]  # which of the requested dishes this one satisfies
    score: float


def _fits_words(dish: Dish, restaurant: Restaurant, wanted: WantedDish) -> bool:
    """'chicken curry' fits Butter Chicken: 'chicken' is in the name and 'curry' is its kind."""
    words = set(dish.name.lower().replace("(", " ").replace(")", " ").split()) | tags_for(dish.name, restaurant.cuisine)
    return all(w in words for w in wanted.words)


def _fits_kind(dish: Dish, restaurant: Restaurant, request: FoodRequest) -> bool:
    tags = tags_for(dish.name, restaurant.cuisine)
    return all(category in tags for category in request.categories)


def _score(dish: Dish, restaurant: Restaurant, eta: int, request: FoodRequest) -> float:
    """Higher is better. Ratings matter most, then speed, then price."""
    score = 0.5 * dish.rating / 5 + 0.2 * restaurant.rating / 5 + 0.2 * (1 - min(eta, 60) / 60)
    score += 0.1 * (1 - min(dish.price, 700) / 700)
    tags = tags_for(dish.name, restaurant.cuisine)
    if not request.dishes and not request.categories:
        # Nobody asked for dessert, so "something under 300" should not be a peanut chikki.
        score += 0.15 if "meal" in tags else -0.25 if tags & {"dessert", "side"} else 0
    if request.dishes and any(" ".join(d.words) in base_name(dish.name).lower() for d in request.dishes):
        score += 0.1  # the words appear in this exact order in the name
    if request.diet == "veg" and "veg" in dish.name.lower().split():
        score += 0.05
    if request.size and f"({request.size})" in dish.name.lower():
        score += 0.5
    if request.min_spice:
        score += 0.03 * dish.spice_level
    return score


def _find_restaurants(name: str, restaurants: list[Restaurant]) -> tuple[list[Restaurant], list[Restaurant]]:
    """Exact matches for a name, and the closest others if there are none."""
    exact = [r for r in restaurants if r.name.lower() == name]
    if not exact and not re.search(r"\d", name):
        exact = [r for r in restaurants if r.name.lower().startswith(name + " ")]
    if exact:
        return exact, []
    asked = name.split()

    def similarity(r: Restaurant) -> int:
        words = r.name.lower().split()
        return 3 * (asked[-1] == words[-1]) + 2 * (asked[0] == words[0]) + (len(asked) > 1 and asked[1] == words[1])

    ranked = sorted((r for r in restaurants if similarity(r) > 0), key=similarity, reverse=True)
    return [], ranked[:3]


def clean_cuisine(value: str | None) -> str | None:
    if not value:
        return None
    exact = {c.lower(): c for c in CUISINES}
    key = " ".join(value.lower().replace("_", " ").replace("-", " ").split())
    if key in exact:
        return exact[key]
    read = read_request(value)
    if read.cuisine:
        return read.cuisine
    if "dessert" in read.categories:
        return "Desserts"
    if "light" in read.categories:
        return "Healthy"
    if any("biryani" in d.words for d in read.dishes):
        return "Biryani"
    return None


async def search(
    db: AsyncSession,
    user: User,
    query: str = "",
    cuisine: str | None = None,
    veg_only: bool = False,
    max_price: int | None = None,
    min_rating: float | None = None,
    max_eta_minutes: int | None = None,
    min_spice: int | None = None,
    max_spice: int | None = None,
    avoid: list[str] | None = None,
    sort_by: str | None = None,
    limit: int = 5,
) -> SearchResult:
    profile = user.profile
    request = read_request(query)

    # Explicit filters win over what was read from the words.
    asked_cuisine = cuisine
    cuisine = clean_cuisine(cuisine) or request.cuisine
    max_price = max_price if max_price is not None else request.max_price
    if max_price is None and request.my_budget:
        max_price = profile.budget
    max_eta = max_eta_minutes if max_eta_minutes is not None else request.max_minutes
    request.min_spice = min_spice if min_spice is not None else request.min_spice
    max_spice = max_spice if max_spice is not None else request.max_spice
    sort_by = sort_by or request.sort or "relevance"
    if asked_cuisine and not cuisine:
        raise ShopError("UNKNOWN_CUISINE", f"Twiggy has no '{asked_cuisine}'. Choose from: {', '.join(CUISINES)}.", 422)

    # A request can make the profile stricter for one search. It can never relax it.
    diets = [profile.diet, "veg" if veg_only else profile.diet, request.diet or profile.diet]
    eater = Eater(
        diet=max(diets, key=lambda d: _STRICTNESS.get(d, 0)),
        allergens=list(dict.fromkeys([*(profile.allergens or []), *request.avoid, *clean_allergens(avoid)])),
    )

    restaurants, dishes = await _shelf_for(db, profile.city)
    applied = AppliedFilters(
        city=profile.city, diet=eater.diet, allergens_avoided=eater.allergens, max_price=max_price,
        max_eta_minutes=max_eta, min_rating=min_rating, min_spice=request.min_spice, max_spice=max_spice, cuisine=cuisine,
    )  # fmt: skip

    # Did they name a restaurant?
    by_id = re.search(r"\br\d{3}\b", query.lower())
    if by_id or request.restaurant:
        name = by_id.group() if by_id else request.restaurant
        found = [r for r in restaurants if r.id.lower() == name] if by_id else None
        similar: list[Restaurant] = []
        if found is None:
            found, similar = _find_restaurants(name, restaurants)
        if not found:
            shown = name.upper() if by_id else name.title()
            hint = f" Closest names: {', '.join(r.name for r in similar)}." if similar else ""
            return SearchResult(
                message=f"There is no restaurant called {shown} in {profile.city}.{hint}",
                next_step="Ask the user which restaurant they meant." if similar else "Ask the user what they would like instead.",
                did_you_mean=[
                    NameMatch(restaurant_id=r.id, name=r.name, cuisine=r.cuisine, is_open=is_taking_orders(r))
                    for r in similar
                ],
                applied=applied,
            )
        named = {r.id for r in found}
    else:
        named = None

    by_restaurant = {r.id: r for r in restaurants}
    travel = {r.id: travel_minutes(distance_to(profile, r)) for r in restaurants}
    open_now = {r.id for r in restaurants if is_taking_orders(r)}

    is_specific = bool(request.dishes or cuisine or request.categories or named)
    only_unsold = bool(request.not_sold) and not is_specific  # "pizza" and nothing else, so nothing can match

    good: list[_Candidate] = []
    blocked: dict[str, str] = {}
    closed: dict[str, Restaurant] = {}
    near_misses: list[_Candidate] = []
    safe_and_open: list[_Candidate] = []
    cheapest: _Candidate | None = None
    served: set[int] = set()  # which of the requested dishes any open place sells at all, safe for this person or not

    def card(c: _Candidate) -> DishCard:
        return dish_card(c.dish, c.restaurant, profile, eater)

    for dish in dishes:
        restaurant = by_restaurant[dish.restaurant_id]
        eta = dish.prep_minutes + travel[restaurant.id]
        problems = check_dish(dish, eater)
        wanted = {i for i, w in enumerate(request.dishes) if _fits_words(dish, restaurant, w)}
        fits_request = (
            (named is None or restaurant.id in named)
            and (bool(wanted) or not (request.dishes or only_unsold))
            and (cuisine is None or restaurant.cuisine == cuisine)
            and _fits_kind(dish, restaurant, request)
        )
        if restaurant.id in open_now and (named is None or restaurant.id in named):
            served |= wanted
        avoided = any(word in dish.name.lower() for word in request.avoid_words)
        if {"onion", "garlic", "pyaz", "lehsun"} & set(request.avoid_words):
            avoided = avoided or not dish.jain_friendly  # the only label that promises no onion or garlic
        fits_limits = (
            (max_price is None or dish.price <= max_price)
            and (max_eta is None or eta <= max_eta)
            and (request.min_spice is None or dish.spice_level >= request.min_spice)
            and (max_spice is None or dish.spice_level <= max_spice)
            and (min_rating is None or restaurant.rating >= min_rating)
            and not avoided
        )
        if problems:
            if fits_request and is_specific:
                plain = base_name(dish.name)
                blocked.setdefault(plain, " ".join(p.message for p in problems).replace(dish.name, plain))
            continue
        if restaurant.id not in open_now:
            if fits_request and fits_limits:
                closed[restaurant.id] = restaurant
            continue
        candidate = _Candidate(dish, restaurant, eta, wanted, _score(dish, restaurant, eta, request))
        if cheapest is None or dish.price < cheapest.dish.price:
            cheapest = candidate
        if fits_limits:
            safe_and_open.append(candidate)
        if fits_request and fits_limits:
            good.append(candidate)
        elif fits_request and not avoided:
            near_misses.append(candidate)

    orders = {
        "price": lambda c: (c.dish.price, -c.score),
        "price_high": lambda c: (-c.dish.price, -c.score),
        "eta": lambda c: (c.eta, -c.score),
        "rating": lambda c: (-c.dish.rating, -c.score),
    }
    good.sort(key=orders.get(sort_by, lambda c: -c.score))

    # Group by restaurant. When several dishes were asked for, places that have all of them come first.
    groups: dict[str, list[_Candidate]] = {}
    for candidate in good:
        groups.setdefault(candidate.restaurant.id, []).append(candidate)
    ranked = sorted(groups.values(), key=lambda g: -len(set().union(*(c.wanted for c in g))))

    results = []
    for group in ranked[: max(1, min(limit, 20))]:
        picks: list[_Candidate] = []
        for i in range(len(request.dishes)):  # the best dish for each thing they asked for
            best = next((c for c in group if i in c.wanted and c not in picks), None)
            picks += [best] if best else []
        size = 8 if len(ranked) == 1 else 3
        picks += [c for c in group if c not in picks][: max(0, size - len(picks))]
        results.append(restaurant_card(group[0].restaurant, profile, [card(c) for c in picks]))

    result = SearchResult(
        results=results,
        total_matches=len(good),
        blocked_matches=[BlockedMatch(name=n, reason=r) for n, r in list(blocked.items())[:4]],
        closed_matches=[
            ClosedMatch(restaurant_id=r.id, name=r.name, open_hours=r.open_hours) for r in list(closed.values())[:3]
        ],
        applied=applied,
    )
    if not good:
        result.alternatives = _alternatives(safe_and_open, request, cuisine, card)
    all_closed = named is not None and not named & open_now
    closest = [card(min(near_misses, key=key)) for key in (lambda c: c.dish.price, lambda c: c.eta)] if near_misses else []
    at = safe_name(by_restaurant[next(iter(named))].name) if named and len(named) == 1 else ""
    result.message = _explain(result, request, closest, applied, all_closed, card(cheapest) if cheapest else None, profile.budget, at)
    if unverified := cannot_verify(eater.allergens):
        result.message += f" Menus say nothing about {' or '.join(map(label, unverified))}, so this was not checked for it."
    if good and len(request.dishes) > 1:
        result.message += _what_is_missing(request, served, [c.wanted for c in good], groups, at or profile.city)
    if result.results:
        result.next_step = "Pick the best match, or show a few and let the user choose. Then call add_to_cart."
    elif result.alternatives:
        result.next_step = "Tell the user why, offer the alternatives, and let them choose. Do not add one without asking."
    else:
        result.next_step = "Tell the user why, and ask whether they want to change a limit or try something else."
    return result


def _alternatives(
    pool: list[_Candidate], request: FoodRequest, cuisine: str | None, card: Callable[[_Candidate], DishCard]
) -> list[DishCard]:
    """The closest things this person can have. One per kind of dish, so the choice is a real one."""
    words = {w for d in request.dishes for w in d.words}

    def closeness(c: _Candidate) -> float:
        tags = tags_for(c.dish.name, c.restaurant.cuisine)
        name = set(base_name(c.dish.name).lower().split())
        shared = len(words & (name | tags)) / len(words) if words else 0
        same_kind = sum(category in tags for category in request.categories)
        wrong_kind = "dessert" in tags and "dessert" not in request.categories
        # Someone avoiding shellfish is safer away from a kitchen that is full of it.
        risky = "shellfish" in c.dish.allergens or c.restaurant.cuisine == "Seafood"
        return (
            2 * shared + same_kind + (c.restaurant.cuisine == cuisine) + c.score
            - (0.8 if wrong_kind else 0) - (0.6 if risky else 0)
        )  # fmt: skip

    picked: dict[str, _Candidate] = {}
    for candidate in sorted(pool, key=closeness, reverse=True):
        picked.setdefault(base_name(candidate.dish.name), candidate)
        if len(picked) == 3:
            break
    return [card(c) for c in picked.values()]


def _explain(
    result: SearchResult,
    request: FoodRequest,
    closest: list[DishCard],
    limits: AppliedFilters,
    all_closed: bool,
    cheapest: DishCard | None,
    budget: int | None,
    at: str = "",
) -> str:
    """One or two honest sentences about what was found, written for the assistant and the user.

    "at" is the restaurant they named, if any. What one restaurant lacks says nothing about the rest of the city."""
    city = limits.city
    where = f"at {at}" if at else f"in {city}"
    what = " and ".join(d.text for d in request.dishes) or " ".join(request.not_sold)
    what = what or (f"{limits.cuisine} food" if limits.cuisine else "") or " ".join(request.categories) or "that"
    ignored = [w for w in request.unknown if not re.fullmatch(r"r\d{3}", w)][:5]
    notes = f" These words were not understood and were ignored: {', '.join(ignored)}." if ignored else ""

    if result.results:
        shown = [d for r in result.results for d in r.matching_dishes]
        best = shown[0]
        text = (
            f"{result.total_matches} safe {'match' if result.total_matches == 1 else 'matches'} {where}. Best match: {best.name} from {best.restaurant_name}, "
            f"{rupees(best.price)}, about {best.eta_minutes} minutes."
        )
        if request.not_sold:
            notes += f" Nobody here sells {' or '.join(request.not_sold)}."
        if result.blocked_matches and request.dishes:
            notes += " Left out: " + " ".join(b.reason for b in result.blocked_matches[:2])
        if budget and limits.max_price is None and min(d.price for d in shown) > budget:
            notes += f" Every match costs more than the usual budget of {rupees(budget)}."
        return text + notes

    offer = ""
    if not result.alternatives and cheapest:
        offer = (
            f" Nothing else fits those limits either. The cheapest dish that suits you in {city} is {cheapest.name} from "
            f"{cheapest.restaurant_name} at {rupees(cheapest.price)}."
        )
    if all_closed:
        names = " and ".join(c.name for c in result.closed_matches) or "That restaurant"
        return f"{names} is closed right now and cannot take orders.{offer}"
    if closest:
        reasons = []
        low, quick = closest  # the cheapest and the fastest dish that is what they asked for
        if limits.max_price is not None and low.price > limits.max_price:
            reasons.append(f"the cheapest is {low.name} from {low.restaurant_name} at {rupees(low.price)}")
        if limits.max_eta_minutes is not None and quick.eta_minutes > limits.max_eta_minutes:
            reasons.append(f"the fastest is {quick.name} from {quick.restaurant_name} in {quick.eta_minutes} minutes")
        reason = " and ".join(reasons) or "nothing meets every limit at once"
        return f"Twiggy has {what} {where}, but not within those limits: {reason}.{offer}"
    if result.blocked_matches:
        reasons = " ".join(b.reason for b in result.blocked_matches[:3])
        return f"Every match for {what} {where} breaks your diet or allergies, so none can be ordered. {reasons}{offer}"
    if result.closed_matches:
        names = ", ".join(c.name for c in result.closed_matches)
        return f"The only places in {city} with {what} are closed right now: {names}.{offer}"
    if at:
        return f"{at} does not serve {what}.{notes}{offer}"
    return f"No open restaurant in {city} serves {what}.{notes}{offer}"


def _what_is_missing(request: FoodRequest, served: set[int], suits: list[set[int]], groups: dict, where: str) -> str:
    """For "biryani and gulab jamun": say which one nobody has, which one does not suit, or that no place has both."""
    everything = set(range(len(request.dishes)))
    suitable = set().union(*suits)
    text = ""
    if unsold := [request.dishes[i].text for i in sorted(everything - served)]:
        text += f" Nobody open {'in' if where in CITY_CENTRES else 'at'} {where} sells {' or '.join(unsold)}."
    if unsuitable := [request.dishes[i].text for i in sorted(served - suitable)]:
        text += f" No {' or '.join(unsuitable)} fits the diet, allergies and limits."
    if not text and not any(set().union(*(c.wanted for c in group)) == everything for group in groups.values()):
        text = " No single restaurant has everything asked for, and one order comes from one restaurant."
    return text


# ---------------------------------------------------------------- menu


async def get_restaurant(db: AsyncSession, restaurant_id: str, city: str | None = None) -> Restaurant:
    """Accepts an id such as R001. Also accepts an exact name, because assistants sometimes send one."""
    key = (restaurant_id or "").strip()
    restaurant = await db.get(Restaurant, key.upper())
    if restaurant is None and key:
        rows = await db.scalars(select(Restaurant))
        restaurant = next((r for r in rows if r.name.lower() == key.lower() and city in (None, r.city)), None)
    if restaurant is None:
        raise ShopError(
            "RESTAURANT_NOT_FOUND",
            f"There is no restaurant with the id '{key[:40]}'.",
            404,
            next_step="Use a restaurant_id from search_restaurants, such as R001.",
        )
    return restaurant


async def menu(db: AsyncSession, user: User, restaurant_id: str, only_safe: bool = False) -> MenuResult:
    profile, eater = user.profile, eater_for(user.profile)
    restaurant = await get_restaurant(db, restaurant_id, profile.city)
    rows = await db.scalars(select(Dish).where(Dish.restaurant_id == restaurant.id).order_by(Dish.id))
    cards = [dish_card(d, restaurant, profile, eater) for d in rows]
    safe = [c for c in cards if c.safe_for_user]
    cards.sort(key=lambda c: (not c.safe_for_user, -c.rating, c.price))

    notes = [f"{len(safe)} of {len(cards)} dishes fit your diet and allergies."]
    if not is_taking_orders(restaurant):
        notes.append(f"{restaurant.name} is closed right now and cannot take orders.")
    if restaurant.city != profile.city:
        notes.append(f"It is in {restaurant.city} and does not deliver to {profile.city}.")
    if eater.allergens:
        notes.append(f"Checked for: {', '.join(label(a) for a in eater.allergens)}.")
    return MenuResult(
        message=" ".join(notes),
        restaurant=restaurant_card(restaurant, profile, []),
        dishes=safe if only_safe else cards,
    )
