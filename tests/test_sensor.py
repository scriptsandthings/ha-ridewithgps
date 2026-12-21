"""Tests for the Ride with GPS sensors and the data coordinator."""

from __future__ import annotations

from dataclasses import replace
from unittest.mock import AsyncMock

from aioridewithgps import AuthenticationError, RideWithGPSError, SyncItem, SyncResult
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.ridewithgps.const import CONF_SHOW_LOCATION, MAX_RECENT_RIDES
from custom_components.ridewithgps.sensor import PRIVATE_ATTRIBUTES
from homeassistant.config_entries import SOURCE_REAUTH
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er

from .conftest import MOCK_ROUTE, MOCK_TRIP, make_trip

# Entity IDs follow "<device name> <entity name>".
TOTAL_RIDES = "sensor.ride_with_gps_total_rides"
TOTAL_ROUTES = "sensor.ride_with_gps_total_routes"
TOTAL_DISTANCE = "sensor.ride_with_gps_total_distance"
RIDE_1_NAME = "sensor.recent_ride_1_name"
RIDE_1_DATE = "sensor.recent_ride_1_date"
RIDE_2_NAME = "sensor.recent_ride_2_name"
RIDE_2_ACTIVITY = "sensor.recent_ride_2_activity_type"
RIDE_2_AVG_HR = "sensor.recent_ride_2_average_heart_rate"
RIDE_3_NAME = "sensor.recent_ride_3_name"


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """Add the entry and wait for its sensors."""
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def _poll(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """Run one coordinator poll and wait for the states to update."""
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()


def _sync(*items: tuple[str, int, str]) -> SyncResult:
    """Build a sync result from (item_type, item_id, action) tuples."""
    return SyncResult(
        items=[
            SyncItem(
                item_type=t,
                item_id=i,
                item_user_id=12345,
                action=a,
                datetime="2026-06-16T00:00:00Z",
            )
            for t, i, a in items
        ],
        rwgps_datetime="2026-06-17T00:00:00Z",
    )


async def test_entities_created(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
) -> None:
    """5 account sensors plus 15 per ride slot, with stable unique IDs."""
    await _setup(hass, mock_config_entry)

    entries = er.async_entries_for_config_entry(
        entity_registry, mock_config_entry.entry_id
    )
    assert len(entries) == 5 + 15 * MAX_RECENT_RIDES

    entry_id = mock_config_entry.entry_id
    assert entity_registry.async_get(TOTAL_RIDES).unique_id == f"{entry_id}_trip_count"
    assert entity_registry.async_get(RIDE_1_NAME).unique_id == f"{entry_id}_ride_0_name"


async def test_account_and_ride_values(
    hass: HomeAssistant, mock_client: AsyncMock, mock_config_entry: MockConfigEntry
) -> None:
    """Totals add up every ride, and the newest ride is in slot 1."""
    mock_config_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(
        mock_config_entry, options={CONF_SHOW_LOCATION: True}
    )
    assert await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()

    assert hass.states.get(TOTAL_RIDES).state == "2"
    assert hass.states.get(TOTAL_ROUTES).state == "1"
    assert float(hass.states.get(TOTAL_DISTANCE).state) == pytest.approx(64.4, 0.01)

    # Slot 1 is the ride with the later start time.
    ride_1 = hass.states.get(RIDE_1_NAME)
    assert ride_1.state == "Ride 1001"
    assert ride_1.attributes["trip_id"] == 1001
    assert ride_1.attributes["embed_url"].endswith("id=1001&sampleGraph=true")
    assert hass.states.get(RIDE_1_DATE).state == "2026-06-15T12:00:00+00:00"

    # Slot 2 has no start time, an unknown activity type, no heart rate,
    # and a private link whose code is passed on to the map embed.
    ride_2 = hass.states.get(RIDE_2_NAME)
    assert ride_2.state == "Ride 1000"
    assert ride_2.attributes["embed_url"].endswith("&privacyCode=abc")
    assert hass.states.get(RIDE_2_ACTIVITY).state == "Cycling"
    assert hass.states.get(RIDE_2_AVG_HR).state == "unknown"

    # Location and link attributes are kept out of the recorder.
    assert ride_1.attributes.keys() >= PRIVATE_ATTRIBUTES
    entity = hass.data["entity_components"]["sensor"].get_entity(RIDE_1_NAME)
    assert entity._unrecorded_attributes >= PRIVATE_ATTRIBUTES

    # Only the name sensor carries attributes.
    assert "trip_id" not in hass.states.get(RIDE_1_DATE).attributes

    # Slots without a ride are unavailable.
    assert hass.states.get(RIDE_3_NAME).state == STATE_UNAVAILABLE


async def test_locations_off_by_default(
    hass: HomeAssistant, mock_client: AsyncMock, mock_config_entry: MockConfigEntry
) -> None:
    """Without the option, no coordinates or links are on the name sensor."""
    await _setup(hass, mock_config_entry)

    attributes = hass.states.get(RIDE_1_NAME).attributes
    assert attributes["trip_id"] == 1001
    assert "locality" in attributes
    assert not attributes.keys() & PRIVATE_ATTRIBUTES


async def test_incremental_sync(
    hass: HomeAssistant, mock_client: AsyncMock, mock_config_entry: MockConfigEntry
) -> None:
    """Later polls apply created, updated and deleted trips and routes."""
    await _setup(hass, mock_config_entry)

    new_trip = make_trip(1002, "2026-06-16T08:00:00-04:00", name="Evening Ride")
    renamed = make_trip(1001, MOCK_TRIP.departed_at, name="Renamed Ride")
    mock_client.get_trip.side_effect = lambda trip_id: {
        1002: new_trip,
        1001: renamed,
    }[trip_id]
    mock_client.get_all_routes.return_value = [MOCK_ROUTE, replace(MOCK_ROUTE, id=2002)]
    mock_client.get_sync.return_value = _sync(
        ("trip", 1002, "created"),
        ("trip", 1001, "updated"),
        ("trip", 1000, "deleted"),
        ("trip", 1001, "added"),  # Collection change: ignored.
        ("route", 2002, "created"),
    )
    await _poll(hass, mock_config_entry)

    assert hass.states.get(TOTAL_RIDES).state == "2"
    assert hass.states.get(TOTAL_ROUTES).state == "2"
    assert hass.states.get(RIDE_1_NAME).state == "Evening Ride"
    assert hass.states.get(RIDE_2_NAME).state == "Renamed Ride"
    # The next sync starts from this sync's server time.
    mock_client.get_sync.return_value = _sync(("route", 2002, "deleted"))
    await _poll(hass, mock_config_entry)
    assert mock_client.get_sync.await_args.args == ("2026-06-17T00:00:00Z",)
    assert hass.states.get(TOTAL_ROUTES).state == "1"


async def test_changed_trip_fetch_fails(
    hass: HomeAssistant, mock_client: AsyncMock, mock_config_entry: MockConfigEntry
) -> None:
    """If a changed trip can't be fetched, the old copy is kept."""
    await _setup(hass, mock_config_entry)

    mock_client.get_trip.side_effect = RideWithGPSError("gone")
    mock_client.get_sync.return_value = _sync(("trip", 1001, "updated"))
    await _poll(hass, mock_config_entry)

    assert hass.states.get(RIDE_1_NAME).state == "Ride 1001"
    assert hass.states.get(TOTAL_RIDES).state == "2"


async def test_sync_edge_cases(
    hass: HomeAssistant, mock_client: AsyncMock, mock_config_entry: MockConfigEntry
) -> None:
    """Unknown changes are ignored and a missing server time keeps the old one."""
    await _setup(hass, mock_config_entry)

    result = _sync(
        ("collection", 1, "created"),  # Not a trip or route: ignored.
        ("route", 2001, "added"),  # Collection change: ignored.
    )
    mock_client.get_sync.return_value = replace(result, rwgps_datetime=None)
    await _poll(hass, mock_config_entry)
    assert hass.states.get(TOTAL_ROUTES).state == "1"
    mock_client.get_all_routes.assert_awaited_once()

    # Without a new server time, the next sync starts from the old one.
    await _poll(hass, mock_config_entry)
    assert mock_client.get_sync.await_args.args == ("2026-06-16T00:00:00Z",)


async def test_no_sync_baseline(
    hass: HomeAssistant, mock_client: AsyncMock, mock_config_entry: MockConfigEntry
) -> None:
    """With no server time from the first load, later polls skip the sync."""
    mock_client.get_sync.return_value = SyncResult(items=[], rwgps_datetime=None)
    await _setup(hass, mock_config_entry)

    await _poll(hass, mock_config_entry)
    mock_client.get_sync.assert_awaited_once()
    assert hass.states.get(TOTAL_RIDES).state == "2"


async def test_empty_slot_has_no_value(
    hass: HomeAssistant, mock_client: AsyncMock, mock_config_entry: MockConfigEntry
) -> None:
    """A sensor for an empty slot reports no value and no attributes."""
    await _setup(hass, mock_config_entry)

    entity = hass.data["entity_components"]["sensor"].get_entity(RIDE_3_NAME)
    assert entity.native_value is None
    assert entity.extra_state_attributes is None


async def test_poll_failure_and_recovery(
    hass: HomeAssistant, mock_client: AsyncMock, mock_config_entry: MockConfigEntry
) -> None:
    """Sensors go unavailable during an outage and come back afterwards."""
    await _setup(hass, mock_config_entry)

    mock_client.get_user.side_effect = RideWithGPSError("down")
    await _poll(hass, mock_config_entry)
    assert hass.states.get(TOTAL_RIDES).state == STATE_UNAVAILABLE
    assert hass.states.get(RIDE_1_NAME).state == STATE_UNAVAILABLE

    mock_client.get_user.side_effect = None
    await _poll(hass, mock_config_entry)
    assert hass.states.get(TOTAL_RIDES).state == "2"


async def test_poll_auth_failure_starts_reauth(
    hass: HomeAssistant, mock_client: AsyncMock, mock_config_entry: MockConfigEntry
) -> None:
    """A token rejected during a poll starts the reauthentication flow."""
    await _setup(hass, mock_config_entry)

    mock_client.get_user.side_effect = AuthenticationError("revoked")
    await _poll(hass, mock_config_entry)

    flows = hass.config_entries.flow.async_progress()
    assert any(f["context"]["source"] == SOURCE_REAUTH for f in flows)


async def test_ride_devices_link_to_account_device(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
) -> None:
    """Every ride device hangs under the account device."""
    await _setup(hass, mock_config_entry)

    devices = dr.async_entries_for_config_entry(
        device_registry, mock_config_entry.entry_id
    )
    account = next(d for d in devices if d.name == "Ride with GPS")
    rides = [d for d in devices if d.name.startswith("Recent ride")]
    assert len(rides) == MAX_RECENT_RIDES
    assert all(d.via_device_id == account.id for d in rides)
