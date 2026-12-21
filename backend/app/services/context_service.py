"""Live Open-Meteo weather + timezone-aware meal recommendations (Stages E & F).

Rules:
- Uses ONLY coarse city centroids for Open-Meteo (minimal external location disclosure).
- Caches responses in-memory for 10 minutes; strict 5s timeout; NEVER fabricates weather data.
- Handles overnight opening hours (e.g. 18:00-02:00), while explicit is_open=False ALWAYS blocks.
- Recommendations flow through catalog_service.search_restaurants so diet/allergen/budget hold.
"""

import re
import time
from datetime import UTC, datetime
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.policies import SUPPORTED_CITY_CENTROIDS
from app.schemas.commerce import SearchRestaurantsRequest
from app.services import catalog_service

# WMO weather interpretation codes (https://open-meteo.com/en/docs)
_WMO_LABELS: dict[int, tuple[str, str]] = {
    0: ("Clear sky", "clear"),
    1: ("Mainly clear", "clear"),
    2: ("Partly cloudy", "cloudy"),
    3: ("Overcast", "cloudy"),
    45: ("Foggy", "cool"),
    48: ("Rime fog", "cool"),
    51: ("Light drizzle", "rainy"),
    53: ("Drizzle", "rainy"),
    55: ("Heavy drizzle", "rainy"),
    61: ("Light rain", "rainy"),
    63: ("Rain", "rainy"),
    65: ("Heavy rain", "rainy"),
    80: ("Rain showers", "rainy"),
    81: ("Moderate showers", "rainy"),
    82: ("Heavy showers", "rainy"),
    95: ("Thunderstorm", "rainy"),
}

_OPEN_HOURS_RE = re.compile(r"^(\d{1,2}):(\d{2})\s*-\s*(\d{1,2}):(\d{2})$")

# Process-local TTL cache keyed by city (avoids unnecessary external API calls)
_WEATHER_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_CACHE_TTL_SECONDS = 600.0


def clear_weather_cache() -> None:
    _WEATHER_CACHE.clear()


def resolve_safe_timezone(tz_name: str | None) -> tuple[str, ZoneInfo]:
    candidate = (tz_name or "Asia/Kolkata").strip()
    try:
        return candidate, ZoneInfo(candidate)
    except ZoneInfoNotFoundError:
        return "Asia/Kolkata", ZoneInfo("Asia/Kolkata")


def get_meal_context_for_time(now_local: datetime) -> dict[str, Any]:
    """Map local clock hour to meal context without inventing unsupported categories."""
    hour = now_local.hour
    if 6 <= hour < 11:
        return {
            "slot": "breakfast",
            "label": "Breakfast",
            "suggestion_hint": "South Indian & light morning dishes",
            "cuisine_hint": "South Indian",
        }
    if 11 <= hour < 16:
        return {
            "slot": "lunch",
            "label": "Lunch",
            "suggestion_hint": "Hearty midday bowls, biryani, and thalis",
            "cuisine_hint": None,
        }
    if 16 <= hour < 19:
        return {
            "slot": "evening_snack",
            "label": "Evening snacks",
            "suggestion_hint": "Chaat, street food, and light snacks",
            "cuisine_hint": "Street Food",
        }
    if 19 <= hour < 23:
        return {
            "slot": "dinner",
            "label": "Dinner",
            "suggestion_hint": "Warm comforting curries, biryani, and mains",
            "cuisine_hint": None,
        }
    return {
        "slot": "late_night",
        "label": "Late night",
        "suggestion_hint": "Currently open venues serving overnight",
        "cuisine_hint": None,
    }


def is_within_open_hours(open_hours: str, now_local: datetime, *, explicit_is_open: bool) -> bool:
    """Evaluate venue hours including overnight ranges (18:00-02:00).

    Explicit is_open=False ALWAYS returns False regardless of clock time.
    """
    if not explicit_is_open:
        return False
    m = _OPEN_HOURS_RE.match(open_hours.strip())
    if not m:
        return explicit_is_open
    oh, om, ch, cm = (int(x) for x in m.groups())
    start_min = oh * 60 + om
    end_min = ch * 60 + cm
    cur_min = now_local.hour * 60 + now_local.minute
    if start_min <= end_min:
        return start_min <= cur_min < end_min
    # Overnight wrap (e.g., 18:00-02:00)
    return cur_min >= start_min or cur_min < end_min


def weather_recommendation_profile(temp_c: float | None, category: str | None) -> dict[str, Any]:
    """Derive contextual food mood (NOT medical advice) from observed weather."""
    if category == "rainy":
        return {
            "mood": "warm_comfort",
            "reason": "Rainy weather — warm comfort dishes and crisp snacks pair nicely.",
            "min_spice_level": 2,
            "max_spice_level": None,
        }
    if temp_c is not None and temp_c >= 30.0:
        return {
            "mood": "light_refreshing",
            "reason": "Warm weather — lighter, milder dishes feel refreshing right now.",
            "min_spice_level": None,
            "max_spice_level": 2,
        }
    if temp_c is not None and temp_c <= 20.0:
        return {
            "mood": "warm_cozy",
            "reason": "Cooler weather — warm spiced meals fit the moment.",
            "min_spice_level": 2,
            "max_spice_level": None,
        }
    return {
        "mood": "balanced",
        "reason": "Pleasant weather — balanced everyday picks from open restaurants.",
        "min_spice_level": None,
        "max_spice_level": None,
    }


