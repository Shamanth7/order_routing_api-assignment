"""Integration tests for the FastAPI endpoints."""
import pytest
from httpx import AsyncClient, ASGITransport
from app.main import app
from app.state import fleet_state
from app.data_loader import load_all_data
from pathlib import Path


@pytest.fixture(scope="session")
def initial_data():
    """Load initial data once per session."""
    return load_all_data(Path("data"))


@pytest.fixture(autouse=True)
async def reset_state(initial_data):
    """Reset fleet state before each test."""
    drivers, trucks, _ = initial_data
    await fleet_state.initialize(drivers, trucks)
    yield
    # Cleanup after test if needed


@pytest.fixture
async def client():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac


@pytest.mark.asyncio
async def test_health(client):
    response = await client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert "version" in data


@pytest.mark.asyncio
async def test_list_drivers(client):
    response = await client.get("/drivers")
    assert response.status_code == 200
    data = response.json()
    assert "drivers" in data
    assert "count" in data
    assert data["count"] > 0
    assert len(data["drivers"]) == data["count"]


@pytest.mark.asyncio
async def test_list_drivers_available_only(client):
    response = await client.get("/drivers?available_only=true")
    assert response.status_code == 200
    data = response.json()
    for driver in data["drivers"]:
        assert driver["on_duty"] is True
        assert driver["status"] != "assigned"


@pytest.mark.asyncio
async def test_list_trucks(client):
    response = await client.get("/trucks")
    assert response.status_code == 200
    data = response.json()
    assert "trucks" in data
    assert "count" in data
    assert data["count"] > 0


@pytest.mark.asyncio
async def test_list_trucks_available_only(client):
    response = await client.get("/trucks?available_only=true")
    assert response.status_code == 200
    data = response.json()
    for truck in data["trucks"]:
        assert truck["status"] == "available"


@pytest.mark.asyncio
async def test_route_order_success(client):
    """Test routing a valid order."""
    order = {
        "order_id": "TEST001",
        "customer": "Test Customer",
        "pickup_lat": 28.6139,
        "pickup_lon": 77.2090,
        "drop_lat": 28.7041,
        "drop_lon": 77.1025,
        "weight_kg": 1000,
        "volume_m3": 5.0,
        "temp_controlled": False,
        "hazmat": False,
        "priority": "standard"
    }
    response = await client.post("/orders/route", json=order)
    assert response.status_code == 200
    data = response.json()
    assert data["success"] is True
    assert data["order_id"] == "TEST001"
    assert data["driver"] is not None
    assert data["truck"] is not None
    assert data["estimated_hours"] is not None
    assert data["distance_km"] is not None
    assert data["reason"] is not None


@pytest.mark.asyncio
async def test_route_order_idempotent(client):
    """Test that routing the same order_id twice returns the same assignment."""
    order = {
        "order_id": "TEST002",
        "customer": "Test Customer",
        "pickup_lat": 28.6139,
        "pickup_lon": 77.2090,
        "drop_lat": 28.7041,
        "drop_lon": 77.1025,
        "weight_kg": 1000,
        "volume_m3": 5.0,
        "temp_controlled": False,
        "hazmat": False,
        "priority": "standard"
    }
    # First request
    response1 = await client.post("/orders/route", json=order)
    assert response1.status_code == 200
    data1 = response1.json()
    assert data1["success"] is True

    # Second request (retry)
    response2 = await client.post("/orders/route", json=order)
    assert response2.status_code == 200
    data2 = response2.json()
    assert data2["success"] is True

    # Should return same assignment
    assert data1["driver"]["driver_id"] == data2["driver"]["driver_id"]
    assert data1["truck"]["truck_id"] == data2["truck"]["truck_id"]


@pytest.mark.asyncio
async def test_route_order_invalid_weight(client):
    """Test routing with zero weight returns validation error."""
    order = {
        "order_id": "TEST003",
        "customer": "Test Customer",
        "pickup_lat": 28.6139,
        "pickup_lon": 77.2090,
        "drop_lat": 28.7041,
        "drop_lon": 77.1025,
        "weight_kg": 0,
        "volume_m3": 5.0,
        "temp_controlled": False,
        "hazmat": False,
        "priority": "standard"
    }
    response = await client.post("/orders/route", json=order)
    # Pydantic validation returns 422 for validation errors
    assert response.status_code in (400, 422)


@pytest.mark.asyncio
async def test_route_order_missing_field(client):
    """Test routing with missing required field."""
    order = {
        "order_id": "TEST004",
        "customer": "Test Customer",
        "pickup_lat": 28.6139,
        "pickup_lon": 77.2090,
        "drop_lat": 28.7041,
        "drop_lon": 77.1025,
        "weight_kg": 1000,
        # missing volume_m3
        "temp_controlled": False,
        "hazmat": False,
        "priority": "standard"
    }
    response = await client.post("/orders/route", json=order)
    assert response.status_code in (400, 422)


