"""DataUpdateCoordinator for Advizeo Infra."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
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
    compute_next_poll_interval,
)
from .const import (
    CONF_SCAN_INTERVAL,
    CONF_SMART_POLLING,
    DEFAULT_RECENT_DAYS,
    DEFAULT_SCAN_INTERVAL_HOURS,
    DEFAULT_SMART_POLLING,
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
        self._fallback_hours = int(
            config_entry.options.get(
                CONF_SCAN_INTERVAL,
                config_entry.data.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL_HOURS),
            )
        )
        self._smart_polling = bool(
            config_entry.options.get(
                CONF_SMART_POLLING,
                config_entry.data.get(CONF_SMART_POLLING, DEFAULT_SMART_POLLING),
            )
        )
        super().__init__(
            hass,
            _LOGGER,
            config_entry=config_entry,
            name=DOMAIN,
            update_interval=timedelta(hours=self._fallback_hours),
        )

    async def _async_update_data(self) -> AdvizeoData:
        """Fetch latest data from Advizeo and adaptively schedule next refresh."""
        try:
            data = await self.api.async_fetch_all(recent_days=DEFAULT_RECENT_DAYS)
        except AdvizeoAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except AdvizeoConnectionError as err:
            raise UpdateFailed(str(err)) from err

        next_interval = compute_next_poll_interval(
            data.gateways.values(),
            datetime.now(timezone.utc),
            fallback_hours=self._fallback_hours,
            smart_polling=self._smart_polling,
        )
        self.update_interval = next_interval
        _LOGGER.debug(
            "Next Advizeo poll scheduled in %s (smart_polling=%s)",
            next_interval,
            self._smart_polling,
        )
        return data
