"""Sensor platform for Advizeo Infra."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Callable

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    PERCENTAGE,
    SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
    EntityCategory,
    UnitOfElectricPotential,
    UnitOfEnergy,
    UnitOfTemperature,
    UnitOfVolume,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import AdvizeoConfigEntry
from .api import AdvizeoData, AdvizeoGateway, AdvizeoMeter, MeasurementPoint
from .const import (
    ATTR_CATEGORY,
    ATTR_LAST_MEASUREMENT,
    ATTR_LOCATION,
    ATTR_METER_ID,
    ATTR_METER_POINT_ID,
    ATTR_ONLINE_STATUS,
    ATTR_REMARK,
    ATTR_RSSI,
    ATTR_SERIAL_NUMBER,
    DOMAIN,
)
from .coordinator import AdvizeoDataUpdateCoordinator

CATEGORY_TRANSLATION_MAP: dict[tuple[str, str], str] = {
    ("heat", "energy"): "heat_energy",
    ("heat", "heat_volume"): "heat_volume",
    ("warm_water_supply", "water"): "warm_water",
    ("cold_water_supply", "water"): "cold_water",
    ("electricity", "energy"): "electricity",
    ("gas", "gas"): "gas",
}

CATEGORY_LABEL_MAP: dict[tuple[str, str], str] = {
    ("heat", "energy"): "Heat Energy",
    ("heat", "heat_volume"): "Heat Volume",
    ("warm_water_supply", "water"): "Warm Water",
    ("cold_water_supply", "water"): "Cold Water",
    ("electricity", "energy"): "Electricity",
    ("gas", "gas"): "Gas",
}


@dataclass(frozen=True, kw_only=True)
class AdvizeoGatewaySensorDescription(SensorEntityDescription):
    """Describes an Advizeo gateway diagnostic sensor."""

    value_fn: Callable[[AdvizeoGateway], Any]


GATEWAY_SENSORS: tuple[AdvizeoGatewaySensorDescription, ...] = (
    AdvizeoGatewaySensorDescription(
        key="battery",
        translation_key="gateway_battery",
        device_class=SensorDeviceClass.BATTERY,
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda gw: gw.battery,
    ),
    AdvizeoGatewaySensorDescription(
        key="mobile_signal",
        translation_key="gateway_mobile_signal",
        device_class=SensorDeviceClass.SIGNAL_STRENGTH,
        native_unit_of_measurement=SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda gw: gw.mobile_signal,
    ),
    AdvizeoGatewaySensorDescription(
        key="supply_voltage",
        translation_key="gateway_supply_voltage",
        device_class=SensorDeviceClass.VOLTAGE,
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda gw: gw.supply_voltage,
    ),
    AdvizeoGatewaySensorDescription(
        key="cpu_temp",
        translation_key="gateway_cpu_temp",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda gw: gw.cpu_temp,
    ),
    AdvizeoGatewaySensorDescription(
        key="last_heartbeat",
        translation_key="gateway_last_heartbeat",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda gw: gw.heartbeat_timestamp,
    ),
    AdvizeoGatewaySensorDescription(
        key="next_sample_time",
        translation_key="gateway_next_sample_time",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda gw: gw.next_sample_time,
    ),
    AdvizeoGatewaySensorDescription(
        key="next_transmission_time",
        translation_key="gateway_next_transmission_time",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda gw: gw.next_transmission_time,
    ),
)


def _meter_device_key(account_id: str, meter: AdvizeoMeter) -> str:
    """Return the device identifier key for a meter's parent unit or building."""
    if meter.estate_unit_id:
        return f"{account_id}_unit_{meter.estate_unit_id}"
    re_key = meter.real_estate_id or "common"
    return f"{account_id}_common_{re_key}"


def _meter_device_info(account_id: str, meter: AdvizeoMeter) -> DeviceInfo:
    """Build Home Assistant DeviceInfo for a meter's estate unit or building."""
    device_key = _meter_device_key(account_id, meter)
    if meter.estate_unit_id and meter.estate_unit_name:
        name = (
            f"{meter.real_estate_name} – {meter.estate_unit_name}"
            if meter.real_estate_name
            else meter.estate_unit_name
        )
    else:
        name = (
            f"{meter.real_estate_name} – Common"
            if meter.real_estate_name
            else "Advizeo Common"
        )
    return DeviceInfo(
        identifiers={(DOMAIN, device_key)},
        name=name,
        manufacturer="Advizeo",
        model="Utility Meter Group",
    )


