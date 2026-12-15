"""Tests for routing rules and scoring."""
import pytest
from app.models import (
    Driver, Truck, Order, Location, Depot, LicenceClass,
    TruckType, Priority, DriverStatus, TruckStatus
)
from app.routing import (
    haversine_km, estimate_trip_hours, validate_pair,
    check_rule_availability, check_rule_capacity, check_rule_temp_controlled,
    check_rule_hazmat, check_rule_hmv_licence, check_rule_same_depot,
    check_rule_driver_hours, check_rule_pickup_distance, score_pair, find_best_pair
)


# Test fixtures
@pytest.fixture
def sample_driver():
    return Driver(
        driver_id="D001",
        name="Test Driver",
        licence_class=LicenceClass.HMV,
        hazmat_certified=True,
        depot=Depot.DEL,
        hours_driven_today=0.0,
        on_duty=True,
        rating=4.5,
        status=DriverStatus.ON_DUTY
    )


@pytest.fixture
def sample_driver_lmv():
    return Driver(
        driver_id="D002",
        name="Test Driver LMV",
        licence_class=LicenceClass.LMV,
        hazmat_certified=False,
        depot=Depot.DEL,
        hours_driven_today=0.0,
        on_duty=True,
        rating=4.0,
        status=DriverStatus.ON_DUTY
    )


@pytest.fixture
def sample_truck():
    return Truck(
        truck_id="T001",
        type=TruckType.FT14,
        capacity_kg=4000,
        capacity_m3=22.0,
        gvw_kg=7000,
        refrigerated=False,
        hazmat_approved=True,
        depot=Depot.DEL,
        status=TruckStatus.AVAILABLE
    )


@pytest.fixture
def sample_truck_heavy():
    return Truck(
        truck_id="T002",
        type=TruckType.FT20,
        capacity_kg=7000,
        capacity_m3=38.0,
        gvw_kg=12000,
        refrigerated=False,
        hazmat_approved=True,
        depot=Depot.DEL,
        status=TruckStatus.AVAILABLE
    )


@pytest.fixture
def sample_truck_reefer():
    return Truck(
        truck_id="T003",
        type=TruckType.REEFER,
        capacity_kg=3000,
        capacity_m3=18.0,
        gvw_kg=7400,
        refrigerated=True,
        hazmat_approved=False,
        depot=Depot.DEL,
        status=TruckStatus.AVAILABLE
    )


@pytest.fixture
def sample_order():
    return Order(
        order_id="O001",
        customer="Test Customer",
        pickup=Location(lat=28.6139, lon=77.2090),  # DEL depot
        drop=Location(lat=28.7041, lon=77.1025),
        weight_kg=1000,
        volume_m3=5.0,
        temp_controlled=False,
        hazmat=False,
        priority=Priority.STANDARD
    )


@pytest.fixture
def sample_order_temp():
    return Order(
        order_id="O002",
        customer="Test Customer",
        pickup=Location(lat=28.6139, lon=77.2090),
        drop=Location(lat=28.7041, lon=77.1025),
        weight_kg=1000,
        volume_m3=5.0,
        temp_controlled=True,
        hazmat=False,
        priority=Priority.STANDARD
    )


@pytest.fixture
def sample_order_hazmat():
    return Order(
        order_id="O003",
        customer="Test Customer",
        pickup=Location(lat=28.6139, lon=77.2090),
        drop=Location(lat=28.7041, lon=77.1025),
        weight_kg=1000,
        volume_m3=5.0,
        temp_controlled=False,
        hazmat=True,
        priority=Priority.STANDARD
    )


@pytest.fixture
def sample_order_express():
    return Order(
        order_id="O004",
        customer="Test Customer",
        pickup=Location(lat=28.6139, lon=77.2090),
        drop=Location(lat=28.7041, lon=77.1025),
        weight_kg=1000,
        volume_m3=5.0,
        temp_controlled=False,
        hazmat=False,
        priority=Priority.EXPRESS
    )


# Haversine tests
def test_haversine_km():
    # DEL to BOM approximate distance
    dist = haversine_km(28.6139, 77.2090, 19.0760, 72.8777)
    assert 1100 < dist < 1200  # ~1150 km

    # Same point
    dist = haversine_km(28.6139, 77.2090, 28.6139, 77.2090)
    assert dist == 0.0


def test_estimate_trip_hours(sample_driver, sample_order):
    hours, distance = estimate_trip_hours(Depot.DEL, sample_order.pickup, sample_order.drop)
    assert hours > 0
    assert distance > 0
    # Short trip ~10km / 40kmh + 0.5h = ~0.75h
    assert 0.5 < hours < 2.0


# Rule tests
def test_rule_availability_pass(sample_driver, sample_truck):
    result = check_rule_availability(sample_driver, sample_truck)
    assert result.passed is True


