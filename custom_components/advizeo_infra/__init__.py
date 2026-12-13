"""The Advizeo Infra integration."""

from __future__ import annotations

import logging

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD, Platform
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import AdvizeoApiClient
from .const import (
    ATTR_ENTRY_ID,
    ATTR_FORCE,
    CONF_ACCOUNT_ID,
    CONF_IMPORT_HISTORY,
    DOMAIN,
    SERVICE_IMPORT_HISTORY,
)
from .coordinator import AdvizeoDataUpdateCoordinator
from .statistics import async_import_history

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [Platform.SENSOR, Platform.BINARY_SENSOR]

type AdvizeoConfigEntry = ConfigEntry[AdvizeoDataUpdateCoordinator]

SERVICE_IMPORT_SCHEMA = vol.Schema(
    {
        vol.Optional(ATTR_ENTRY_ID): str,
        vol.Optional(ATTR_FORCE, default=False): bool,
    }
)


async def _async_update_listener(
    hass: HomeAssistant, entry: AdvizeoConfigEntry
) -> None:
    """Reload integration when options change."""
    await hass.config_entries.async_reload(entry.entry_id)


def _async_register_services(hass: HomeAssistant) -> None:
    """Register domain services if not already registered."""
    if hass.services.has_service(DOMAIN, SERVICE_IMPORT_HISTORY):
        return

    async def handle_import_history(call: ServiceCall) -> None:
        target_entry_id: str | None = call.data.get(ATTR_ENTRY_ID)
        force: bool = bool(call.data.get(ATTR_FORCE, False))

        entries = hass.config_entries.async_entries(DOMAIN)
        for cfg_entry in entries:
            if target_entry_id and cfg_entry.entry_id != target_entry_id:
                continue
            coordinator: AdvizeoDataUpdateCoordinator | None = getattr(
                cfg_entry, "runtime_data", None
            )
            if coordinator is None:
                continue
            await async_import_history(
                hass=hass,
                coordinator=coordinator,
                entry_id=cfg_entry.entry_id,
                force=force,
            )

    hass.services.async_register(
        DOMAIN,
        SERVICE_IMPORT_HISTORY,
        handle_import_history,
        schema=SERVICE_IMPORT_SCHEMA,
    )


async def async_setup_entry(
    hass: HomeAssistant, entry: AdvizeoConfigEntry
) -> bool:
    """Set up Advizeo Infra from a config entry."""
    session = async_get_clientsession(hass)
    api = AdvizeoApiClient(
        session=session,
        email=entry.data[CONF_EMAIL],
        password=entry.data[CONF_PASSWORD],
        account_id=entry.data.get(CONF_ACCOUNT_ID),
    )

    coordinator = AdvizeoDataUpdateCoordinator(hass, entry, api)
    await coordinator.async_config_entry_first_refresh()

    entry.runtime_data = coordinator
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    _async_register_services(hass)

    if entry.options.get(CONF_IMPORT_HISTORY, True):
        hass.async_create_task(
            async_import_history(
                hass=hass,
                coordinator=coordinator,
                entry_id=entry.entry_id,
                force=False,
            )
        )

    return True


async def async_unload_entry(
    hass: HomeAssistant, entry: AdvizeoConfigEntry
) -> bool:
    """Unload a config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        remaining = [
            e
            for e in hass.config_entries.async_entries(DOMAIN)
            if e.entry_id != entry.entry_id
        ]
        if not remaining and hass.services.has_service(DOMAIN, SERVICE_IMPORT_HISTORY):
            hass.services.async_remove(DOMAIN, SERVICE_IMPORT_HISTORY)
    return unload_ok
