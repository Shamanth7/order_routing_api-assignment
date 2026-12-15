"""Pydantic models for the Order Routing API."""
from enum import Enum
from typing import Optional, Literal
from pydantic import BaseModel, Field, field_validator


class LicenceClass(str, Enum):
    LMV = "LMV"
    HMV = "HMV"


class Depot(str, Enum):
    DEL = "DEL"
    BOM = "BOM"
    BLR = "BLR"
    HYD = "HYD"


class TruckType(str, Enum):
    MINI = "mini"
    LCV = "lcv"
    FT14 = "14ft"
    FT20 = "20ft"
    REEFER = "reefer"
    REEFER_HV = "reefer_hv"


class TruckStatus(str, Enum):
    AVAILABLE = "available"
    MAINTENANCE = "maintenance"
    ASSIGNED = "assigned"


class DriverStatus(str, Enum):
    ON_DUTY = "on_duty"
    OFF_DUTY = "off_duty"
    ASSIGNED = "assigned"


class Priority(str, Enum):
    EXPRESS = "express"
    STANDARD = "standard"


class AssignmentStatus(str, Enum):
    ASSIGNED = "assigned"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class Location(BaseModel):
    lat: float = Field(..., ge=-90, le=90)
    lon: float = Field(..., ge=-180, le=180)


class Driver(BaseModel):
    driver_id: str
    name: str
    licence_class: LicenceClass
    hazmat_certified: bool
    depot: Depot
    hours_driven_today: float = Field(..., ge=0)
    on_duty: bool
    rating: float = Field(..., ge=1.0, le=5.0)
    status: DriverStatus = DriverStatus.OFF_DUTY

    @field_validator("hours_driven_today", mode="before")
    @classmethod
    def parse_hours(cls, v):
        if isinstance(v, str):
            return float(v)
        return v

    @field_validator("on_duty", mode="before")
    @classmethod
    def parse_on_duty(cls, v):
        if isinstance(v, str):
            return v.lower() == "true"
        return bool(v)

    @field_validator("hazmat_certified", mode="before")
    @classmethod
    def parse_hazmat(cls, v):
        if isinstance(v, str):
            return v.lower() == "true"
        return bool(v)


class Truck(BaseModel):
    truck_id: str
    type: TruckType
    capacity_kg: int = Field(..., gt=0)
    capacity_m3: float = Field(..., gt=0)
    gvw_kg: int = Field(..., gt=0)
    refrigerated: bool
    hazmat_approved: bool
    depot: Depot
    status: TruckStatus = TruckStatus.AVAILABLE

    @field_validator("refrigerated", "hazmat_approved", mode="before")
    @classmethod
    def parse_bool(cls, v):
        if isinstance(v, str):
            return v.lower() == "true"
        return bool(v)

    @field_validator("capacity_kg", "capacity_m3", "gvw_kg", mode="before")
    @classmethod
    def parse_numeric(cls, v):
        if isinstance(v, str):
            return float(v) if "." in v else int(v)
        return v


class Order(BaseModel):
    order_id: str
    customer: str
    pickup: Location
    drop: Location
    weight_kg: float = Field(..., gt=0)
    volume_m3: float = Field(..., gt=0)
    temp_controlled: bool = False
    hazmat: bool = False
    priority: Priority = Priority.STANDARD

    @field_validator("temp_controlled", "hazmat", mode="before")
    @classmethod
    def parse_bool(cls, v):
        if isinstance(v, str):
            return v.lower() == "true"
        return bool(v)

    @field_validator("weight_kg", "volume_m3", mode="before")
    @classmethod
    def parse_numeric(cls, v):
        if isinstance(v, str):
            return float(v)
        return v

    @field_validator("priority", mode="before")
    @classmethod
    def parse_priority(cls, v):
        if isinstance(v, str):
            v_lower = v.lower()
            if v_lower in ("express", "standard"):
                return v_lower
            raise ValueError(f"Invalid priority: {v}. Must be 'express' or 'standard'")
        return v


class OrderRouteRequest(BaseModel):
    order_id: str
    customer: str
    pickup_lat: float
    pickup_lon: float
    drop_lat: float
    drop_lon: float
    weight_kg: float
    volume_m3: float
    temp_controlled: bool = False
    hazmat: bool = False
    priority: Priority = Priority.STANDARD

    def to_order(self) -> Order:
        return Order(
            order_id=self.order_id,
            customer=self.customer,
            pickup=Location(lat=self.pickup_lat, lon=self.pickup_lon),
            drop=Location(lat=self.drop_lat, lon=self.drop_lon),
            weight_kg=self.weight_kg,
            volume_m3=self.volume_m3,
            temp_controlled=self.temp_controlled,
            hazmat=self.hazmat,
            priority=self.priority,
        )


class RoutingRuleResult(BaseModel):
    rule: str
    passed: bool
    reason: Optional[str] = None


class RoutingResponse(BaseModel):
    success: bool
    order_id: str
    driver: Optional[Driver] = None
    truck: Optional[Truck] = None
    estimated_hours: Optional[float] = None
    distance_km: Optional[float] = None
    reason: Optional[str] = None
    failed_rules: list[RoutingRuleResult] = []


class Assignment(BaseModel):
    order_id: str
    driver_id: str
    truck_id: str
    estimated_hours: float
    distance_km: float
    status: AssignmentStatus = AssignmentStatus.ASSIGNED
    reason: str
    created_at: str  # ISO format timestamp


class HealthResponse(BaseModel):
    status: str = "ok"
    version: str = "1.0.0"


class DriversResponse(BaseModel):
    drivers: list[Driver]
    count: int


class TrucksResponse(BaseModel):
    trucks: list[Truck]
    count: int


class AssignmentsResponse(BaseModel):
    assignments: list[Assignment]
    count: int


class BatchRouteRequest(BaseModel):
    orders: list[OrderRouteRequest]


class BatchRouteResponse(BaseModel):
    results: list[RoutingResponse]
    successful: int
    failed: int