def test_rule_availability_fail_truck_maintenance(sample_driver):
    truck = Truck(
        truck_id="T001", type=TruckType.FT14, capacity_kg=4000, capacity_m3=22.0,
        gvw_kg=7000, refrigerated=False, hazmat_approved=True, depot=Depot.DEL,
        status=TruckStatus.MAINTENANCE
    )
    result = check_rule_availability(sample_driver, truck)
    assert result.passed is False
    assert "maintenance" in result.reason.lower()


def test_rule_availability_fail_driver_off_duty(sample_truck):
    driver = Driver(
        driver_id="D001", name="Test", licence_class=LicenceClass.HMV,
        hazmat_certified=True, depot=Depot.DEL, hours_driven_today=0,
        on_duty=False, rating=4.5, status=DriverStatus.OFF_DUTY
    )
    result = check_rule_availability(driver, sample_truck)
    assert result.passed is False
    assert "not on duty" in result.reason.lower()


def test_rule_capacity_pass(sample_driver, sample_truck, sample_order):
    result = check_rule_capacity(sample_truck, sample_order)
    assert result.passed is True


def test_rule_capacity_fail_weight(sample_driver, sample_truck):
    order = Order(
        order_id="O001", customer="Test", pickup=Location(lat=28.6139, lon=77.2090),
        drop=Location(lat=28.7041, lon=77.1025), weight_kg=5000, volume_m3=5.0,
        temp_controlled=False, hazmat=False, priority=Priority.STANDARD
    )
    result = check_rule_capacity(sample_truck, order)
    assert result.passed is False
    assert "5000" in result.reason


def test_rule_capacity_fail_volume(sample_driver, sample_truck):
    order = Order(
        order_id="O001", customer="Test", pickup=Location(lat=28.6139, lon=77.2090),
        drop=Location(lat=28.7041, lon=77.1025), weight_kg=1000, volume_m3=50.0,
        temp_controlled=False, hazmat=False, priority=Priority.STANDARD
    )
    result = check_rule_capacity(sample_truck, order)
    assert result.passed is False
    assert "50.0" in result.reason


def test_rule_temp_controlled_pass(sample_driver, sample_truck_reefer, sample_order_temp):
    result = check_rule_temp_controlled(sample_truck_reefer, sample_order_temp)
    assert result.passed is True


def test_rule_temp_controlled_fail(sample_driver, sample_truck, sample_order_temp):
    result = check_rule_temp_controlled(sample_truck, sample_order_temp)
    assert result.passed is False
    assert "refrigeration" in result.reason.lower() or "refrigerated" in result.reason.lower()


def test_rule_hazmat_pass(sample_driver, sample_truck, sample_order_hazmat):
    result = check_rule_hazmat(sample_driver, sample_truck, sample_order_hazmat)
    assert result.passed is True


def test_rule_hazmat_fail_truck(sample_driver, sample_truck, sample_order_hazmat):
    # Use hazmat-certified driver but non-hazmat-approved truck
    truck_no_hazmat = Truck(
        truck_id="T001", type=TruckType.FT14, capacity_kg=4000, capacity_m3=22.0,
        gvw_kg=7000, refrigerated=False, hazmat_approved=False, depot=Depot.DEL,
        status=TruckStatus.AVAILABLE
    )
    result = check_rule_hazmat(sample_driver, truck_no_hazmat, sample_order_hazmat)
    assert result.passed is False
    assert "hazmat approved" in result.reason.lower()


def test_rule_hazmat_fail_driver(sample_driver_lmv, sample_truck, sample_order_hazmat):
    # Driver not hazmat certified
    result = check_rule_hazmat(sample_driver_lmv, sample_truck, sample_order_hazmat)
    assert result.passed is False
    assert "hazmat certified" in result.reason.lower()


def test_rule_hmv_licence_pass_hmv_driver(sample_driver, sample_truck_heavy):
    result = check_rule_hmv_licence(sample_driver, sample_truck_heavy)
    assert result.passed is True


def test_rule_hmv_licence_fail_lmv_driver(sample_driver_lmv, sample_truck_heavy):
    result = check_rule_hmv_licence(sample_driver_lmv, sample_truck_heavy)
    assert result.passed is False
    assert "hmv" in result.reason.lower()


def test_rule_hmv_licence_pass_light_truck(sample_driver_lmv, sample_truck):
    # GVW 7000 <= 7500, LMV OK
    result = check_rule_hmv_licence(sample_driver_lmv, sample_truck)
    assert result.passed is True


def test_rule_same_depot_pass(sample_driver, sample_truck):
    result = check_rule_same_depot(sample_driver, sample_truck)
    assert result.passed is True


