# Order Routing API

A FastAPI service that routes delivery orders to the best available driver-truck pair based on hard constraints and a scoring algorithm.

## Quick Start

### Prerequisites
- Python 3.11+
- uv (recommended) or pip

### Installation
```bash
# Using uv (fastest)
uv sync

# Or using pip
pip install -r requirements.txt
pip install -e ".[test]"
```

### Running the Service
```bash
# Development with auto-reload
uv run uvicorn app.main:app --reload

# Or directly
uv run python -m app.main
```

The API will be available at `http://localhost:8000`

### Running Tests
```bash
# All tests
uv run pytest

# With coverage
uv run pytest --cov=app --cov-report=term-missing
```

---

## API Endpoints

### Health Check
```bash
GET /health
```
```json
{
  "status": "ok",
  "version": "1.0.0"
}
```

### List Drivers
```bash
GET /drivers?available_only=false
```
```bash
# Only available (on-duty, unassigned) drivers
GET /drivers?available_only=true
```

### List Trucks
```bash
GET /trucks?available_only=false
```
```bash
# Only available trucks
GET /trucks?available_only=true
```

### Route Single Order
```bash
POST /orders/route
Content-Type: application/json

{
  "order_id": "ORD001",
  "customer": "Acme Corp",
  "pickup_lat": 28.6139,
  "pickup_lon": 77.2090,
  "drop_lat": 28.7041,
  "drop_lon": 77.1025,
  "weight_kg": 1500,
  "volume_m3": 8.0,
  "temp_controlled": false,
  "hazmat": false,
  "priority": "standard"
}
```

**Success Response (200):**
```json
{
  "success": true,
  "order_id": "ORD001",
  "driver": { ... },
  "truck": { ... },
  "estimated_hours": 1.23,
  "distance_km": 29.5,
  "reason": "score=142.3 (size_utilization=45.2%, express_driver_rating=4.5, hours_remaining=9.0h, distance=29.5km)"
}
```

**Failure Response (200 - not an error):**
```json
{
  "success": false,
  "order_id": "ORD001",
  "driver": null,
  "truck": null,
  "estimated_hours": null,
  "distance_km": null,
  "reason": "No valid driver-truck pair found",
  "failed_rules": [
    {"rule": "capacity", "passed": false, "reason": "Truck T001 capacity 750kg < order weight 1500kg"},
    {"rule": "hazmat", "passed": false, "reason": "Order is hazmat but truck T001 is not hazmat approved"}
  ]
}
```

### Route Batch Orders
```bash
POST /orders/route-batch
Content-Type: application/json

{
  "orders": [
    { "order_id": "BATCH001", "customer": "...", "pickup_lat": ..., ... },
    { "order_id": "BATCH002", "customer": "...", "pickup_lat": ..., ... }
  ]
}
```

Orders are processed in priority order: **express first**, then by **weight descending** (heavier orders are harder to place).

### List Assignments
```bash
GET /assignments
```

### Get Assignment
```bash
GET /assignments/{order_id}
```

### Cancel Assignment
```bash
DELETE /assignments/{order_id}
```
Frees the driver and truck. Cannot cancel completed assignments.

### Complete Assignment
```bash
POST /assignments/{order_id}/complete
```
Marks delivery as done. Frees the truck. Adds trip hours to driver's `hours_driven_today`. Idempotent.

---

## Hard Routing Rules

All rules must pass for a valid assignment:

| # | Rule | Description |
|---|------|-------------|
| 1 | **Availability** | Truck status=`available`, driver `on_duty=true`, neither assigned to another open order |
| 2 | **Capacity** | `truck.capacity_kg >= order.weight_kg` AND `truck.capacity_m3 >= order.volume_m3` |
| 3 | **Temperature** | If `order.temp_controlled=true` → `truck.refrigerated=true` |
| 4 | **Hazmat** | If `order.hazmat=true` → `truck.hazmat_approved=true` AND `driver.hazmat_certified=true` |
| 5 | **HMV Licence** | If `truck.gvw_kg > 7500` → `driver.licence_class=HMV` |
| 6 | **Same Depot** | Driver and truck must share the same depot |
| 7 | **Driver Hours** | `driver.hours_driven_today + trip_estimate <= 9 hours`<br>Trip = (depot→pickup + pickup→drop) / 40 km/h + 0.5h handling |
| 8 | **Pickup Distance** | Pickup must be within 100 km of depot (haversine distance) |

---

## Scoring Algorithm (How "Best" is Chosen)

When multiple valid pairs exist, the service scores each pair and picks the highest. The score combines:

