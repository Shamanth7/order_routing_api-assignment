"""CSV data loading with validation."""
import csv
import logging
from pathlib import Path
from typing import Optional

from app.models import Driver, Truck, Order, Depot, Location, Priority

logger = logging.getLogger(__name__)

DEPOT_COORDS = {
    Depot.DEL: (28.6139, 77.2090),
    Depot.BOM: (19.0760, 72.8777),
    Depot.BLR: (12.9716, 77.5946),
    Depot.HYD: (17.3850, 78.4867),
}


def load_drivers(csv_path: Path) -> list[Driver]:
    """Load drivers from CSV with validation."""
    drivers = []
    seen_ids = set()

    with open(csv_path, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row_num, row in enumerate(reader, start=2):
            try:
                driver_id = row.get("driver_id", "").strip()
                if not driver_id:
                    logger.warning(f"Row {row_num}: Missing driver_id, skipping")
                    continue

                if driver_id in seen_ids:
                    logger.warning(f"Row {row_num}: Duplicate driver_id {driver_id}, skipping")
                    continue
                seen_ids.add(driver_id)

                # Parse and validate fields
                depot_str = row.get("depot", "").strip().upper()
                try:
                    depot = Depot(depot_str)
                except ValueError:
                    logger.warning(f"Row {row_num}: Invalid depot '{depot_str}' for driver {driver_id}, skipping")
                    continue

                driver = Driver(
                    driver_id=driver_id,
                    name=row.get("name", "").strip(),
                    licence_class=row.get("licence_class", "").strip().upper(),
                    hazmat_certified=row.get("hazmat_certified", "").strip(),
                    depot=depot,
                    hours_driven_today=row.get("hours_driven_today", "0"),
                    on_duty=row.get("on_duty", "").strip(),
                    rating=row.get("rating", "0"),
                )
                drivers.append(driver)
            except Exception as e:
                logger.warning(f"Row {row_num}: Failed to parse driver: {e}, skipping")
                continue

    logger.info(f"Loaded {len(drivers)} valid drivers from {csv_path}")
    return drivers


def load_trucks(csv_path: Path) -> list[Truck]:
    """Load trucks from CSV with validation."""
    trucks = []
    seen_ids = set()

    with open(csv_path, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row_num, row in enumerate(reader, start=2):
            try:
                truck_id = row.get("truck_id", "").strip()
                if not truck_id:
                    logger.warning(f"Row {row_num}: Missing truck_id, skipping")
                    continue

                if truck_id in seen_ids:
                    logger.warning(f"Row {row_num}: Duplicate truck_id {truck_id}, skipping")
                    continue
                seen_ids.add(truck_id)

                depot_str = row.get("depot", "").strip().upper()
                try:
                    depot = Depot(depot_str)
                except ValueError:
                    logger.warning(f"Row {row_num}: Invalid depot '{depot_str}' for truck {truck_id}, skipping")
                    continue

                truck = Truck(
                    truck_id=truck_id,
                    type=row.get("type", "").strip().lower(),
                    capacity_kg=row.get("capacity_kg", "0"),
                    capacity_m3=row.get("capacity_m3", "0"),
                    gvw_kg=row.get("gvw_kg", "0"),
                    refrigerated=row.get("refrigerated", "").strip(),
                    hazmat_approved=row.get("hazmat_approved", "").strip(),
                    depot=depot,
                    status=row.get("status", "available").strip().lower(),
                )
                trucks.append(truck)
            except Exception as e:
                logger.warning(f"Row {row_num}: Failed to parse truck: {e}, skipping")
                continue

    logger.info(f"Loaded {len(trucks)} valid trucks from {csv_path}")
    return trucks


def load_orders(csv_path: Path) -> list[Order]:
    """Load orders from CSV with validation."""
    orders = []
    seen_ids = set()

    with open(csv_path, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row_num, row in enumerate(reader, start=2):
            try:
                order_id = row.get("order_id", "").strip()
                if not order_id:
                    logger.warning(f"Row {row_num}: Missing order_id, skipping")
                    continue

                if order_id in seen_ids:
                    logger.warning(f"Row {row_num}: Duplicate order_id {order_id}, skipping (keeping first)")
                    continue
                seen_ids.add(order_id)

                # Validate coordinates
                try:
                    pickup_lat = float(row.get("pickup_lat", "0"))
                    pickup_lon = float(row.get("pickup_lon", "0"))
                    drop_lat = float(row.get("drop_lat", "0"))
                    drop_lon = float(row.get("drop_lon", "0"))
                except ValueError:
                    logger.warning(f"Row {row_num}: Invalid coordinates for order {order_id}, skipping")
                    continue

                # Validate weight and volume
                try:
                    weight_kg = float(row.get("weight_kg", "0"))
                    volume_m3 = float(row.get("volume_m3", "0"))
                except ValueError:
                    logger.warning(f"Row {row_num}: Invalid weight/volume for order {order_id}, skipping")
                    continue

                if weight_kg <= 0 or volume_m3 <= 0:
                    logger.warning(f"Row {row_num}: Zero or negative weight/volume for order {order_id}, skipping")
                    continue

                order = Order(
                    order_id=order_id,
                    customer=row.get("customer", "").strip(),
                    pickup=Location(lat=pickup_lat, lon=pickup_lon),
                    drop=Location(lat=drop_lat, lon=drop_lon),
                    weight_kg=weight_kg,
                    volume_m3=volume_m3,
                    temp_controlled=row.get("temp_controlled", "").strip(),
                    hazmat=row.get("hazmat", "").strip(),
                    priority=row.get("priority", "standard").strip().lower(),
                )
                orders.append(order)
            except Exception as e:
                logger.warning(f"Row {row_num}: Failed to parse order: {e}, skipping")
                continue

    logger.info(f"Loaded {len(orders)} valid orders from {csv_path}")
    return orders


def load_all_data(data_dir: Optional[Path] = None) -> tuple[list[Driver], list[Truck], list[Order]]:
    """Load all data from CSV files."""
    if data_dir is None:
        data_dir = Path(__file__).resolve().parent.parent / "data"

    drivers = load_drivers(data_dir / "drivers.csv")
    trucks = load_trucks(data_dir / "trucks.csv")
    orders = load_orders(data_dir / "orders.csv")

    return drivers, trucks, orders