"""Ideas for right now, based on the time in India and the weather in the user's city.

Weather comes from Open-Meteo, which is free and needs no key. If it is slow or down, the time of day is enough.
"""

import logging
import time
from dataclasses import dataclass
from datetime import datetime

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.commerce.catalog import INDIA, search
from app.commerce.geo import CITY_CENTRES
from app.commerce.language import base_name
from app.models import User
from app.schemas import DishCard, SuggestionResult

log = logging.getLogger("twiggy.weather")
_cache: dict[str, tuple[float, dict | None]] = {}

_RAIN_CODES = {51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 80, 81, 82, 95, 96, 97, 99}  # WMO weather codes


@dataclass
class Moment:
    part: str  # breakfast, lunch, snack, dinner or late
    weather: str | None  # rain, hot, cold or None
    temperature: float | None

    @property
    def reason(self) -> str:
        when = {
            "breakfast": "It's breakfast time",
            "lunch": "It's lunch time",
            "snack": "It's snack time",
            "dinner": "It's dinner time",
            "late": "It's late",
        }[self.part]
        how = {"rain": " and it's raining", "hot": " and it's hot out", "cold": " and it's chilly"}.get(self.weather or "", "")
        return when + how


def part_of_day(hour: int) -> str:
    if 5 <= hour < 11:
        return "breakfast"
    if 11 <= hour < 16:
        return "lunch"
    if 16 <= hour < 19:
        return "snack"
    if 19 <= hour < 23:
        return "dinner"
    return "late"


async def _weather(city: str) -> dict | None:
    """Current weather, remembered for 30 minutes. Returns None if the service cannot be reached."""
    saved = _cache.get(city)
    if saved and time.monotonic() - saved[0] < 1800:
        return saved[1]
    lat, lng = CITY_CENTRES[city]
    data = None
    try:
        async with httpx.AsyncClient(timeout=2.5) as client:
            reply = await client.get(
                "https://api.open-meteo.com/v1/forecast",
                params={"latitude": lat, "longitude": lng, "current": "temperature_2m,weather_code,precipitation"},
            )
            reply.raise_for_status()
            data = reply.json()["current"]
    except (httpx.HTTPError, KeyError, ValueError) as error:
        log.info("weather is unavailable, using the time of day only: %s", type(error).__name__)
    _cache[city] = (time.monotonic(), data)
    return data


async def moment_for(city: str, hour: int | None = None) -> Moment:
    part = part_of_day(datetime.now(INDIA).hour if hour is None else hour)
    current = await _weather(city)
    if not current:
        return Moment(part, None, None)
    degrees = float(current["temperature_2m"])
    if current.get("weather_code") in _RAIN_CODES or float(current.get("precipitation") or 0) > 0:
        return Moment(part, "rain", degrees)
    return Moment(part, "hot" if degrees >= 32 else "cold" if degrees <= 18 else None, degrees)


# What to look for. The first idea that has a safe match in the user's city wins its place.
_BY_WEATHER = {
    "rain": ["pav bhaji", "spicy noodles", "chole bhature"],
    "hot": ["salad", "lemon rice", "fruit custard"],
    "cold": ["khichdi", "dal makhani", "biryani"],
}
_BY_TIME = {
    "breakfast": ["idli sambar", "masala dosa", "aloo paratha", "rava upma"],
    "lunch": ["thali", "biryani", "paneer", "lunch"],
    "snack": ["pani puri", "vada pav", "medu vada", "snack"],
    "dinner": ["biryani", "curry", "noodles", "dinner"],
    "late": ["roll", "fried rice", "dessert", "fastest dinner"],
}


async def suggest(db: AsyncSession, user: User, count: int = 3, hour: int | None = None) -> SuggestionResult:
    """A few different dishes and why. Everything goes through search, so it is already safe for the user."""
    moment = await moment_for(user.profile.city, hour)
    ideas = _BY_WEATHER.get(moment.weather or "", []) + _BY_TIME[moment.part] + ["", "", ""]
    picked: dict[str, DishCard] = {}
    for words in ideas:
        found = await search(db, user, query=words, max_price=user.profile.budget, limit=4)
        fresh = [d for r in found.results for d in r.matching_dishes if base_name(d.name) not in picked]
        if fresh:
            picked[base_name(fresh[0].name)] = fresh[0]
        if len(picked) == count:
            break
    names = ", ".join(f"{d.name} from {d.restaurant_name}" for d in picked.values())
    message = f"{moment.reason} in {user.profile.city}. Ideas: {names}." if picked else "Nothing suitable is open right now."
    return SuggestionResult(message=message, reason=moment.reason, dishes=list(picked.values()))
