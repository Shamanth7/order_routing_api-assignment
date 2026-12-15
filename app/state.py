"""Thread-safe in-memory state management."""
import asyncio
from datetime import datetime
from typing import Optional
from contextlib import asynccontextmanager

from app.models import Driver, Truck, Order, Assignment, AssignmentStatus, DriverStatus, TruckStatus
from app.routing import find_best_pair, get_failure_reasons, validate_pair, estimate_trip_hours


class FleetState:
    """Thread-safe fleet state management."""

    def __init__(self):
        self._drivers: dict[str, Driver] = {}
        self._trucks: dict[str, Truck] = {}
        self._assignments: dict[str, Assignment] = {}
        self._lock = asyncio.Lock()
        self._order_idempotency: dict[str, str] = {}  # order_id -> assignment_id

    async def initialize(self, drivers: list[Driver], trucks: list[Truck]):
        """Initialize state with drivers and trucks (creates fresh copies)."""
        async with self._lock:
            # Create fresh copies to avoid test pollution
            self._drivers = {}
            for d in drivers:
                self._drivers[d.driver_id] = Driver(
                    driver_id=d.driver_id,
                    name=d.name,
                    licence_class=d.licence_class,
                    hazmat_certified=d.hazmat_certified,
                    depot=d.depot,
                    hours_driven_today=d.hours_driven_today,
                    on_duty=d.on_duty,
                    rating=d.rating,
                    status=DriverStatus.OFF_DUTY if not d.on_duty else DriverStatus.ON_DUTY
                )
            self._trucks = {}
            for t in trucks:
                self._trucks[t.truck_id] = Truck(
                    truck_id=t.truck_id,
                    type=t.type,
                    capacity_kg=t.capacity_kg,
                    capacity_m3=t.capacity_m3,
                    gvw_kg=t.gvw_kg,
                    refrigerated=t.refrigerated,
                    hazmat_approved=t.hazmat_approved,
                    depot=t.depot,
                    status=TruckStatus.AVAILABLE
                )
            self._assignments = {}
            self._order_idempotency = {}

    @asynccontextmanager
    async def transaction(self):
        """Context manager for atomic operations."""
        async with self._lock:
            yield self

    # Driver operations
    async def get_driver(self, driver_id: str) -> Optional[Driver]:
        async with self._lock:
            return self._drivers.get(driver_id)

    async def get_all_drivers(self, available_only: bool = False) -> list[Driver]:
        async with self._lock:
            drivers = list(self._drivers.values())
            if available_only:
                drivers = [d for d in drivers if d.on_duty and d.status != DriverStatus.ASSIGNED]
            return drivers

    async def set_driver_status(self, driver_id: str, status: DriverStatus):
        async with self._lock:
            if driver_id in self._drivers:
                self._drivers[driver_id].status = status

    async def add_driver_hours(self, driver_id: str, hours: float):
        async with self._lock:
            if driver_id in self._drivers:
                self._drivers[driver_id].hours_driven_today += hours

    # Truck operations
    async def get_truck(self, truck_id: str) -> Optional[Truck]:
        async with self._lock:
            return self._trucks.get(truck_id)

    async def get_all_trucks(self, available_only: bool = False) -> list[Truck]:
        async with self._lock:
            trucks = list(self._trucks.values())
            if available_only:
                trucks = [t for t in trucks if t.status == TruckStatus.AVAILABLE]
            return trucks

    async def set_truck_status(self, truck_id: str, status: TruckStatus):
        async with self._lock:
            if truck_id in self._trucks:
                self._trucks[truck_id].status = status

    # Assignment operations
    async def get_assignment(self, order_id: str) -> Optional[Assignment]:
        async with self._lock:
            return self._assignments.get(order_id)

    async def get_all_assignments(self) -> list[Assignment]:
        async with self._lock:
            return list(self._assignments.values())

    async def create_assignment(
        self,
        order: Order,
        driver: Driver,
        truck: Truck,
        estimated_hours: float,
        distance_km: float,
        reason: str
    ) -> Assignment:
        """Create a new assignment atomically."""
        async with self._lock:
            # Check idempotency
            if order.order_id in self._order_idempotency:
                existing_id = self._order_idempotency[order.order_id]
                if existing_id in self._assignments:
                    return self._assignments[existing_id]

            # Verify driver and truck are still available
            if driver.driver_id not in self._drivers or truck.truck_id not in self._trucks:
                raise ValueError("Driver or truck no longer exists")

            driver_obj = self._drivers[driver.driver_id]
            truck_obj = self._trucks[truck.truck_id]

            if driver_obj.status.value == "assigned" or not driver_obj.on_duty:
                raise ValueError(f"Driver {driver.driver_id} no longer available")
            if truck_obj.status.value != "available":
                raise ValueError(f"Truck {truck.truck_id} no longer available")

            # Re-validate the pair
            is_valid, failed_rules, _, _ = validate_pair(driver_obj, truck_obj, order)
            if not is_valid:
                raise ValueError(f"Pair no longer valid: {[f.reason for f in failed_rules]}")

            # Create assignment
            assignment = Assignment(
                order_id=order.order_id,
                driver_id=driver.driver_id,
                truck_id=truck.truck_id,
                estimated_hours=estimated_hours,
                distance_km=distance_km,
                status=AssignmentStatus.ASSIGNED,
                reason=reason,
                created_at=datetime.utcnow().isoformat() + "Z"
            )

            # Update state
            self._assignments[order.order_id] = assignment
            self._order_idempotency[order.order_id] = order.order_id
            driver_obj.status = DriverStatus.ASSIGNED
            truck_obj.status = TruckStatus.ASSIGNED

            return assignment

    async def cancel_assignment(self, order_id: str) -> bool:
        """Cancel an assignment and free resources."""
        async with self._lock:
            assignment = self._assignments.get(order_id)
            if not assignment:
                return False
            if assignment.status == AssignmentStatus.COMPLETED:
                return False  # Can't cancel completed

            # Free driver and truck
            driver = self._drivers.get(assignment.driver_id)
            truck = self._trucks.get(assignment.truck_id)

            if driver:
                driver.status = DriverStatus.ON_DUTY if driver.on_duty else DriverStatus.OFF_DUTY
            if truck:
                truck.status = TruckStatus.AVAILABLE

            assignment.status = AssignmentStatus.CANCELLED
            # Keep assignment for history but mark cancelled
            return True

    async def complete_assignment(self, order_id: str) -> Optional[Assignment]:
        """Mark assignment as completed, free truck, add hours to driver."""
        async with self._lock:
            assignment = self._assignments.get(order_id)
            if not assignment:
                return None
            if assignment.status == AssignmentStatus.COMPLETED:
                return assignment  # Idempotent
            if assignment.status == AssignmentStatus.CANCELLED:
                raise ValueError("Cannot complete cancelled assignment")

            driver = self._drivers.get(assignment.driver_id)
            truck = self._trucks.get(assignment.truck_id)

            if driver:
                driver.hours_driven_today += assignment.estimated_hours
                driver.status = DriverStatus.ON_DUTY if driver.on_duty else DriverStatus.OFF_DUTY
            if truck:
                truck.status = TruckStatus.AVAILABLE

            assignment.status = AssignmentStatus.COMPLETED
            return assignment

    # Routing operations
    async def route_order(self, order: Order) -> tuple[bool, Optional[Assignment], list]:
        """Route an order to the best available driver-truck pair."""
        async with self._lock:
            # Check idempotency first
            if order.order_id in self._order_idempotency:
                existing_id = self._order_idempotency[order.order_id]
                if existing_id in self._assignments:
                    return True, self._assignments[existing_id], []

            # Get available drivers and trucks
            available_drivers = [d for d in self._drivers.values()
                               if d.on_duty and d.status.value != "assigned"]
            available_trucks = [t for t in self._trucks.values()
                              if t.status.value == "available"]

            assigned_driver_ids = {a.driver_id for a in self._assignments.values()
                                 if a.status == AssignmentStatus.ASSIGNED}
            assigned_truck_ids = {a.truck_id for a in self._assignments.values()
                                if a.status == AssignmentStatus.ASSIGNED}

            # Find best pair
            best = find_best_pair(
                available_drivers, available_trucks, order,
                assigned_driver_ids, assigned_truck_ids
            )

            if best is None:
                # Get failure reasons
                failures = get_failure_reasons(
                    available_drivers, available_trucks, order,
                    assigned_driver_ids, assigned_truck_ids
                )
                return False, None, failures

            # Create assignment
            assignment = Assignment(
                order_id=order.order_id,
                driver_id=best.driver.driver_id,
                truck_id=best.truck.truck_id,
                estimated_hours=best.estimated_hours,
                distance_km=best.distance_km,
                status=AssignmentStatus.ASSIGNED,
                reason=best.reason,
                created_at=datetime.utcnow().isoformat() + "Z"
            )

            # Update state
            self._assignments[order.order_id] = assignment
            self._order_idempotency[order.order_id] = order.order_id
            self._drivers[best.driver.driver_id].status = DriverStatus.ASSIGNED
            self._trucks[best.truck.truck_id].status = TruckStatus.ASSIGNED

            return True, assignment, []

    async def route_batch(self, orders: list[Order]) -> list[tuple[Order, bool, Optional[Assignment], list]]:
        """Route multiple orders in sequence (priority first)."""
        results = []

        # Sort: express first, then by weight (heavier first - harder to place)
        sorted_orders = sorted(orders, key=lambda o: (
            0 if o.priority.value == "express" else 1,
            -o.weight_kg
        ))

        for order in sorted_orders:
            success, assignment, failures = await self.route_order(order)
            results.append((order, success, assignment, failures))

        return results


# Global state instance
fleet_state = FleetState()