@pytest.mark.asyncio
async def test_route_order_invalid_priority(client):
    """Test routing with invalid priority."""
    order = {
        "order_id": "TEST005",
        "customer": "Test Customer",
        "pickup_lat": 28.6139,
        "pickup_lon": 77.2090,
        "drop_lat": 28.7041,
        "drop_lon": 77.1025,
        "weight_kg": 1000,
        "volume_m3": 5.0,
        "temp_controlled": False,
        "hazmat": False,
        "priority": "urgent"  # invalid
    }
    response = await client.post("/orders/route", json=order)
    assert response.status_code in (400, 422)


@pytest.mark.asyncio
async def test_route_order_unroutable(client):
    """Test routing an order that cannot be routed (too heavy)."""
    order = {
        "order_id": "TEST006",
        "customer": "Test Customer",
        "pickup_lat": 28.6139,
        "pickup_lon": 77.2090,
        "drop_lat": 28.7041,
        "drop_lon": 77.1025,
        "weight_kg": 9000,  # Too heavy for any truck
        "volume_m3": 30.0,
        "temp_controlled": False,
        "hazmat": False,
        "priority": "standard"
    }
    response = await client.post("/orders/route", json=order)
    assert response.status_code == 200
    data = response.json()
    assert data["success"] is False
    assert data["driver"] is None
    assert data["truck"] is None
    assert len(data["failed_rules"]) > 0
    # Should have capacity failure
    capacity_fails = [r for r in data["failed_rules"] if r["rule"] == "capacity"]
    assert len(capacity_fails) > 0


@pytest.mark.asyncio
async def test_route_batch(client):
    """Test batch routing."""
    orders = [
        {
            "order_id": "BATCH001",
            "customer": "Test Customer",
            "pickup_lat": 28.6139,
            "pickup_lon": 77.2090,
            "drop_lat": 28.7041,
            "drop_lon": 77.1025,
            "weight_kg": 1000,
            "volume_m3": 5.0,
            "temp_controlled": False,
            "hazmat": False,
            "priority": "express"
        },
        {
            "order_id": "BATCH002",
            "customer": "Test Customer",
            "pickup_lat": 28.6139,
            "pickup_lon": 77.2090,
            "drop_lat": 28.7041,
            "drop_lon": 77.1025,
            "weight_kg": 500,
            "volume_m3": 2.0,
            "temp_controlled": False,
            "hazmat": False,
            "priority": "standard"
        }
    ]
    response = await client.post("/orders/route-batch", json={"orders": orders})
    assert response.status_code == 200
    data = response.json()
    assert "results" in data
    assert "successful" in data
    assert "failed" in data
    assert data["successful"] + data["failed"] == 2
    assert len(data["results"]) == 2


@pytest.mark.asyncio
async def test_list_assignments(client):
    response = await client.get("/assignments")
    assert response.status_code == 200
    data = response.json()
    assert "assignments" in data
    assert "count" in data


@pytest.mark.asyncio
async def test_get_assignment(client):
    # First create an assignment
    order = {
        "order_id": "TEST007",
        "customer": "Test Customer",
        "pickup_lat": 28.6139,
        "pickup_lon": 77.2090,
        "drop_lat": 28.7041,
        "drop_lon": 77.1025,
        "weight_kg": 1000,
        "volume_m3": 5.0,
        "temp_controlled": False,
        "hazmat": False,
        "priority": "standard"
    }
    await client.post("/orders/route", json=order)

    # Now get it
    response = await client.get("/assignments/TEST007")
    assert response.status_code == 200
    data = response.json()
    assert data["order_id"] == "TEST007"
    assert data["status"] == "assigned"


@pytest.mark.asyncio
async def test_get_assignment_not_found(client):
    response = await client.get("/assignments/NONEXISTENT")
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_cancel_assignment(client):
    # Create assignment
    order = {
        "order_id": "TEST008",
        "customer": "Test Customer",
        "pickup_lat": 28.6139,
        "pickup_lon": 77.2090,
        "drop_lat": 28.7041,
        "drop_lon": 77.1025,
        "weight_kg": 1000,
        "volume_m3": 5.0,
        "temp_controlled": False,
        "hazmat": False,
        "priority": "standard"
    }
    await client.post("/orders/route", json=order)

    # Cancel it
    response = await client.delete("/assignments/TEST008")
    assert response.status_code == 200
    data = response.json()
    assert data["order_id"] == "TEST008"

    # Verify it's cancelled
    response = await client.get("/assignments/TEST008")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "cancelled"


