"""The Ride with GPS integration.

Connects Home Assistant to Ride with GPS and turns your ride history into
sensors: account totals plus detailed stats for your 10 most recent rides.

How it fits together:
    - All API calls go through the aioridewithgps library from PyPI.
    - Requests are authenticated with an API key plus a per-user auth token.
    - A DataUpdateCoordinator polls every 30 minutes. The first poll loads
      every trip and route; later polls ask the sync endpoint what changed.
    - The sensor platform reads everything from the coordinator.
    - views.py serves recent rides and GPS tracks to ride map dashboards,
      through Home Assistant's API, so they need a login.
"""

from __future__ import annotations

from aioridewithgps import RideWithGPSClient

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import CONF_API_KEY, CONF_AUTH_TOKEN
from .coordinator import RideWithGPSCoordinator
from .views import async_register_views

# This integration only provides sensors.
PLATFORMS: list[Platform] = [Platform.SENSOR]

# A config entry whose runtime_data holds this integration's coordinator.
type RideWithGPSConfigEntry = ConfigEntry[RideWithGPSCoordinator]


async def async_setup_entry(hass: HomeAssistant, entry: RideWithGPSConfigEntry) -> bool:
    """Set up Ride with GPS from a config entry.

    Builds the API client, runs the first data load, and hands the entry on
    to the sensor platform. If the first load fails, the coordinator raises
    ConfigEntryAuthFailed (HA starts the reauth flow) or ConfigEntryNotReady
    (HA retries setup later), so no sensors are created from bad data.
    """
    # Home Assistant's shared aiohttp session handles pooling and cleanup.
    client = RideWithGPSClient(
        async_get_clientsession(hass),
        api_key=entry.data[CONF_API_KEY],
        auth_token=entry.data[CONF_AUTH_TOKEN],
    )

    coordinator = RideWithGPSCoordinator(hass, client, entry)
    await coordinator.async_config_entry_first_refresh()

    # Sensors read the coordinator from here.
    entry.runtime_data = coordinator

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    # The logged-in ride map API (see views.py).
    async_register_views(hass)
    return True


async def async_unload_entry(
    hass: HomeAssistant, entry: RideWithGPSConfigEntry
) -> bool:
    """Unload a config entry.

    Removes the sensors. The coordinator and client live in runtime_data,
    which Home Assistant drops, so there is nothing else to close.
    """
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