def test_rule_same_depot_fail(sample_driver):
    truck = Truck(
        truck_id="T001", type=TruckType.FT14, capacity_kg=4000, capacity_m3=22.0,
        gvw_kg=7000, refrigerated=False, hazmat_approved=True, depot=Depot.BOM,
        status=TruckStatus.AVAILABLE
    )
    result = check_rule_same_depot(sample_driver, truck)
    assert result.passed is False
    assert "DEL" in result.reason and "BOM" in result.reason


def test_rule_driver_hours_pass(sample_driver, sample_truck, sample_order):
    hours, _ = estimate_trip_hours(Depot.DEL, sample_order.pickup, sample_order.drop)
    result = check_rule_driver_hours(sample_driver, hours)
    assert result.passed is True


def test_rule_driver_hours_fail(sample_driver, sample_truck, sample_order):
    # Driver already at 8.5 hours, trip ~1 hour would exceed 9
    driver = Driver(
        driver_id="D001", name="Test", licence_class=LicenceClass.HMV,
        hazmat_certified=True, depot=Depot.DEL, hours_driven_today=8.5,
        on_duty=True, rating=4.5, status=DriverStatus.ON_DUTY
    )
    hours, _ = estimate_trip_hours(Depot.DEL, sample_order.pickup, sample_order.drop)
    result = check_rule_driver_hours(driver, hours)
    assert result.passed is False
    assert "9h" in result.reason or "9 hours" in result.reason


def test_rule_pickup_distance_pass(sample_driver, sample_truck, sample_order):
    result = check_rule_pickup_distance(Depot.DEL, sample_order.pickup)
    assert result.passed is True


def test_rule_pickup_distance_fail():
    # Pickup far from depot
    pickup = Location(lat=19.0760, lon=72.8777)  # BOM coordinates
    result = check_rule_pickup_distance(Depot.DEL, pickup)
    assert result.passed is False
    assert "100km" in result.reason or "100 km" in result.reason


# Full validation tests
def test_validate_pair_all_pass(sample_driver, sample_truck, sample_order):
    is_valid, failed, hours, dist = validate_pair(sample_driver, sample_truck, sample_order)
    assert is_valid is True
    assert len(failed) == 0
    assert hours is not None
    assert dist is not None


def test_validate_pair_multiple_failures(sample_driver_lmv, sample_truck_heavy, sample_order_hazmat):
    # LMV driver + heavy truck (GVW > 7500) + hazmat order = HMV licence fail + hazmat driver fail
    is_valid, failed, _, _ = validate_pair(sample_driver_lmv, sample_truck_heavy, sample_order_hazmat)
    assert is_valid is False
    assert len(failed) >= 2  # HMV licence + hazmat driver
    rule_names = {f.rule for f in failed}
    assert "hmv_licence" in rule_names
    assert "hazmat" in rule_names


# Scoring tests
def test_score_pair_basic(sample_driver, sample_truck, sample_order):
    hours, dist = estimate_trip_hours(Depot.DEL, sample_order.pickup, sample_order.drop)
    score, reason = score_pair(sample_driver, sample_truck, sample_order, hours, dist)
    assert score > 0
    assert "size_utilization" in reason
    assert "driver_rating" in reason


def test_score_express_prefers_higher_rated():
    driver_high = Driver(
        driver_id="D1", name="High", licence_class=LicenceClass.HMV, hazmat_certified=True,
        depot=Depot.DEL, hours_driven_today=0, on_duty=True, rating=4.9,
        status=DriverStatus.ON_DUTY
    )
    driver_low = Driver(
        driver_id="D2", name="Low", licence_class=LicenceClass.HMV, hazmat_certified=True,
        depot=Depot.DEL, hours_driven_today=0, on_duty=True, rating=3.5,
        status=DriverStatus.ON_DUTY
    )
    truck = Truck(
        truck_id="T1", type=TruckType.FT14, capacity_kg=4000, capacity_m3=22.0,
        gvw_kg=7000, refrigerated=False, hazmat_approved=True, depot=Depot.DEL,
        status=TruckStatus.AVAILABLE
    )
    order = Order(
        order_id="O1", customer="Test", pickup=Location(lat=28.6139, lon=77.2090),
        drop=Location(lat=28.7041, lon=77.1025), weight_kg=1000, volume_m3=5.0,
        temp_controlled=False, hazmat=False, priority=Priority.EXPRESS
    )
    hours, dist = estimate_trip_hours(Depot.DEL, order.pickup, order.drop)

    score_high, _ = score_pair(driver_high, truck, order, hours, dist)
    score_low, _ = score_pair(driver_low, truck, order, hours, dist)

    assert score_high > score_low