async def fetch_city_weather(city: str) -> dict[str, Any]:
    """Fetch real weather from Open-Meteo using coarse city coordinates only."""
    now_mono = time.monotonic()
    cached = _WEATHER_CACHE.get(city)
    if cached and cached[0] > now_mono:
        return {**cached[1], "cached": True}

    coords = SUPPORTED_CITY_CENTROIDS.get(city)
    if not coords:
        return {
            "available": False,
            "city": city,
            "provider": "open-meteo",
            "reason": "CITY_COORDINATES_UNAVAILABLE",
            "cached": False,
        }

    lat, lng = coords
    url = "https://api.open-meteo.com/v1/forecast"
    params = {
        "latitude": round(lat, 2),  # Coarse ~1 km rounding — minimal disclosure
        "longitude": round(lng, 2),
        "current": "temperature_2m,weather_code",
        "timezone": "auto",
    }
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.get(url, params=params)
        if resp.status_code != 200:
            return {
                "available": False,
                "city": city,
                "provider": "open-meteo",
                "reason": f"UPSTREAM_HTTP_{resp.status_code}",
                "cached": False,
            }
        data = resp.json()
        cur = data.get("current") or {}
        temp_c = cur.get("temperature_2m")
        code = cur.get("weather_code")
        observed_at = cur.get("time") or datetime.now(UTC).isoformat()
        cond_label, category = _WMO_LABELS.get(
            int(code) if code is not None else -1, ("Variable", "balanced")
        )
        mood = weather_recommendation_profile(
            float(temp_c) if temp_c is not None else None, category
        )
        payload: dict[str, Any] = {
            "available": True,
            "city": city,
            "provider": "open-meteo",
            "temperature_c": float(temp_c) if temp_c is not None else None,
            "weather_code": int(code) if code is not None else None,
            "condition": cond_label,
            "category": category,
            "observed_at": observed_at,
            "mood": mood["mood"],
            "recommendation_reason": mood["reason"],
            "min_spice_level": mood["min_spice_level"],
            "max_spice_level": mood["max_spice_level"],
            "note": "Contextual preference only — not medical advice.",
            "cached": False,
        }
        _WEATHER_CACHE[city] = (now_mono + _CACHE_TTL_SECONDS, payload)
        return payload
    except (httpx.TimeoutException, httpx.TransportError, ValueError, TypeError):
        return {
            "available": False,
            "city": city,
            "provider": "open-meteo",
            "reason": "WEATHER_PROVIDER_UNAVAILABLE",
            "cached": False,
        }


async def get_contextual_recommendations(
    db: AsyncSession,
    *,
    user_id: UUID,
    city: str,
    tz_name: str | None,
    settings: Settings,
    now_utc: datetime | None = None,
) -> dict[str, Any]:
    """Return live weather + local meal context + strictly policy-safe open catalog picks."""
    resolved_tz_name, tz_info = resolve_safe_timezone(tz_name)
    now_local = (now_utc or datetime.now(UTC)).astimezone(tz_info)
    meal_ctx = get_meal_context_for_time(now_local)
    weather = await fetch_city_weather(city)

    # Filter strictly through shared commerce search service (diet, allergens, budget, open_only!)
    search_params = SearchRestaurantsRequest(
        city=city,
        open_only=True,
        min_spice_level=weather.get("min_spice_level") if weather.get("available") else None,
        max_spice_level=weather.get("max_spice_level") if weather.get("available") else None,
        sort_by="rating",
        limit=6,
    )
    res = await catalog_service.search_restaurants(
        db, user_id=user_id, params=search_params, settings=settings
    )
    # Fallback cleanly to open_only without spice narrowing if contextual filter returned 0
    if res.total_matches == 0:
        res = await catalog_service.search_restaurants(
            db,
            user_id=user_id,
            params=SearchRestaurantsRequest(city=city, open_only=True, sort_by="rating", limit=6),
            settings=settings,
        )

    recommendations: list[dict[str, Any]] = []
    for r in res.restaurants:
        if (
            not is_within_open_hours(r.open_hours, now_local, explicit_is_open=r.is_open)
            and not r.is_open
        ):
            continue
        if not r.top_matching_dishes:
            continue
        top_d = r.top_matching_dishes[0]
        recommendations.append(
            {
                "restaurant_id": r.id,
                "restaurant_name": r.name,
                "cuisine": r.cuisine,
                "open_hours": r.open_hours,
                "is_open": r.is_open,
                "rating": r.rating,
                "eta_minutes": r.eta_min_minutes,
                "eta_min_minutes": r.eta_min_minutes,
                "eta_max_minutes": r.eta_max_minutes,
                "dish_id": top_d.id,
                "dish_name": top_d.name,
                "price_paise": top_d.price_paise,
                "spice_level": top_d.spice_level,
                "veg_type": top_d.veg_type.value,
                "jain_friendly": top_d.jain_friendly,
            }
        )
        if len(recommendations) >= 4:
            break

    return {
        "city": city,
        "timezone": resolved_tz_name,
        "local_time": now_local.isoformat(),
        "meal_context": meal_ctx,
        "weather": weather,
        "recommendations": recommendations,
    }
