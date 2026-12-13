"""DataUpdateCoordinator for Advizeo Infra."""

from __future__ import annotations

from datetime import timedelta
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import (
    AdvizeoApiClient,
    AdvizeoAuthError,
    AdvizeoConnectionError,
    AdvizeoData,
)
from .const import (
    CONF_SCAN_INTERVAL,
    DEFAULT_RECENT_DAYS,
    DEFAULT_SCAN_INTERVAL_HOURS,
    DOMAIN,
)

_LOGGER = logging.getLogger(__name__)


class AdvizeoDataUpdateCoordinator(DataUpdateCoordinator[AdvizeoData]):
    """Coordinate fetching active Advizeo meters and gateways."""

    config_entry: ConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        config_entry: ConfigEntry,
        api: AdvizeoApiClient,
    ) -> None:
        """Initialize the coordinator."""
        self.api = api
        scan_hours = int(
            config_entry.options.get(
                CONF_SCAN_INTERVAL,
                config_entry.data.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL_HOURS),
            )
        )
        super().__init__(
            hass,
            _LOGGER,
            config_entry=config_entry,
            name=DOMAIN,
            update_interval=timedelta(hours=scan_hours),
        )

    async def _async_update_data(self) -> AdvizeoData:
        """Fetch latest data from Advizeo."""
        try:
            return await self.api.async_fetch_all(recent_days=DEFAULT_RECENT_DAYS)
        except AdvizeoAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except AdvizeoConnectionError as err:
            raise UpdateFailed(str(err)) from err
