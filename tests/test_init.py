"""Tests for setting up and unloading Ride with GPS."""

from __future__ import annotations

from unittest.mock import AsyncMock

from aioridewithgps import AuthenticationError, RideWithGPSError
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.config_entries import SOURCE_REAUTH, ConfigEntryState
from homeassistant.core import HomeAssistant


async def test_setup_and_unload(
    hass: HomeAssistant, mock_client: AsyncMock, mock_config_entry: MockConfigEntry
) -> None:
    """The entry loads, and unloads cleanly without a restart."""
    mock_config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    assert mock_config_entry.state is ConfigEntryState.LOADED

    assert await hass.config_entries.async_unload(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    assert mock_config_entry.state is ConfigEntryState.NOT_LOADED


@pytest.mark.parametrize(
    ("side_effect", "state"),
    [
        (RideWithGPSError("down"), ConfigEntryState.SETUP_RETRY),
        (AuthenticationError("revoked"), ConfigEntryState.SETUP_ERROR),
    ],
)
async def test_setup_failures(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    side_effect: Exception,
    state: ConfigEntryState,
) -> None:
    """An outage retries setup later; a revoked token asks to log in again."""
    mock_client.get_user.side_effect = side_effect
    mock_config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    assert mock_config_entry.state is state

    flows = hass.config_entries.flow.async_progress()
    reauth_started = any(f["context"]["source"] == SOURCE_REAUTH for f in flows)
    assert reauth_started is (state is ConfigEntryState.SETUP_ERROR)
