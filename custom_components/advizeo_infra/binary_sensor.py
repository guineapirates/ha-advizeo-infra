"""Binary sensor platform for Advizeo Infra."""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import AdvizeoConfigEntry
from .api import AdvizeoGateway
from .const import (
    ATTR_LAST_RESPONSE_AT,
    ATTR_LOST_FRAMES,
    ATTR_MIVD,
    ATTR_ONLINE_STATUS,
    ATTR_SAVED_FRAMES,
    ATTR_TRANSMITTED_FRAMES,
)
from .coordinator import AdvizeoDataUpdateCoordinator
from .sensor import _gateway_device_info


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AdvizeoConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Advizeo Infra binary sensors."""
    coordinator = entry.runtime_data
    entities = [
        AdvizeoGatewayConnectivitySensor(coordinator, gw_id)
        for gw_id in coordinator.data.gateways
    ]
    async_add_entities(entities)


class AdvizeoGatewayConnectivitySensor(
    CoordinatorEntity[AdvizeoDataUpdateCoordinator], BinarySensorEntity
):
    """Connectivity binary sensor for an Advizeo gateway."""

    _attr_has_entity_name = True
    _attr_translation_key = "gateway_connectivity"
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(
        self,
        coordinator: AdvizeoDataUpdateCoordinator,
        gateway_id: str,
    ) -> None:
        """Initialize the gateway connectivity binary sensor."""
        super().__init__(coordinator)
        self._gateway_id = gateway_id

        data = coordinator.data
        gateway = data.gateways[gateway_id]
        self._attr_unique_id = f"{data.account_id}_gateway_{gateway_id}_connectivity"
        self._attr_device_info = _gateway_device_info(data.account_id, gateway)

    @property
    def _gateway(self) -> AdvizeoGateway | None:
        return self.coordinator.data.gateways.get(self._gateway_id)

    @property
    def available(self) -> bool:
        """Return True if gateway is present in coordinator data."""
        return super().available and self._gateway is not None

    @property
    def is_on(self) -> bool | None:
        """Return True when gateway reports online."""
        gw = self._gateway
        return gw.online if gw is not None else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return diagnostic gateway frame and response attributes."""
        gw = self._gateway
        if gw is None:
            return {}
        return {
            ATTR_ONLINE_STATUS: gw.online_status,
            ATTR_LAST_RESPONSE_AT: (
                gw.last_response_at.isoformat()
                if gw.last_response_at is not None
                else None
            ),
            ATTR_LOST_FRAMES: gw.lost_frames,
            ATTR_TRANSMITTED_FRAMES: gw.transmitted_frames,
            ATTR_SAVED_FRAMES: gw.saved_frames,
            ATTR_MIVD: gw.mivd,
        }
