"""Tests for the logged-in ride map API."""

from __future__ import annotations

from http import HTTPStatus
from unittest.mock import AsyncMock

from aioridewithgps import RideWithGPSError
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.typing import ClientSessionGenerator

from custom_components.ridewithgps.views import async_register_views
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component

TRACK = [[0.5, -30.5], [0.6, -30.4]]


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """Start the HTTP server and the integration."""
    assert await async_setup_component(hass, "http", {})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def test_requires_login(
    hass: HomeAssistant,
    hass_client_no_auth: ClientSessionGenerator,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Without a Home Assistant login, nothing is served."""
    await _setup(hass, mock_config_entry)
    client = await hass_client_no_auth()

    for url in ("/api/ridewithgps/rides", "/api/ridewithgps/rides/0/track"):
        resp = await client.get(url)
        assert resp.status == HTTPStatus.UNAUTHORIZED
    mock_client.get_trip_track_points.assert_not_called()


async def test_rides(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
) -> None:
    """The recent rides come back newest first."""
    await _setup(hass, mock_config_entry)
    client = await hass_client()

    resp = await client.get("/api/ridewithgps/rides")
    assert resp.status == HTTPStatus.OK
    rides = await resp.json()
    assert [r["trip_id"] for r in rides] == [1001, 1000]
    assert rides[0]["index"] == 0
    assert rides[0]["start_lat"] == 0.5

    # Choosing the account explicitly works too.
    resp = await client.get(
        f"/api/ridewithgps/rides?entry_id={mock_config_entry.entry_id}"
    )
    assert resp.status == HTTPStatus.OK


async def test_unloaded_account_skipped(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
) -> None:
    """An account that isn't loaded is passed over for one that is."""
    unloaded = MockConfigEntry(domain=mock_config_entry.domain, unique_id="999")
    unloaded.add_to_hass(hass)
    await _setup(hass, mock_config_entry)
    assert unloaded.state is not ConfigEntryState.LOADED
    client = await hass_client()

    resp = await client.get("/api/ridewithgps/rides")
    assert resp.status == HTTPStatus.OK
    assert len(await resp.json()) == 2
    resp = await client.get(f"/api/ridewithgps/rides?entry_id={unloaded.entry_id}")
    assert resp.status == HTTPStatus.NOT_FOUND


async def test_track_is_fetched_once(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
) -> None:
    """A track is fetched on first use and then served from memory."""
    mock_client.get_trip_track_points.return_value = TRACK
    await _setup(hass, mock_config_entry)
    client = await hass_client()

    for _ in range(2):
        resp = await client.get("/api/ridewithgps/rides/0/track")
        assert resp.status == HTTPStatus.OK
        assert await resp.json() == TRACK
    mock_client.get_trip_track_points.assert_awaited_once_with(1001)


async def test_track_errors(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Bad slots, unknown accounts and API failures get clear statuses."""
    mock_client.get_trip_track_points.side_effect = RideWithGPSError("down")
    await _setup(hass, mock_config_entry)
    client = await hass_client()

    # Out of range, not a number, a superscript and an Arabic-Indic digit
    # (both pass str.isdigit()), a negative number, and a huge number.
    for slot in ("9", "x", "%C2%B2", "%D9%A1", "-1", "9" * 5000):
        resp = await client.get(f"/api/ridewithgps/rides/{slot}/track")
        assert resp.status == HTTPStatus.NOT_FOUND, slot
    for url in (
        "/api/ridewithgps/rides?entry_id=nope",
        "/api/ridewithgps/rides/0/track?entry_id=nope",
    ):
        assert (await client.get(url)).status == HTTPStatus.NOT_FOUND
    resp = await client.get("/api/ridewithgps/rides/0/track")
    assert resp.status == HTTPStatus.BAD_GATEWAY


async def test_cached_track_dropped_when_ride_changes(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
) -> None:
    """An edited ride's track is fetched again."""
    from .test_sensor import _poll, _sync

    mock_client.get_trip_track_points.return_value = TRACK
    await _setup(hass, mock_config_entry)
    client = await hass_client()
    await client.get("/api/ridewithgps/rides/0/track")

    mock_client.get_sync.return_value = _sync(("trip", 1001, "updated"))
    await _poll(hass, mock_config_entry)
    await client.get("/api/ridewithgps/rides/0/track")
    assert mock_client.get_trip_track_points.await_count == 2


async def test_register_views_once(
    hass: HomeAssistant, mock_client: AsyncMock, mock_config_entry: MockConfigEntry
) -> None:
    """Registering again, as a second account would, is a no-op."""
    await _setup(hass, mock_config_entry)
    async_register_views(hass)