def test_score_prefers_right_size_truck():
    driver = Driver(
        driver_id="D1", name="Test", licence_class=LicenceClass.HMV, hazmat_certified=True,
        depot=Depot.DEL, hours_driven_today=0, on_duty=True, rating=4.5,
        status=DriverStatus.ON_DUTY
    )
    # Small truck - good fit
    truck_small = Truck(
        truck_id="T1", type=TruckType.FT14, capacity_kg=4000, capacity_m3=22.0,
        gvw_kg=7000, refrigerated=False, hazmat_approved=True, depot=Depot.DEL,
        status=TruckStatus.AVAILABLE
    )
    # Large truck - wasteful
    truck_large = Truck(
        truck_id="T2", type=TruckType.FT20, capacity_kg=7000, capacity_m3=38.0,
        gvw_kg=12000, refrigerated=False, hazmat_approved=True, depot=Depot.DEL,
        status=TruckStatus.AVAILABLE
    )
    order = Order(
        order_id="O1", customer="Test", pickup=Location(lat=28.6139, lon=77.2090),
        drop=Location(lat=28.7041, lon=77.1025), weight_kg=1000, volume_m3=5.0,
        temp_controlled=False, hazmat=False, priority=Priority.STANDARD
    )
    hours, dist = estimate_trip_hours(Depot.DEL, order.pickup, order.drop)

    score_small, _ = score_pair(driver, truck_small, order, hours, dist)
    score_large, _ = score_pair(driver, truck_large, order, hours, dist)

    assert score_small > score_large


def test_score_penalizes_unnecessary_reefer():
    driver = Driver(
        driver_id="D1", name="Test", licence_class=LicenceClass.HMV, hazmat_certified=True,
        depot=Depot.DEL, hours_driven_today=0, on_duty=True, rating=4.5,
        status=DriverStatus.ON_DUTY
    )
    truck_reefer = Truck(
        truck_id="T1", type=TruckType.REEFER, capacity_kg=3000, capacity_m3=18.0,
        gvw_kg=7400, refrigerated=True, hazmat_approved=False, depot=Depot.DEL,
        status=TruckStatus.AVAILABLE
    )
    truck_normal = Truck(
        truck_id="T2", type=TruckType.FT14, capacity_kg=4000, capacity_m3=22.0,
        gvw_kg=7000, refrigerated=False, hazmat_approved=True, depot=Depot.DEL,
        status=TruckStatus.AVAILABLE
    )
    order = Order(
        order_id="O1", customer="Test", pickup=Location(lat=28.6139, lon=77.2090),
        drop=Location(lat=28.7041, lon=77.1025), weight_kg=1000, volume_m3=5.0,
        temp_controlled=False, hazmat=False, priority=Priority.STANDARD
    )
    hours, dist = estimate_trip_hours(Depot.DEL, order.pickup, order.drop)

    score_reefer, reason_reefer = score_pair(driver, truck_reefer, order, hours, dist)
    score_normal, reason_normal = score_pair(driver, truck_normal, order, hours, dist)

    assert score_normal > score_reefer
    assert "unnecessary_reefer" in reason_reefer


# Find best pair tests
def test_find_best_pair_returns_best(sample_driver, sample_truck, sample_order):
    drivers = [sample_driver]
    trucks = [sample_truck]

    best = find_best_pair(drivers, trucks, sample_order, set(), set())
    assert best is not None
    assert best.driver.driver_id == "D001"
    assert best.truck.truck_id == "T001"


def test_find_best_pair_excludes_assigned(sample_driver, sample_truck, sample_order):
    drivers = [sample_driver]
    trucks = [sample_truck]

    # Mark as assigned
    best = find_best_pair(drivers, trucks, sample_order, {"D001"}, set())
    assert best is None

    best = find_best_pair(drivers, trucks, sample_order, set(), {"T001"})
    assert best is None


def test_find_best_pair_none_valid():
    # Driver not on duty
    driver = Driver(
        driver_id="D1", name="Test", licence_class=LicenceClass.HMV, hazmat_certified=True,
        depot=Depot.DEL, hours_driven_today=0, on_duty=False, rating=4.5,
        status=DriverStatus.OFF_DUTY
    )
    truck = Truck(
        truck_id="T1", type=TruckType.FT14, capacity_kg=4000, capacity_m3=22.0,
        gvw_kg=7000, refrigerated=False, hazmat_approved=True, depot=Depot.DEL,
        status=TruckStatus.AVAILABLE
    )
    order = Order(
        order_id="O1", customer="Test", pickup=Location(lat=28.6139, lon=77.2090),
        drop=Location(lat=28.7041, lon=77.1025), weight_kg=1000, volume_m3=5.0,
        temp_controlled=False, hazmat=False, priority=Priority.STANDARD
    )

    best = find_best_pair([driver], [truck], order, set(), set())
    assert best is None