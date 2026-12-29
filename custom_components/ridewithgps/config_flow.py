"""Config flow for Ride with GPS.

Setup, from the Home Assistant UI:
1. The user enters a Ride with GPS API key, email and password.
2. The flow logs in to Ride with GPS to get an auth token.
3. Only the API key and the token are stored. The password is not.

Reauthentication: when the token stops working, Home Assistant asks for
the email and password again and stores the new token.

Options: whether each ride's coordinates and links go on its name sensor.
"""

from __future__ import annotations

from collections.abc import Mapping
import logging
from typing import Any

import aiohttp
from aioridewithgps import (
    AuthenticationError,
    AuthToken,
    RideWithGPSClient,
    RideWithGPSError,
)
import probatio

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    BooleanSelector,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .const import (
    CONF_API_KEY,
    CONF_AUTH_TOKEN,
    CONF_SHOW_LOCATION,
    DEFAULT_SHOW_LOCATION,
    DOMAIN,
)

_LOGGER = logging.getLogger(__name__)

# The login fields, shared by setup and reauthentication.
CREDENTIALS_SCHEMA = {
    probatio.Required(CONF_EMAIL): TextSelector(
        TextSelectorConfig(type=TextSelectorType.EMAIL, autocomplete="username")
    ),
    # Masked in the form, and offered to password managers.
    probatio.Required(CONF_PASSWORD): TextSelector(
        TextSelectorConfig(
            type=TextSelectorType.PASSWORD, autocomplete="current-password"
        )
    ),
}

STEP_USER_DATA_SCHEMA = probatio.Schema(
    {
        probatio.Required(CONF_API_KEY): TextSelector(
            TextSelectorConfig(type=TextSelectorType.PASSWORD)
        ),
        **CREDENTIALS_SCHEMA,
    }
)
STEP_REAUTH_DATA_SCHEMA = probatio.Schema(CREDENTIALS_SCHEMA)
OPTIONS_SCHEMA = probatio.Schema(
    {
        probatio.Required(
            CONF_SHOW_LOCATION, default=DEFAULT_SHOW_LOCATION
        ): BooleanSelector()
    }
)

# Linked from the setup form, where users create their API key.
API_CLIENTS_URL = "https://ridewithgps.com/api/api_clients"


class RideWithGPSConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle the setup and reauthentication of Ride with GPS."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> RideWithGPSOptionsFlow:
        """Return the options flow."""
        return RideWithGPSOptionsFlow()

    async def _authenticate(
        self, api_key: str, email: str, password: str
    ) -> tuple[AuthToken | None, dict[str, str]]:
        """Log in to Ride with GPS.

        Returns:
            The auth token and no errors, or None and the form error to show.
        """
        try:
            token = await RideWithGPSClient.authenticate(
                async_get_clientsession(self.hass), api_key, email, password
            )
        except AuthenticationError:
            # Wrong email or password, or an invalid API key.
            return None, {"base": "invalid_auth"}
        except aiohttp.ClientError, TimeoutError:
            # Ride with GPS couldn't be reached.
            return None, {"base": "cannot_connect"}
        except RideWithGPSError:
            _LOGGER.exception("Unexpected error from Ride with GPS")
            return None, {"base": "unknown"}
        return token, {}

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the API key and login, then create the entry."""
        errors: dict[str, str] = {}

        if user_input is not None:
            token, errors = await self._authenticate(
                user_input[CONF_API_KEY],
                user_input[CONF_EMAIL],
                user_input[CONF_PASSWORD],
            )
            if token is not None:
                # One entry per Ride with GPS account.
                await self.async_set_unique_id(str(token.user.id))
                self._abort_if_unique_id_configured()

                return self.async_create_entry(
                    # The account's name, or "Ride with GPS" if it has none.
                    title=token.user.name or token.user.display_name or "Ride with GPS",
                    data={
                        CONF_API_KEY: user_input[CONF_API_KEY],
                        CONF_AUTH_TOKEN: token.auth_token,
                    },
                )

        return self.async_show_form(
            step_id="user",
            # Keep what the user typed after an error, except the password.
            data_schema=self.add_suggested_values_to_schema(
                STEP_USER_DATA_SCHEMA,
                {k: v for k, v in (user_input or {}).items() if k != CONF_PASSWORD},
            ),
            errors=errors,
            description_placeholders={"api_clients_url": API_CLIENTS_URL},
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Start reauthentication after the token was rejected."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the login again and store the new token.

        The API key from the existing entry is reused.
        """
        errors: dict[str, str] = {}
        reauth_entry = self._get_reauth_entry()

        if user_input is not None:
            token, errors = await self._authenticate(
                reauth_entry.data[CONF_API_KEY],
                user_input[CONF_EMAIL],
                user_input[CONF_PASSWORD],
            )
            if token is not None:
                # Refuse a login for a different account than this entry's.
                await self.async_set_unique_id(str(token.user.id))
                self._abort_if_unique_id_mismatch(reason="wrong_account")

                return self.async_update_reload_and_abort(
                    reauth_entry, data_updates={CONF_AUTH_TOKEN: token.auth_token}
                )

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=STEP_REAUTH_DATA_SCHEMA,
            errors=errors,
        )


class RideWithGPSOptionsFlow(OptionsFlowWithReload):
    """Change the options. Saving reloads the entry, so sensors pick them up."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show the options form, filled in with the current values."""
        if user_input is not None:
            return self.async_create_entry(data=user_input)

        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(
                OPTIONS_SCHEMA, self.config_entry.options
            ),
        )