| Factor | Weight | Rationale |
|--------|--------|-----------|
| **Right-size truck** | 2.0× utilization | Prefer smallest sufficient truck. High utilization = less waste. |
| **Right-type truck** | ±10–20 | Penalize using reefer/hazmat trucks when not needed. Bonus for correct use. |
| **Express → best driver** | 10× rating | Express orders get highest-rated drivers (rating 1–5 → 10–50 pts). |
| **Standard → driver rating** | 5× rating | Still prefer better drivers but less aggressively. |
| **Workload balance** | 30× hours_remaining/9 | Prefer drivers with more hours left (spreads work fairly). |
| **Distance efficiency** | 50 - distance/10 | Shorter trips score higher (max 50 at 0km, 0 at 500km). |

**Example reason string:**
```
score=142.3 (size_utilization=45.2%, correct_reefer, express_driver_rating=4.5, hours_remaining=9.0h, distance=29.5km)
```

### Why this scoring?
- **Dispatcher perspective**: Don't waste a 20ft truck on a 500kg parcel. Don't burn a hazmat-certified driver on a normal order. Give express orders your best people.
- **Fleet efficiency**: Right-sizing reduces fuel cost and leaves large trucks for large orders.
- **Driver fairness**: Balancing hours prevents burnout and keeps more drivers available for later orders.
- **Operational simplicity**: The score is a single number but the reason string makes it auditable.

---

## Assumptions & Design Decisions

### Data Handling
- **Invalid CSV rows are skipped with warnings** (logged). The generator includes deliberate awkward cases:
  - Duplicate `order_id` (O0001) → first one kept
  - Zero weight/volume (O0028) → rejected
  - Too heavy (O0026, 9000kg) → no truck can carry → fails capacity rule
  - Cross-depot long haul (O0029, ~1250km) → fails driver hours rule
- **Boolean CSV values** are case-insensitive (`true`/`false`)
- **Depot codes** must be DEL/BOM/BLR/HYD (validated)

### State Management
- **In-memory only** — no database. State is lost on restart.
- **Thread-safe** using `asyncio.Lock` for all mutations.
- **Idempotency**: `POST /orders/route` with same `order_id` returns existing assignment (no double-booking).
- **Concurrency**: Atomic transactions prevent two simultaneous requests from assigning the same driver/truck.

### Batch Processing Order
1. **Express priority first** — urgent orders get first pick of resources
2. **Heavier orders first** — harder to place, so place them before lighter ones consume suitable trucks

### Restart Behavior
- All assignments, driver hours, and truck statuses reset to CSV initial state.
- **Acceptable for this scope** — a production system would persist to PostgreSQL/Redis.

### Error Handling
- **Invalid input** → 422 Unprocessable Entity (Pydantic validation)
- **Unroutable order** → 200 OK with `success=false` and detailed `failed_rules` (not a server error)
- **Not found** → 404
- **Invalid state transition** (cancel completed, complete cancelled) → 400

---

## Project Structure
```
order_routing_api/
├── app/
│   ├── __init__.py
│   ├── main.py           # FastAPI app & endpoints
│   ├── models.py         # Pydantic models
│   ├── data_loader.py    # CSV loading & validation
│   ├── routing.py        # Haversine, rules, scoring
│   └── state.py          # Thread-safe in-memory state
├── data/
│   ├── drivers.csv
│   ├── trucks.csv
│   └── orders.csv
├── docs/
│   └── DATA_DICTIONARY.md
├── tests/
│   ├── __init__.py
│   ├── test_routing.py   # Unit tests for rules & scoring
│   └── test_api.py       # Integration tests for endpoints
├── requirements.txt
├── pyproject.toml
└── README.md
```

---

## What I'd Do Next (With More Time)

1. **Persistence**: Add PostgreSQL with SQLAlchemy for durable state, driver hours, assignment history.
2. **Authentication**: API keys or JWT for dispatcher access control.
3. **Observability**: Structured logging, Prometheus metrics (`orders_routed_total`, `routing_latency_seconds`), OpenTelemetry tracing.
4. **Real distances**: Integrate OSRM/Google Maps for actual road distances instead of haversine.
5. **Time windows**: Add pickup/delivery time windows and driver shift schedules.
6. **Reoptimization**: Periodic rebalancing when new orders arrive or drivers finish early.
7. **Dashboard**: Simple web UI for dispatchers to view fleet status and manual override.
8. **More tests**: Property-based testing (hypothesis) for routing rules, load testing with Locust.

---