@pytest.mark.asyncio
async def test_cancel_completed_assignment_fails(client):
    # Create and complete assignment
    order = {
        "order_id": "TEST009",
        "customer": "Test Customer",
        "pickup_lat": 28.6139,
        "pickup_lon": 77.2090,
        "drop_lat": 28.7041,
        "drop_lon": 77.1025,
        "weight_kg": 1000,
        "volume_m3": 5.0,
        "temp_controlled": False,
        "hazmat": False,
        "priority": "standard"
    }
    await client.post("/orders/route", json=order)
    await client.post("/assignments/TEST009/complete")

    # Try to cancel - should fail
    response = await client.delete("/assignments/TEST009")
    assert response.status_code == 400


@pytest.mark.asyncio
async def test_complete_assignment(client):
    # Create assignment
    order = {
        "order_id": "TEST010",
        "customer": "Test Customer",
        "pickup_lat": 28.6139,
        "pickup_lon": 77.2090,
        "drop_lat": 28.7041,
        "drop_lon": 77.1025,
        "weight_kg": 1000,
        "volume_m3": 5.0,
        "temp_controlled": False,
        "hazmat": False,
        "priority": "standard"
    }
    await client.post("/orders/route", json=order)

    # Complete it
    response = await client.post("/assignments/TEST010/complete")
    assert response.status_code == 200
    data = response.json()
    assert data["order_id"] == "TEST010"
    assert data["status"] == "completed"

    # Verify driver hours increased
    driver_id = data["driver_id"]
    response = await client.get("/drivers")
    drivers = response.json()["drivers"]
    driver = next(d for d in drivers if d["driver_id"] == driver_id)
    assert driver["hours_driven_today"] > 0


@pytest.mark.asyncio
async def test_complete_cancelled_assignment_fails(client):
    # Create and cancel assignment
    order = {
        "order_id": "TEST011",
        "customer": "Test Customer",
        "pickup_lat": 28.6139,
        "pickup_lon": 77.2090,
        "drop_lat": 28.7041,
        "drop_lon": 77.1025,
        "weight_kg": 1000,
        "volume_m3": 5.0,
        "temp_controlled": False,
        "hazmat": False,
        "priority": "standard"
    }
    await client.post("/orders/route", json=order)
    await client.delete("/assignments/TEST011")

    # Try to complete - should fail
    response = await client.post("/assignments/TEST011/complete")
    assert response.status_code == 400


@pytest.mark.asyncio
async def test_concurrent_routing_different_orders(client):
    """Test that two concurrent requests for different orders don't assign same resources."""
    import asyncio

    order1 = {
        "order_id": "CONCURRENT001",
        "customer": "Test",
        "pickup_lat": 28.6139,
        "pickup_lon": 77.2090,
        "drop_lat": 28.7041,
        "drop_lon": 77.1025,
        "weight_kg": 1000,
        "volume_m3": 5.0,
        "temp_controlled": False,
        "hazmat": False,
        "priority": "standard"
    }

    order2 = {
        "order_id": "CONCURRENT002",
        "customer": "Test",
        "pickup_lat": 28.6139,
        "pickup_lon": 77.2090,
        "drop_lat": 28.7041,
        "drop_lon": 77.1025,
        "weight_kg": 500,
        "volume_m3": 2.0,
        "temp_controlled": False,
        "hazmat": False,
        "priority": "standard"
    }

    # Send concurrently
    async def route(order):
        return await client.post("/orders/route", json=order)

    results = await asyncio.gather(route(order1), route(order2))

    # Both should succeed with different driver/truck
    data1 = results[0].json()
    data2 = results[1].json()

    assert data1["success"] is True
    assert data2["success"] is True
    assert data1["driver"]["driver_id"] != data2["driver"]["driver_id"]
    assert data1["truck"]["truck_id"] != data2["truck"]["truck_id"]


@pytest.mark.asyncio
async def test_batch_priority_ordering(client):
    """Test that express orders are processed first in batch."""
    orders = [
        {
            "order_id": "PRIORITY001",
            "customer": "Test",
            "pickup_lat": 28.6139,
            "pickup_lon": 77.2090,
            "drop_lat": 28.7041,
            "drop_lon": 77.1025,
            "weight_kg": 100,
            "volume_m3": 1.0,
            "temp_controlled": False,
            "hazmat": False,
            "priority": "standard"
        },
        {
            "order_id": "PRIORITY002",
            "customer": "Test",
            "pickup_lat": 28.6139,
            "pickup_lon": 77.2090,
            "drop_lat": 28.7041,
            "drop_lon": 77.1025,
            "weight_kg": 100,
            "volume_m3": 1.0,
            "temp_controlled": False,
            "hazmat": False,
            "priority": "express"
        }
    ]
    response = await client.post("/orders/route-batch", json={"orders": orders})
    assert response.status_code == 200
    data = response.json()
    # Express should be processed first - check order in results
    results = data["results"]
    assert results[0]["order_id"] == "PRIORITY002"  # Express first
    assert results[1]["order_id"] == "PRIORITY001"