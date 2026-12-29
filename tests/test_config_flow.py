"""Tests for the Ride with GPS config flow."""

from __future__ import annotations

from dataclasses import replace
from unittest.mock import AsyncMock

import aiohttp
from aioridewithgps import AuthenticationError, RideWithGPSError
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.ridewithgps.const import (
    CONF_API_KEY,
    CONF_AUTH_TOKEN,
    CONF_SHOW_LOCATION,
    DOMAIN,
)
from custom_components.ridewithgps.sensor import PRIVATE_ATTRIBUTES
from homeassistant.config_entries import SOURCE_USER
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from .conftest import API_KEY, AUTH_TOKEN, MOCK_AUTH_TOKEN, MOCK_USER, NEW_AUTH_TOKEN

REAUTH_INPUT = {CONF_EMAIL: "rider@example.com", CONF_PASSWORD: "test-password"}


async def test_user_flow_success(
    hass: HomeAssistant,
    mock_authenticate: AsyncMock,
    mock_user_input: dict[str, str],
) -> None:
    """A valid login creates an entry that stores the token, not the password."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    assert result["errors"] == {}
    assert "api_clients_url" in result["description_placeholders"]
    assert result["data_schema"].schema[CONF_API_KEY].config["type"] == "password"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], mock_user_input
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Test Rider"
    assert result["data"] == {CONF_API_KEY: API_KEY, CONF_AUTH_TOKEN: AUTH_TOKEN}
    assert result["result"].unique_id == "12345"


@pytest.mark.parametrize(
    ("user", "title"),
    [
        (replace(MOCK_USER, name="", display_name="Legacy Name"), "Legacy Name"),
        (replace(MOCK_USER, name="", display_name=""), "Ride with GPS"),
    ],
)
async def test_user_flow_title_fallbacks(
    hass: HomeAssistant,
    mock_authenticate: AsyncMock,
    mock_user_input: dict[str, str],
    user: object,
    title: str,
) -> None:
    """The entry title falls back when the account has no name."""
    mock_authenticate.return_value = replace(MOCK_AUTH_TOKEN, user=user)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], mock_user_input
    )
    assert result["title"] == title


@pytest.mark.parametrize(
    ("side_effect", "error"),
    [
        (AuthenticationError("bad login"), "invalid_auth"),
        (aiohttp.ClientError(), "cannot_connect"),
        (TimeoutError(), "cannot_connect"),
        (RideWithGPSError("boom"), "unknown"),
    ],
)
async def test_user_flow_errors_and_recovery(
    hass: HomeAssistant,
    mock_authenticate: AsyncMock,
    mock_user_input: dict[str, str],
    side_effect: Exception,
    error: str,
) -> None:
    """Each failure shows its error, and the flow still finishes afterwards."""
    mock_authenticate.side_effect = side_effect
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], mock_user_input
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": error}
    assert result["data_schema"].schema[CONF_API_KEY].config["type"] == "password"

    mock_authenticate.side_effect = None
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], mock_user_input
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_user_flow_already_configured(
    hass: HomeAssistant,
    mock_authenticate: AsyncMock,
    mock_user_input: dict[str, str],
    mock_config_entry: MockConfigEntry,
) -> None:
    """The same account can't be added twice."""
    mock_config_entry.add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], mock_user_input
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_reauth_flow_success(
    hass: HomeAssistant,
    mock_authenticate: AsyncMock,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Reauthentication stores the new token and keeps the API key."""
    mock_config_entry.add_to_hass(hass)
    mock_authenticate.return_value = replace(MOCK_AUTH_TOKEN, auth_token=NEW_AUTH_TOKEN)

    result = await mock_config_entry.start_reauth_flow(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reauth_confirm"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], REAUTH_INPUT
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert mock_config_entry.data == {
        CONF_API_KEY: API_KEY,
        CONF_AUTH_TOKEN: NEW_AUTH_TOKEN,
    }
    mock_authenticate.assert_awaited_with(
        mock_authenticate.await_args.args[0],
        API_KEY,
        "rider@example.com",
        "test-password",
    )


async def test_reauth_flow_error_then_success(
    hass: HomeAssistant,
    mock_authenticate: AsyncMock,
    mock_config_entry: MockConfigEntry,
) -> None:
    """A failed reauth shows an error and can be retried."""
    mock_config_entry.add_to_hass(hass)
    mock_authenticate.side_effect = AuthenticationError("bad login")

    result = await mock_config_entry.start_reauth_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], REAUTH_INPUT
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_auth"}

    mock_authenticate.side_effect = None
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], REAUTH_INPUT
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"


async def test_reauth_flow_wrong_account(
    hass: HomeAssistant,
    mock_authenticate: AsyncMock,
    mock_config_entry: MockConfigEntry,
) -> None:
    """A login for a different account is refused and nothing is changed."""
    mock_config_entry.add_to_hass(hass)
    mock_authenticate.return_value = replace(
        MOCK_AUTH_TOKEN, user=replace(MOCK_USER, id=99999), auth_token=NEW_AUTH_TOKEN
    )

    result = await mock_config_entry.start_reauth_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], REAUTH_INPUT
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "wrong_account"
    assert mock_config_entry.data[CONF_AUTH_TOKEN] == AUTH_TOKEN


async def test_options_flow(
    hass: HomeAssistant, mock_client: AsyncMock, mock_config_entry: MockConfigEntry
) -> None:
    """Turning on the location option reloads the entry and adds the attributes."""
    mock_config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    name_sensor = "sensor.recent_ride_1_name"
    assert not hass.states.get(name_sensor).attributes.keys() & PRIVATE_ATTRIBUTES

    result = await hass.config_entries.options.async_init(mock_config_entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "init"

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_SHOW_LOCATION: True}
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert mock_config_entry.options == {CONF_SHOW_LOCATION: True}
    assert hass.states.get(name_sensor).attributes.keys() >= PRIVATE_ATTRIBUTES
