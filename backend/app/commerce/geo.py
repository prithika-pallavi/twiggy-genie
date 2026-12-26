"""Cities, addresses, distance and delivery time."""

import math

from app.config import settings

# The centre of each city, and a few well known areas people can pick as their address.
CITY_CENTRES: dict[str, tuple[float, float]] = {
    "Bengaluru": (12.9716, 77.5946),
    "Mumbai": (19.0760, 72.8777),
    "Delhi": (28.6139, 77.2090),
    "Hyderabad": (17.3850, 78.4867),
    "Chennai": (13.0827, 80.2707),
    "Pune": (18.5204, 73.8567),
}

AREAS: dict[str, dict[str, tuple[float, float]]] = {
    "Bengaluru": {
        "MG Road": (12.9756, 77.6068),
        "Indiranagar": (12.9784, 77.6408),
        "Koramangala": (12.9352, 77.6245),
        "Jayanagar": (12.9308, 77.5838),
        "Malleshwaram": (13.0031, 77.5643),
        "Hebbal": (13.0354, 77.5988),
    },
    "Mumbai": {
        "Bandra": (19.0596, 72.8295),
        "Andheri": (19.1136, 72.8697),
        "Dadar": (19.0178, 72.8478),
        "Powai": (19.1176, 72.9060),
        "Kurla": (19.0726, 72.8845),
        "Chembur": (19.0522, 72.9005),
    },
    "Delhi": {
        "Connaught Place": (28.6315, 77.2167),
        "Karol Bagh": (28.6514, 77.1907),
        "Hauz Khas": (28.5494, 77.2001),
        "Lajpat Nagar": (28.5677, 77.2433),
        "Civil Lines": (28.6814, 77.2226),
        "Saket": (28.5245, 77.2066),
    },
    "Hyderabad": {
        "Banjara Hills": (17.4126, 78.4482),
        "Charminar": (17.3616, 78.4747),
        "Secunderabad": (17.4399, 78.4983),
        "Jubilee Hills": (17.4326, 78.4071),
        "Dilsukhnagar": (17.3688, 78.5247),
        "Begumpet": (17.4447, 78.4664),
    },
    "Chennai": {
        "T Nagar": (13.0418, 80.2341),
        "Mylapore": (13.0368, 80.2676),
        "Anna Nagar": (13.0850, 80.2101),
        "Adyar": (13.0012, 80.2565),
        "Egmore": (13.0732, 80.2609),
        "Nungambakkam": (13.0569, 80.2425),
    },
    "Pune": {
        "Shivajinagar": (18.5314, 73.8446),
        "Koregaon Park": (18.5362, 73.8940),
        "Kothrud": (18.5074, 73.8077),
        "Viman Nagar": (18.5679, 73.9143),
        "Camp": (18.5122, 73.8860),
        "Hadapsar": (18.5089, 73.9260),
    },
}

CITY_NAMES = {
    "bangalore": "Bengaluru", "bengaluru": "Bengaluru", "blr": "Bengaluru",
    "bombay": "Mumbai", "mumbai": "Mumbai",
    "delhi": "Delhi", "new delhi": "Delhi",
    "hyderabad": "Hyderabad", "hyd": "Hyderabad",
    "madras": "Chennai", "chennai": "Chennai",
    "poona": "Pune", "pune": "Pune",
}  # fmt: skip


def clean_city(name: str | None) -> str | None:
    """'bangalore' becomes 'Bengaluru'. Returns None for a city Twiggy does not serve."""
    return CITY_NAMES.get((name or "").strip().lower())


def locate(city: str, area: str | None = None) -> tuple[float, float]:
    """Coordinates for an area, or for the city centre when the area is not known."""
    for name, point in AREAS[city].items():
        if area and name.lower() in area.lower():
            return point
    return CITY_CENTRES[city]


def distance_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Straight line distance between two points on Earth (the haversine formula)."""
    a1, a2 = math.radians(lat1), math.radians(lat2)
    d_lat, d_lng = a2 - a1, math.radians(lng2 - lng1)
    h = math.sin(d_lat / 2) ** 2 + math.cos(a1) * math.cos(a2) * math.sin(d_lng / 2) ** 2
    return 2 * 6371 * math.asin(math.sqrt(h))


def travel_minutes(km: float) -> int:
    """How long a rider needs. Rounded up, because arriving early is better than arriving late."""
    return math.ceil(km * settings.road_factor / settings.travel_speed_kmh * 60)
