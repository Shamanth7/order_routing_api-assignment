"""FastAPI application for Order Routing API."""
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, status
from fastapi.responses import JSONResponse

from app.models import (
    Driver, Truck, Order, Assignment,
    OrderRouteRequest, BatchRouteRequest,
    RoutingResponse, DriversResponse, TrucksResponse,
    AssignmentsResponse, HealthResponse,
    BatchRouteResponse, Priority
)
from app.data_loader import load_all_data
from app.state import fleet_state

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

DATA_DIR = Path(__file__).resolve().parent.parent / "data"


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Load data on startup."""
    logger.info("Starting Order Routing API...")
    drivers, trucks, _ = load_all_data(DATA_DIR)
    await fleet_state.initialize(drivers, trucks)
    logger.info(f"Loaded {len(drivers)} drivers and {len(trucks)} trucks")
    yield
    logger.info("Shutting down...")


app = FastAPI(
    title="Order Routing API",
    description="API for routing delivery orders to drivers and trucks",
    version="1.0.0",
    lifespan=lifespan,
)


@app.get("/health", response_model=HealthResponse)
async def health():
    """Health check endpoint."""
    return HealthResponse()


@app.get("/drivers", response_model=DriversResponse)
async def list_drivers(available_only: bool = Query(False, description="Filter to available drivers only")):
    """List all drivers, optionally filtered to available only."""
    drivers = await fleet_state.get_all_drivers(available_only=available_only)
    return DriversResponse(drivers=drivers, count=len(drivers))


@app.get("/trucks", response_model=TrucksResponse)
async def list_trucks(available_only: bool = Query(False, description="Filter to available trucks only")):
    """List all trucks, optionally filtered to available only."""
    trucks = await fleet_state.get_all_trucks(available_only=available_only)
    return TrucksResponse(trucks=trucks, count=len(trucks))


@app.post("/orders/route", response_model=RoutingResponse, status_code=status.HTTP_200_OK)
async def route_order(request: OrderRouteRequest):
    """Route a single order to the best available driver-truck pair."""
    try:
        order = request.to_order()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    success, assignment, failures = await fleet_state.route_order(order)

    if success and assignment:
        driver = await fleet_state.get_driver(assignment.driver_id)
        truck = await fleet_state.get_truck(assignment.truck_id)
        return RoutingResponse(
            success=True,
            order_id=order.order_id,
            driver=driver,
            truck=truck,
            estimated_hours=assignment.estimated_hours,
            distance_km=assignment.distance_km,
            reason=assignment.reason,
        )
    else:
        return RoutingResponse(
            success=False,
            order_id=order.order_id,
            driver=None,
            truck=None,
            estimated_hours=None,
            distance_km=None,
            reason="No valid driver-truck pair found",
            failed_rules=failures,
        )


@app.post("/orders/route-batch", response_model=BatchRouteResponse)
async def route_batch(request: BatchRouteRequest):
    """Route multiple orders in one call. Processes express orders first, then by weight descending."""
    orders = []
    for req in request.orders:
        try:
            orders.append(req.to_order())
        except ValueError as e:
            # Return error for this order but continue with others
            raise HTTPException(status_code=400, detail=f"Invalid order {req.order_id}: {e}")

    results = await fleet_state.route_batch(orders)

    routing_results = []
    successful = 0
    failed = 0

    for order, success, assignment, failures in results:
        if success and assignment:
            driver = await fleet_state.get_driver(assignment.driver_id)
            truck = await fleet_state.get_truck(assignment.truck_id)
            routing_results.append(RoutingResponse(
                success=True,
                order_id=order.order_id,
                driver=driver,
                truck=truck,
                estimated_hours=assignment.estimated_hours,
                distance_km=assignment.distance_km,
                reason=assignment.reason,
            ))
            successful += 1
        else:
            routing_results.append(RoutingResponse(
                success=False,
                order_id=order.order_id,
                driver=None,
                truck=None,
                estimated_hours=None,
                distance_km=None,
                reason="No valid driver-truck pair found",
                failed_rules=failures,
            ))
            failed += 1

    return BatchRouteResponse(results=routing_results, successful=successful, failed=failed)


@app.get("/assignments", response_model=AssignmentsResponse)
async def list_assignments():
    """List all assignments."""
    assignments = await fleet_state.get_all_assignments()
    return AssignmentsResponse(assignments=assignments, count=len(assignments))


@app.get("/assignments/{order_id}", response_model=Assignment)
async def get_assignment(order_id: str):
    """Get a specific assignment by order ID."""
    assignment = await fleet_state.get_assignment(order_id)
    if not assignment:
        raise HTTPException(status_code=404, detail=f"Assignment for order {order_id} not found")
    return assignment


@app.delete("/assignments/{order_id}", status_code=status.HTTP_200_OK)
async def cancel_assignment(order_id: str):
    """Cancel an assignment and free the driver and truck."""
    assignment = await fleet_state.get_assignment(order_id)
    if not assignment:
        raise HTTPException(status_code=404, detail=f"Assignment for order {order_id} not found")

    if assignment.status.value == "completed":
        raise HTTPException(status_code=400, detail="Cannot cancel completed assignment")

    success = await fleet_state.cancel_assignment(order_id)
    if not success:
        raise HTTPException(status_code=400, detail="Failed to cancel assignment")

    return {"message": f"Assignment for order {order_id} cancelled", "order_id": order_id}


@app.post("/assignments/{order_id}/complete", response_model=Assignment)
async def complete_assignment(order_id: str):
    """Mark an assignment as completed. Free the truck, add trip hours to driver."""
    assignment = await fleet_state.get_assignment(order_id)
    if not assignment:
        raise HTTPException(status_code=404, detail=f"Assignment for order {order_id} not found")

    if assignment.status.value == "cancelled":
        raise HTTPException(status_code=400, detail="Cannot complete cancelled assignment")

    try:
        completed = await fleet_state.complete_assignment(order_id)
        return completed
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)