def _gateway_device_info(account_id: str, gateway: AdvizeoGateway) -> DeviceInfo:
    """Build Home Assistant DeviceInfo for an Advizeo gateway."""
    return DeviceInfo(
        identifiers={(DOMAIN, f"{account_id}_gateway_{gateway.gateway_id}")},
        name=f"Advizeo Gateway {gateway.serial_number}",
        manufacturer="Advizeo",
        model=gateway.device_type or "Gateway",
        sw_version=gateway.firmware_version,
        serial_number=gateway.serial_number,
    )


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AdvizeoConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Advizeo Infra sensor entities."""
    coordinator = entry.runtime_data
    data: AdvizeoData = coordinator.data

    entities: list[SensorEntity] = []

    collision_counts: Counter[tuple[str, str, str]] = Counter()
    for meter in data.meters.values():
        dev_key = _meter_device_key(data.account_id, meter)
        for m_key in meter.measurements:
            collision_counts[(dev_key, meter.category, m_key)] += 1

    for meter_key, meter in data.meters.items():
        dev_key = _meter_device_key(data.account_id, meter)
        for m_key in meter.measurements:
            has_collision = (
                collision_counts[(dev_key, meter.category, m_key)] > 1
            )
            entities.append(
                AdvizeoMeterSensor(
                    coordinator=coordinator,
                    meter_key=meter_key,
                    measurement_key=m_key,
                    disambiguate=has_collision,
                )
            )

    for gw_id in data.gateways:
        for desc in GATEWAY_SENSORS:
            entities.append(
                AdvizeoGatewaySensor(
                    coordinator=coordinator,
                    gateway_id=gw_id,
                    description=desc,
                )
            )

    async_add_entities(entities)


class AdvizeoMeterSensor(
    CoordinatorEntity[AdvizeoDataUpdateCoordinator], SensorEntity
):
    """Representation of an active Advizeo meter measurement."""

    _attr_has_entity_name = True
    _attr_state_class = SensorStateClass.TOTAL_INCREASING

    def __init__(
        self,
        coordinator: AdvizeoDataUpdateCoordinator,
        meter_key: str,
        measurement_key: str,
        disambiguate: bool = False,
    ) -> None:
        """Initialize the meter sensor."""
        super().__init__(coordinator)
        self._meter_key = meter_key
        self._measurement_key = measurement_key

        data = coordinator.data
        meter = data.meters[meter_key]
        point = meter.measurements[measurement_key]

        self._attr_unique_id = f"{data.account_id}_meter_{meter_key}_{measurement_key}"
        self._attr_device_info = _meter_device_info(data.account_id, meter)

        if point.device_class == "energy":
            self._attr_device_class = SensorDeviceClass.ENERGY
            self._attr_native_unit_of_measurement = UnitOfEnergy.KILO_WATT_HOUR
        elif point.device_class == "water":
            self._attr_device_class = SensorDeviceClass.WATER
            self._attr_native_unit_of_measurement = UnitOfVolume.CUBIC_METERS
        elif point.device_class == "gas":
            self._attr_device_class = SensorDeviceClass.GAS
            self._attr_native_unit_of_measurement = UnitOfVolume.CUBIC_METERS
        else:
            self._attr_device_class = None
            self._attr_native_unit_of_measurement = point.unit

        if point.is_diagnostic:
            self._attr_entity_category = EntityCategory.DIAGNOSTIC

        t_key = CATEGORY_TRANSLATION_MAP.get((meter.category, measurement_key))
        if not disambiguate and t_key:
            self._attr_translation_key = t_key
        else:
            base_label = CATEGORY_LABEL_MAP.get(
                (meter.category, measurement_key),
                point.description or measurement_key.replace("_", " ").title(),
            )
            if disambiguate:
                suffix = meter.remark or meter.identifier
                self._attr_name = f"{base_label} ({suffix})"
            else:
                self._attr_name = base_label

    @property
    def _meter(self) -> AdvizeoMeter | None:
        return self.coordinator.data.meters.get(self._meter_key)

    @property
    def _point(self) -> MeasurementPoint | None:
        meter = self._meter
        if meter is None:
            return None
        return meter.measurements.get(self._measurement_key)

    @property
    def available(self) -> bool:
        """Return True if the meter and measurement point are available."""
        return super().available and self._point is not None

    @property
    def native_value(self) -> float | None:
        """Return the latest meter reading."""
        point = self._point
        return point.value if point is not None else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return metadata attributes for the meter."""
        meter = self._meter
        point = self._point
        if meter is None:
            return {}
        return {
            ATTR_METER_ID: meter.meter_id,
            ATTR_METER_POINT_ID: meter.meter_point_id,
            ATTR_SERIAL_NUMBER: meter.identifier,
            ATTR_CATEGORY: meter.category,
            ATTR_LOCATION: meter.meter_point_name,
            ATTR_REMARK: meter.remark,
            ATTR_LAST_MEASUREMENT: (
                point.timestamp.isoformat() if point is not None else None
            ),
            ATTR_ONLINE_STATUS: meter.online_status,
            ATTR_RSSI: meter.rssi,
        }


class AdvizeoGatewaySensor(
    CoordinatorEntity[AdvizeoDataUpdateCoordinator], SensorEntity
):
    """Representation of an Advizeo gateway diagnostic sensor."""

    _attr_has_entity_name = True
    entity_description: AdvizeoGatewaySensorDescription

    def __init__(
        self,
        coordinator: AdvizeoDataUpdateCoordinator,
        gateway_id: str,
        description: AdvizeoGatewaySensorDescription,
    ) -> None:
        """Initialize the gateway sensor."""
        super().__init__(coordinator)
        self._gateway_id = gateway_id
        self.entity_description = description

        data = coordinator.data
        gateway = data.gateways[gateway_id]
        self._attr_unique_id = (
            f"{data.account_id}_gateway_{gateway_id}_{description.key}"
        )
        self._attr_device_info = _gateway_device_info(data.account_id, gateway)

    @property
    def _gateway(self) -> AdvizeoGateway | None:
        return self.coordinator.data.gateways.get(self._gateway_id)

    @property
    def available(self) -> bool:
        """Return True if gateway is present in coordinator data."""
        return super().available and self._gateway is not None

    @property
    def native_value(self) -> float | datetime | None:
        """Return the diagnostic value from the gateway heartbeat."""
        gw = self._gateway
        if gw is None:
            return None
        return self.entity_description.value_fn(gw)
