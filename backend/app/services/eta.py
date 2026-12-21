"""Haversine distance and simulated delivery ETA engine (pure, deterministic)."""

import math
from dataclasses import dataclass

from app.core.errors import CommerceError, ErrorCode

EARTH_RADIUS_KM = 6371.0088

# Default documented simulation parameters (configurable via Settings)
DEFAULT_ROAD_FACTOR = 1.30
DEFAULT_TRAVEL_SPEED_KMH = 20.0
DEFAULT_MIN_TRAVEL_MINUTES = 5


@dataclass(frozen=True, slots=True)
class EtaEstimate:
    """Computed delivery time breakdown."""

    distance_km: float
    travel_minutes: int
    prep_minutes: int
    eta_minutes: int


def validate_coordinates(lat: float, lng: float) -> None:
    """Reject NaN, infinity, or out-of-range WGS84 coordinates."""
    if not (math.isfinite(lat) and math.isfinite(lng)):
        raise CommerceError(
            ErrorCode.INVALID_COORDINATES,
            "Coordinates must be finite numbers.",
            http_status=422,
        )
    if not (-90.0 <= lat <= 90.0 and -180.0 <= lng <= 180.0):
        raise CommerceError(
            ErrorCode.INVALID_COORDINATES,
            "Coordinates out of range (lat must be -90..90, lng must be -180..180).",
            http_status=422,
        )


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Return great-circle distance in kilometers between two WGS84 points."""
    validate_coordinates(lat1, lng1)
    validate_coordinates(lat2, lng2)

    if lat1 == lat2 and lng1 == lng2:
        return 0.0

    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lng2 - lng1)

    a = math.sin(dphi / 2.0) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2.0) ** 2
    # Guard against floating-point drift slightly above 1.0 on antipodal points
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))
    return EARTH_RADIUS_KM * c


def compute_travel_minutes(
    distance_km: float,
    *,
    road_factor: float = DEFAULT_ROAD_FACTOR,
    speed_kmh: float = DEFAULT_TRAVEL_SPEED_KMH,
    min_travel_minutes: int = DEFAULT_MIN_TRAVEL_MINUTES,
) -> int:
    """Compute simulated road travel time in integer minutes (ceiling rounded).

    Formula:
        road_km = distance_km * road_factor  (default 1.30x urban grid factor)
        raw_minutes = (road_km / speed_kmh) * 60  (default 20.0 km/h -> 3 min/km)
        travel_minutes = max(min_travel_minutes, ceil(raw_minutes))  (default 5 min buffer)
    """
    if distance_km < 0 or not math.isfinite(distance_km):
        raise CommerceError(
            ErrorCode.INVALID_COORDINATES,
            "Distance must be a non-negative finite number.",
            http_status=422,
        )
    road_km = distance_km * road_factor
    raw_minutes = (road_km / speed_kmh) * 60.0
    # Guard float rounding noise like 3.0000000000000004
    return max(min_travel_minutes, math.ceil(raw_minutes - 1e-9))


def aggregate_prep_minutes(prep_times: list[int]) -> int:
    """Aggregate kitchen prep time across multiple cart items.

    Rule: Parallel station preparation -> max(prep_minutes) across ordered dishes.
    """
    if not prep_times:
        return 0
    if any(p <= 0 for p in prep_times):
        raise CommerceError(
            ErrorCode.VALIDATION_ERROR,
            "Dish preparation times must be positive integers.",
            http_status=500,
        )
    return max(prep_times)


def estimate_eta(
    *,
    origin_lat: float,
    origin_lng: float,
    dest_lat: float,
    dest_lng: float,
    prep_times: list[int],
    road_factor: float = DEFAULT_ROAD_FACTOR,
    speed_kmh: float = DEFAULT_TRAVEL_SPEED_KMH,
    min_travel_minutes: int = DEFAULT_MIN_TRAVEL_MINUTES,
) -> EtaEstimate:
    """Compute deterministic ETA = aggregated prep_minutes + simulated travel_minutes."""
    dist = haversine_km(origin_lat, origin_lng, dest_lat, dest_lng)
    travel = compute_travel_minutes(
        dist,
        road_factor=road_factor,
        speed_kmh=speed_kmh,
        min_travel_minutes=min_travel_minutes,
    )
    prep = aggregate_prep_minutes(prep_times)
    return EtaEstimate(
        distance_km=round(dist, 2),
        travel_minutes=travel,
        prep_minutes=prep,
        eta_minutes=prep + travel,
    )
