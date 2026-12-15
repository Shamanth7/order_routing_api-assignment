"""Routing engine with haversine distance and all hard rules + scoring."""
import math
from dataclasses import dataclass
from typing import Optional

from app.models import Driver, Truck, Order, Depot, Location, RoutingRuleResult, Priority


# Constants
EARTH_RADIUS_KM = 6371.0
AVG_SPEED_KMH = 40.0
HANDLING_HOURS = 0.5
MAX_DRIVER_HOURS = 9.0
MAX_PICKUP_DISTANCE_KM = 100.0
HMV_GVW_THRESHOLD_KG = 7500

DEPOT_COORDS = {
    Depot.DEL: (28.6139, 77.2090),
    Depot.BOM: (19.0760, 72.8777),
    Depot.BLR: (12.9716, 77.5946),
    Depot.HYD: (17.3850, 78.4867),
}


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Calculate haversine distance between two points in km."""
    lat1, lon1, lat2, lon2 = map(math.radians, [lat1, lon1, lat2, lon2])
    dlat = lat2 - lat1
    dlon = lon2 - lon1
    a = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    c = 2 * math.asin(math.sqrt(a))
    return EARTH_RADIUS_KM * c


def estimate_trip_hours(depot: Depot, pickup: Location, drop: Location) -> tuple[float, float]:
    """Estimate trip hours and total distance.

    Returns:
        (estimated_hours, total_distance_km)
    """
    depot_lat, depot_lon = DEPOT_COORDS[depot]

    # Distance from depot to pickup
    depot_to_pickup = haversine_km(depot_lat, depot_lon, pickup.lat, pickup.lon)

    # Distance from pickup to drop
    pickup_to_drop = haversine_km(pickup.lat, pickup.lon, drop.lat, drop.lon)

    total_distance = depot_to_pickup + pickup_to_drop
    estimated_hours = total_distance / AVG_SPEED_KMH + HANDLING_HOURS

    return estimated_hours, total_distance


@dataclass
class ScoredPair:
    driver: Driver
    truck: Truck
    estimated_hours: float
    distance_km: float
    score: float
    reason: str


def check_rule_availability(driver: Driver, truck: Truck) -> RoutingRuleResult:
    """Rule 1: Truck available, driver on duty, neither assigned."""
    if truck.status.value != "available":
        return RoutingRuleResult(
            rule="availability",
            passed=False,
            reason=f"Truck {truck.truck_id} status is {truck.status.value}, not available"
        )
    if not driver.on_duty:
        return RoutingRuleResult(
            rule="availability",
            passed=False,
            reason=f"Driver {driver.driver_id} is not on duty"
        )
    if driver.status.value == "assigned":
        return RoutingRuleResult(
            rule="availability",
            passed=False,
            reason=f"Driver {driver.driver_id} is already assigned"
        )
    return RoutingRuleResult(rule="availability", passed=True)


def check_rule_capacity(truck: Truck, order: Order) -> RoutingRuleResult:
    """Rule 2: Truck capacity >= order weight and volume."""
    if truck.capacity_kg < order.weight_kg:
        return RoutingRuleResult(
            rule="capacity",
            passed=False,
            reason=f"Truck {truck.truck_id} capacity {truck.capacity_kg}kg < order weight {order.weight_kg}kg"
        )
    if truck.capacity_m3 < order.volume_m3:
        return RoutingRuleResult(
            rule="capacity",
            passed=False,
            reason=f"Truck {truck.truck_id} volume {truck.capacity_m3}m³ < order volume {order.volume_m3}m³"
        )
    return RoutingRuleResult(rule="capacity", passed=True)


def check_rule_temp_controlled(truck: Truck, order: Order) -> RoutingRuleResult:
    """Rule 3: If order temp_controlled, truck must be refrigerated."""
    if order.temp_controlled and not truck.refrigerated:
        return RoutingRuleResult(
            rule="temp_controlled",
            passed=False,
            reason=f"Order requires refrigeration but truck {truck.truck_id} is not refrigerated"
        )
    return RoutingRuleResult(rule="temp_controlled", passed=True)


def check_rule_hazmat(driver: Driver, truck: Truck, order: Order) -> RoutingRuleResult:
    """Rule 4: If order hazmat, truck must be hazmat_approved AND driver hazmat_certified."""
    if order.hazmat:
        if not truck.hazmat_approved:
            return RoutingRuleResult(
                rule="hazmat",
                passed=False,
                reason=f"Order is hazmat but truck {truck.truck_id} is not hazmat approved"
            )
        if not driver.hazmat_certified:
            return RoutingRuleResult(
                rule="hazmat",
                passed=False,
                reason=f"Order is hazmat but driver {driver.driver_id} is not hazmat certified"
            )
    return RoutingRuleResult(rule="hazmat", passed=True)


def check_rule_hmv_licence(driver: Driver, truck: Truck) -> RoutingRuleResult:
    """Rule 5: If truck GVW > 7500kg, driver must have HMV licence."""
    if truck.gvw_kg > HMV_GVW_THRESHOLD_KG and driver.licence_class.value != "HMV":
        return RoutingRuleResult(
            rule="hmv_licence",
            passed=False,
            reason=f"Truck {truck.truck_id} GVW {truck.gvw_kg}kg > 7500kg requires HMV licence, driver has {driver.licence_class.value}"
        )
    return RoutingRuleResult(rule="hmv_licence", passed=True)


def check_rule_same_depot(driver: Driver, truck: Truck) -> RoutingRuleResult:
    """Rule 6: Driver and truck must be at same depot."""
    if driver.depot != truck.depot:
        return RoutingRuleResult(
            rule="same_depot",
            passed=False,
            reason=f"Driver at {driver.depot.value}, truck at {truck.depot.value}"
        )
    return RoutingRuleResult(rule="same_depot", passed=True)


def check_rule_driver_hours(driver: Driver, estimated_hours: float) -> RoutingRuleResult:
    """Rule 7: Driver total hours (existing + trip) <= 9 hours."""
    total_hours = driver.hours_driven_today + estimated_hours
    if total_hours > MAX_DRIVER_HOURS:
        return RoutingRuleResult(
            rule="driver_hours",
            passed=False,
            reason=f"Driver {driver.driver_id} would exceed 9h limit: {driver.hours_driven_today}h + {estimated_hours:.2f}h = {total_hours:.2f}h"
        )
    return RoutingRuleResult(rule="driver_hours", passed=True)


def check_rule_pickup_distance(depot: Depot, pickup: Location) -> RoutingRuleResult:
    """Rule 8: Pickup must be within 100km of depot."""
    depot_lat, depot_lon = DEPOT_COORDS[depot]
    distance = haversine_km(depot_lat, depot_lon, pickup.lat, pickup.lon)
    if distance > MAX_PICKUP_DISTANCE_KM:
        return RoutingRuleResult(
            rule="pickup_distance",
            passed=False,
            reason=f"Pickup is {distance:.1f}km from depot {depot.value}, exceeds 100km limit"
        )
    return RoutingRuleResult(rule="pickup_distance", passed=True)


def validate_pair(driver: Driver, truck: Truck, order: Order) -> tuple[bool, list[RoutingRuleResult], Optional[float], Optional[float]]:
    """Validate a driver-truck pair against all hard rules.

    Returns:
        (is_valid, failed_rules, estimated_hours, distance_km)
    """
    failed_rules = []

    # Rule 1: Availability
    result = check_rule_availability(driver, truck)
    if not result.passed:
        failed_rules.append(result)

    # Rule 6: Same depot (check early to get depot for other rules)
    result = check_rule_same_depot(driver, truck)
    if not result.passed:
        failed_rules.append(result)

    # If not same depot, can't calculate trip properly
    if driver.depot != truck.depot:
        return False, failed_rules, None, None

    # Rule 8: Pickup distance (uses depot)
    result = check_rule_pickup_distance(driver.depot, order.pickup)
    if not result.passed:
        failed_rules.append(result)

    # Estimate trip for remaining rules
    estimated_hours, distance_km = estimate_trip_hours(driver.depot, order.pickup, order.drop)

    # Rule 2: Capacity
    result = check_rule_capacity(truck, order)
    if not result.passed:
        failed_rules.append(result)

    # Rule 3: Temp controlled
    result = check_rule_temp_controlled(truck, order)
    if not result.passed:
        failed_rules.append(result)

    # Rule 4: Hazmat
    result = check_rule_hazmat(driver, truck, order)
    if not result.passed:
        failed_rules.append(result)

    # Rule 5: HMV licence
    result = check_rule_hmv_licence(driver, truck)
    if not result.passed:
        failed_rules.append(result)

    # Rule 7: Driver hours
    result = check_rule_driver_hours(driver, estimated_hours)
    if not result.passed:
        failed_rules.append(result)

    is_valid = len(failed_rules) == 0
    return is_valid, failed_rules, estimated_hours, distance_km


def score_pair(driver: Driver, truck: Truck, order: Order, estimated_hours: float, distance_km: float) -> tuple[float, str]:
    """Score a valid driver-truck pair. Higher score = better.

    Scoring criteria (in order of importance):
    1. Right-size truck: prefer smallest sufficient truck (minimize wasted capacity)
    2. Right-type truck: avoid using reefer/hazmat trucks when not needed
    3. Express priority: give express orders the best (highest rated) drivers
    4. Driver rating: prefer higher rated drivers
    5. Driver hours: prefer drivers with fewer hours already driven (balance workload)
    6. Distance: prefer shorter trips (efficiency)

    Returns:
        (score, reason_string)
    """
    score = 0.0
    reasons = []

    # 1. Right-size truck: penalize excess capacity (weight and volume)
    # Normalize by truck capacity to get utilization ratio
    weight_utilization = order.weight_kg / truck.capacity_kg
    volume_utilization = order.volume_m3 / truck.capacity_m3
    avg_utilization = (weight_utilization + volume_utilization) / 2

    # Higher utilization = better (less waste). Max score 100 for perfect fit.
    # Penalize very low utilization (using huge truck for small order)
    size_score = min(avg_utilization * 100, 100)  # Cap at 100
    score += size_score * 2.0  # Weight: 2x
    reasons.append(f"size_utilization={avg_utilization:.1%}")

    # 2. Right-type truck: bonus for not using special capabilities unnecessarily
    type_bonus = 0
    if not order.temp_controlled and truck.refrigerated:
        type_bonus -= 35  # Penalty for using reefer when not needed (stronger than size advantage)
        reasons.append("unnecessary_reefer")
    if not order.hazmat and truck.hazmat_approved:
        type_bonus -= 10  # Smaller penalty for hazmat approval when not needed
        reasons.append("unnecessary_hazmat_approval")
    if order.temp_controlled and truck.refrigerated:
        type_bonus += 10  # Bonus for correct reefer use
        reasons.append("correct_reefer")
    if order.hazmat and truck.hazmat_approved:
        type_bonus += 10  # Bonus for correct hazmat use
        reasons.append("correct_hazmat")
    score += type_bonus

    # 3. Express priority: higher rated drivers for express orders
    if order.priority == Priority.EXPRESS:
        # Rating 1-5, scale to 0-50
        express_score = driver.rating * 10
        score += express_score
        reasons.append(f"express_driver_rating={driver.rating}")
    else:
        # For standard, still consider rating but less weight
        standard_score = driver.rating * 5
        score += standard_score
        reasons.append(f"standard_driver_rating={driver.rating}")

    # 4. Workload balancing: prefer drivers with fewer hours driven
    # Max 9 hours, so fewer hours = more available = better
    hours_remaining = MAX_DRIVER_HOURS - driver.hours_driven_today
    workload_score = (hours_remaining / MAX_DRIVER_HOURS) * 30  # Max 30 points
    score += workload_score
    reasons.append(f"hours_remaining={hours_remaining:.1f}h")

    # 5. Distance efficiency: shorter trips are better
    # Max reasonable distance ~500km, scale inversely
    distance_score = max(0, 50 - distance_km / 10)  # 50 points at 0km, 0 at 500km
    score += distance_score
    reasons.append(f"distance={distance_km:.1f}km")

    reason_str = f"score={score:.1f} (" + ", ".join(reasons) + ")"
    return score, reason_str


def find_best_pair(
    drivers: list[Driver],
    trucks: list[Truck],
    order: Order,
    assigned_driver_ids: set[str],
    assigned_truck_ids: set[str]
) -> Optional[ScoredPair]:
    """Find the best valid driver-truck pair for an order."""
    best_pair = None

    for driver in drivers:
        if driver.driver_id in assigned_driver_ids:
            continue
        if not driver.on_duty:
            continue
        if driver.status.value == "assigned":
            continue

        for truck in trucks:
            if truck.truck_id in assigned_truck_ids:
                continue
            if truck.status.value != "available":
                continue
            if truck.depot != driver.depot:
                continue

            is_valid, failed_rules, estimated_hours, distance_km = validate_pair(driver, truck, order)

            if is_valid:
                score, reason = score_pair(driver, truck, order, estimated_hours, distance_km)
                pair = ScoredPair(
                    driver=driver,
                    truck=truck,
                    estimated_hours=estimated_hours,
                    distance_km=distance_km,
                    score=score,
                    reason=reason
                )
                if best_pair is None or pair.score > best_pair.score:
                    best_pair = pair

    return best_pair


def get_failure_reasons(
    drivers: list[Driver],
    trucks: list[Truck],
    order: Order,
    assigned_driver_ids: set[str],
    assigned_truck_ids: set[str]
) -> list[RoutingRuleResult]:
    """Get all failure reasons for why no valid pair exists."""
    all_failures = []

    for driver in drivers:
        if driver.driver_id in assigned_driver_ids:
            continue
        if not driver.on_duty:
            all_failures.append(RoutingRuleResult(
                rule="availability", passed=False,
                reason=f"Driver {driver.driver_id} not on duty"
            ))
            continue
        if driver.status.value == "assigned":
            all_failures.append(RoutingRuleResult(
                rule="availability", passed=False,
                reason=f"Driver {driver.driver_id} already assigned"
            ))
            continue

        for truck in trucks:
            if truck.truck_id in assigned_truck_ids:
                continue
            if truck.status.value != "available":
                all_failures.append(RoutingRuleResult(
                    rule="availability", passed=False,
                    reason=f"Truck {truck.truck_id} not available"
                ))
                continue
            if truck.depot != driver.depot:
                continue

            _, failed_rules, _, _ = validate_pair(driver, truck, order)
            all_failures.extend(failed_rules)

    # Deduplicate by rule+reason
    seen = set()
    unique_failures = []
    for f in all_failures:
        key = (f.rule, f.reason)
        if key not in seen:
            seen.add(key)
            unique_failures.append(f)

    return unique_failures