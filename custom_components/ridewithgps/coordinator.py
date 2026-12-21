"""Data update coordinator for Ride with GPS.

The coordinator fetches data from Ride with GPS and shares it with every
sensor. It works in two phases:

1. Initial load: on the first poll it fetches every trip and route, across
   all pages. That gives complete totals and the most recent rides.

2. Incremental updates: after that, it asks the sync endpoint what changed
   since the last poll and applies only those changes, so it doesn't
   re-download the whole ride history every 30 minutes.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta
import logging

from aioridewithgps import (
    AuthenticationError,
    RideWithGPSClient,
    RideWithGPSError,
    RouteSummary,
    TripSummary,
    User,
)

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import DEFAULT_SCAN_INTERVAL, DOMAIN, MAX_RECENT_RIDES

_LOGGER = logging.getLogger(__name__)

# The sync endpoint returns no changes for a date in the future, only the
# server's current time. The initial load uses that time as its baseline.
FAR_FUTURE = "2099-01-01T00:00:00Z"


@dataclass
class RideWithGPSData:
    """Everything the sensors need, built after each poll."""

    user: User  # The account's profile
    trips: list[TripSummary]  # All trips, newest first
    routes: list[RouteSummary]  # All planned routes
    trip_count: int  # Number of recorded trips
    route_count: int  # Number of planned routes
    total_distance: float  # Sum of all trip distances, in meters
    total_elevation_gain: float  # Sum of all trip climbing, in meters
    total_moving_time: float  # Sum of all trip moving times, in seconds
    recent_trips: list[TripSummary] = field(default_factory=list)  # Newest N trips


class RideWithGPSCoordinator(DataUpdateCoordinator[RideWithGPSData]):
    """Fetch Ride with GPS data on a schedule and share it with the sensors.

    DataUpdateCoordinator does the scheduling, tells entities when new data
    arrives, marks them unavailable when a poll fails, and logs the outage
    once and the recovery once.
    """

    config_entry: ConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        client: RideWithGPSClient,
        config_entry: ConfigEntry,
    ) -> None:
        """Initialize the coordinator.

        Args:
            hass: The Home Assistant instance.
            client: An authenticated Ride with GPS client.
            config_entry: The config entry this coordinator belongs to.
        """
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=timedelta(seconds=DEFAULT_SCAN_INTERVAL),
            config_entry=config_entry,
        )
        self.client = client

        # State kept between polls.
        self._last_sync: str | None = None  # Server time of the last sync
        self._all_trips: list[TripSummary] = []  # Every trip seen so far
        self._all_routes: list[RouteSummary] = []  # Every route seen so far
        self._initial_load_done = False  # True once the full load succeeded
        # GPS tracks fetched for the ride map API, by trip ID. Only tracks
        # of the current recent rides are kept; see _build_data.
        self._tracks: dict[int, list[list[float]]] = {}

    async def _async_update_data(self) -> RideWithGPSData:
        """Fetch new data. DataUpdateCoordinator calls this on every poll.

        Raises:
            ConfigEntryAuthFailed: The token no longer works. Home Assistant
                starts the reauthentication flow.
            UpdateFailed: Ride with GPS couldn't be reached or returned an
                error. Sensors go unavailable until a later poll succeeds.
        """
        try:
            if not self._initial_load_done:
                return await self._initial_load()
            return await self._incremental_update()
        except AuthenticationError as err:
            raise ConfigEntryAuthFailed(
                "Ride with GPS rejected the auth token"
            ) from err
        except RideWithGPSError as err:
            raise UpdateFailed(
                f"Error communicating with Ride with GPS: {err}"
            ) from err

    async def _initial_load(self) -> RideWithGPSData:
        """Load every trip and route, and record the server time.

        This can take a few requests for a long ride history (200 trips per
        page), but it only happens once per Home Assistant start.
        """
        user = await self.client.get_user()
        self._all_trips = await self.client.get_all_trips()
        self._all_routes = await self.client.get_all_routes()

        # The baseline for the next incremental sync.
        sync_result = await self.client.get_sync(since=FAR_FUTURE, assets="trips")
        self._last_sync = sync_result.rwgps_datetime

        self._initial_load_done = True
        return self._build_data(user)

    async def _incremental_update(self) -> RideWithGPSData:
        """Apply only what changed since the last poll."""
        user = await self.client.get_user()

        if self._last_sync:
            sync_result = await self.client.get_sync(self._last_sync)

            for item in sync_result.items:
                if item.item_type == "trip":
                    await self._handle_trip_sync(item.item_id, item.action)
                elif item.item_type == "route":
                    await self._handle_route_sync(item.item_id, item.action)

            # Start the next sync from the server time of this one.
            if sync_result.rwgps_datetime:
                self._last_sync = sync_result.rwgps_datetime

        return self._build_data(user)

    async def _handle_trip_sync(self, trip_id: int, action: str) -> None:
        """Apply one trip change from the sync endpoint.

        Args:
            trip_id: The trip that changed.
            action: "created", "updated" or "deleted". Other actions, like
                "added" and "removed", are about collections and are ignored.
        """
        if action in ("created", "updated"):
            try:
                trip = await self.client.get_trip(trip_id)
            except RideWithGPSError:
                # Keep the old copy. The trip is fetched again the next time
                # it changes, and the next restart reloads everything.
                _LOGGER.debug("Could not fetch changed trip %s", trip_id)
                return
            # Replace any older copy of the trip, and its track.
            self._all_trips = [t for t in self._all_trips if t.id != trip_id]
            self._all_trips.append(trip)
            self._tracks.pop(trip_id, None)
        elif action == "deleted":
            self._all_trips = [t for t in self._all_trips if t.id != trip_id]
            self._tracks.pop(trip_id, None)

    async def _handle_route_sync(self, route_id: int, action: str) -> None:
        """Apply one route change from the sync endpoint.

        Routes change rarely and the list is short, so a created or updated
        route reloads the whole list instead of patching one entry.

        Args:
            route_id: The route that changed.
            action: "created", "updated" or "deleted".
        """
        if action in ("created", "updated"):
            self._all_routes = await self.client.get_all_routes()
        elif action == "deleted":
            self._all_routes = [r for r in self._all_routes if r.id != route_id]

    async def async_get_track(self, trip_id: int) -> list[list[float]]:
        """Return a ride's GPS track as [latitude, longitude] pairs.

        Fetched from Ride with GPS on first use, then served from memory.
        A finished ride's track doesn't change, except when the ride is
        edited, which the sync step handles by dropping the cached copy.

        Raises:
            RideWithGPSError: The track couldn't be fetched.
        """
        if (track := self._tracks.get(trip_id)) is None:
            track = await self.client.get_trip_track_points(trip_id)
            self._tracks[trip_id] = track
        return track

    def _build_data(self, user: User) -> RideWithGPSData:
        """Sort the trips, add up the totals and pick the recent rides."""
        # Newest first, by start time, or upload time when there's no start.
        sorted_trips = sorted(
            self._all_trips,
            key=lambda t: t.departed_at or t.created_at,
            reverse=True,
        )

        # Forget tracks of rides that left the recent list.
        recent = sorted_trips[:MAX_RECENT_RIDES]
        recent_ids = {t.id for t in recent}
        self._tracks = {k: v for k, v in self._tracks.items() if k in recent_ids}

        return RideWithGPSData(
            user=user,
            trips=sorted_trips,
            routes=self._all_routes,
            trip_count=len(self._all_trips),
            route_count=len(self._all_routes),
            total_distance=sum(t.distance for t in self._all_trips),
            total_elevation_gain=sum(t.elevation_gain for t in self._all_trips),
            total_moving_time=sum(t.moving_time for t in self._all_trips),
            recent_trips=recent,
        )
