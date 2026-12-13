"""Config flow for Advizeo Infra."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import AdvizeoApiClient, AdvizeoAuthError, AdvizeoConnectionError
from .const import (
    CONF_ACCOUNT_ID,
    CONF_IMPORT_HISTORY,
    CONF_SCAN_INTERVAL,
    CONF_SMART_POLLING,
    DEFAULT_SCAN_INTERVAL_HOURS,
    DEFAULT_SMART_POLLING,
    DOMAIN,
    MAX_SCAN_INTERVAL_HOURS,
    MIN_SCAN_INTERVAL_HOURS,
)


def _build_user_schema(defaults: dict[str, Any] | None = None) -> vol.Schema:
    defaults = defaults or {}
    return vol.Schema(
        {
            vol.Required(CONF_EMAIL, default=defaults.get(CONF_EMAIL, "")): str,
            vol.Required(CONF_PASSWORD): str,
            vol.Optional(
                CONF_ACCOUNT_ID, default=defaults.get(CONF_ACCOUNT_ID, "")
            ): str,
            vol.Optional(
                CONF_SMART_POLLING,
                default=defaults.get(CONF_SMART_POLLING, DEFAULT_SMART_POLLING),
            ): bool,
            vol.Optional(
                CONF_SCAN_INTERVAL,
                default=defaults.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL_HOURS),
            ): vol.All(
                vol.Coerce(int),
                vol.Range(min=MIN_SCAN_INTERVAL_HOURS, max=MAX_SCAN_INTERVAL_HOURS),
            ),
            vol.Optional(
                CONF_IMPORT_HISTORY,
                default=defaults.get(CONF_IMPORT_HISTORY, True),
            ): bool,
        }
    )


class AdvizeoConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Advizeo Infra."""

    VERSION = 1

    async def _async_validate_credentials(
        self,
        email: str,
        password: str,
        account_id: str | None,
    ) -> tuple[str, dict[str, str]]:
        """Validate credentials against the Advizeo portal and return (account_id, errors)."""
        errors: dict[str, str] = {}
        session = async_get_clientsession(self.hass)
        client = AdvizeoApiClient(
            session=session,
            email=email,
            password=password,
            account_id=account_id or None,
        )
        try:
            _, resolved_account = await client.async_login()
            return resolved_account, errors
        except AdvizeoAuthError:
            errors["base"] = "invalid_auth"
        except AdvizeoConnectionError:
            errors["base"] = "cannot_connect"
        except Exception:  # noqa: BLE001
            errors["base"] = "unknown"
        return "", errors

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the initial step."""
        errors: dict[str, str] = {}

        if user_input is not None:
            email = user_input[CONF_EMAIL].strip()
            password = user_input[CONF_PASSWORD]
            raw_account = user_input.get(CONF_ACCOUNT_ID, "").strip()

            resolved_account, errors = await self._async_validate_credentials(
                email=email,
                password=password,
                account_id=raw_account or None,
            )

            if not errors:
                unique_id = f"{email.lower()}_{resolved_account}"
                await self.async_set_unique_id(unique_id)
                self._abort_if_unique_id_configured()

                data = {
                    CONF_EMAIL: email,
                    CONF_PASSWORD: password,
                    CONF_ACCOUNT_ID: resolved_account,
                }
                options = {
                    CONF_SMART_POLLING: user_input.get(
                        CONF_SMART_POLLING, DEFAULT_SMART_POLLING
                    ),
                    CONF_SCAN_INTERVAL: user_input.get(
                        CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL_HOURS
                    ),
                    CONF_IMPORT_HISTORY: user_input.get(CONF_IMPORT_HISTORY, True),
                }
                return self.async_create_entry(
                    title=f"Advizeo ({resolved_account})",
                    data=data,
                    options=options,
                )

        return self.async_show_form(
            step_id="user",
            data_schema=_build_user_schema(user_input),
            errors=errors,
        )

    async def async_step_reauth(
        self, entry_data: dict[str, Any]
    ) -> ConfigFlowResult:
        """Handle re-authentication when credentials expire or fail."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm new password for an existing Advizeo entry."""
        errors: dict[str, str] = {}
        reauth_entry = self.hass.config_entries.async_get_entry(
            self.context["entry_id"]
        )
        assert reauth_entry is not None

        if user_input is not None:
            email = reauth_entry.data[CONF_EMAIL]
            account_id = reauth_entry.data.get(CONF_ACCOUNT_ID)
            password = user_input[CONF_PASSWORD]

            _, errors = await self._async_validate_credentials(
                email=email,
                password=password,
                account_id=account_id,
            )
            if not errors:
                self.hass.config_entries.async_update_entry(
                    reauth_entry,
                    data={**reauth_entry.data, CONF_PASSWORD: password},
                )
                await self.hass.config_entries.async_reload(reauth_entry.entry_id)
                return self.async_abort(reason="reauth_successful")

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema({vol.Required(CONF_PASSWORD): str}),
            description_placeholders={"email": reauth_entry.data[CONF_EMAIL]},
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Return the options flow handler."""
        return AdvizeoOptionsFlow()


class AdvizeoOptionsFlow(OptionsFlow):
    """Handle Advizeo Infra options."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Manage the options."""
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)

        current_smart = self.config_entry.options.get(
            CONF_SMART_POLLING,
            self.config_entry.data.get(CONF_SMART_POLLING, DEFAULT_SMART_POLLING),
        )
        current_interval = self.config_entry.options.get(
            CONF_SCAN_INTERVAL,
            self.config_entry.data.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL_HOURS),
        )
        current_import = self.config_entry.options.get(CONF_IMPORT_HISTORY, True)

        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Optional(
                        CONF_SMART_POLLING, default=current_smart
                    ): bool,
                    vol.Optional(
                        CONF_SCAN_INTERVAL, default=current_interval
                    ): vol.All(
                        vol.Coerce(int),
                        vol.Range(
                            min=MIN_SCAN_INTERVAL_HOURS,
                            max=MAX_SCAN_INTERVAL_HOURS,
                        ),
                    ),
                    vol.Optional(
                        CONF_IMPORT_HISTORY, default=current_import
                    ): bool,
                }
            ),
        )
