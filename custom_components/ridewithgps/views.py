"""Authenticated HTTP API for ride maps.

Dashboards that draw ride maps, like an iframe card with a Leaflet page,
need the recent rides and their GPS tracks. This module serves them from
Home Assistant's own API, so every request needs a valid Home Assistant
login, unlike files in /config/www, which anyone can download from /local/.

Endpoints, both GET, both returning JSON:

    /api/ridewithgps/rides
        The recent rides, newest first, with their stats and start and end
        coordinates.

    /api/ridewithgps/rides/{index}/track
        The GPS track of the ride in slot {index} (0 is the newest), as a
        list of [latitude, longitude] pairs.

With more than one Ride with GPS account, add ?entry_id=<config entry ID>
to choose one. Without it, the first loaded account is used.
"""

from __future__ import annotations

from http import HTTPStatus
from typing import Any

from aiohttp import web
from aioridewithgps import RideWithGPSError, TripSummary

from homeassistant.components.http import KEY_HASS, HomeAssistantView
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant

from .const import DOMAIN
from .coordinator import RideWithGPSCoordinator


def _ride_summary(index: int, trip: TripSummary) -> dict[str, Any]:
    """Return what a ride map shows about one ride."""
    return {
        "index": index,
        "trip_id": trip.id,
        "name": trip.name,
        "date": trip.departed_at or trip.created_at,
        "distance": trip.distance,
        "duration": trip.duration,
        "moving_time": trip.moving_time,
        "elevation_gain": trip.elevation_gain,
        "elevation_loss": trip.elevation_loss,
        "activity_type": trip.activity_type,
        "avg_speed": trip.avg_speed,
        "max_speed": trip.max_speed,
        "avg_hr": trip.avg_hr,
        "max_hr": trip.max_hr,
        "avg_cad": trip.avg_cad,
        "avg_watts": trip.avg_watts,
        "max_watts": trip.max_watts,
        "calories": trip.calories,
        "locality": trip.locality,
        "administrative_area": trip.administrative_area,
        "start_lat": trip.first_lat,
        "start_lng": trip.first_lng,
        "end_lat": trip.last_lat,
        "end_lng": trip.last_lng,
    }


class _RideWithGPSView(HomeAssistantView):
    """Shared lookup for the views. Requests must be logged in."""

    requires_auth = True

    def _coordinator(
        self, hass: HomeAssistant, request: web.Request
    ) -> RideWithGPSCoordinator | None:
        """Return the coordinator of the requested, or first loaded, account."""
        wanted = request.query.get("entry_id")
        for entry in hass.config_entries.async_entries(DOMAIN):
            if entry.state is not ConfigEntryState.LOADED:
                continue
            if wanted is None or entry.entry_id == wanted:
                coordinator: RideWithGPSCoordinator = entry.runtime_data
                return coordinator
        return None


class RideWithGPSRidesView(_RideWithGPSView):
    """GET /api/ridewithgps/rides: the recent rides."""

    url = "/api/ridewithgps/rides"
    name = "api:ridewithgps:rides"

    async def get(self, request: web.Request) -> web.Response:
        """Return the recent rides as a JSON list."""
        hass = request.app[KEY_HASS]
        if (coordinator := self._coordinator(hass, request)) is None:
            return self.json_message("No Ride with GPS account", HTTPStatus.NOT_FOUND)
        return self.json(
            [
                _ride_summary(i, trip)
                for i, trip in enumerate(coordinator.data.recent_trips)
            ]
        )


class RideWithGPSTrackView(_RideWithGPSView):
    """GET /api/ridewithgps/rides/{index}/track: one ride's GPS track."""

    url = "/api/ridewithgps/rides/{index}/track"
    name = "api:ridewithgps:track"

    async def get(self, request: web.Request, index: str) -> web.Response:
        """Return the track of the ride in slot `index`."""
        hass = request.app[KEY_HASS]
        if (coordinator := self._coordinator(hass, request)) is None:
            return self.json_message("No Ride with GPS account", HTTPStatus.NOT_FOUND)

        trips = coordinator.data.recent_trips
        # isascii() as well, because isdecimal() alone also accepts digits from
        # other scripts. A slot is at most 2 digits, so the length check also
        # keeps int() away from huge input.
        if not (index.isascii() and index.isdecimal() and len(index) <= 3):
            return self.json_message("No ride in that slot", HTTPStatus.NOT_FOUND)
        slot = int(index)
        if slot >= len(trips):
            return self.json_message("No ride in that slot", HTTPStatus.NOT_FOUND)

        try:
            points = await coordinator.async_get_track(trips[slot].id)
        except RideWithGPSError:
            return self.json_message(
                "Could not fetch the track from Ride with GPS", HTTPStatus.BAD_GATEWAY
            )
        return self.json(points)


def async_register_views(hass: HomeAssistant) -> None:
    """Register the views. Safe to call more than once."""
    if hass.data.get(f"{DOMAIN}_views"):
        return
    hass.http.register_view(RideWithGPSRidesView())
    hass.http.register_view(RideWithGPSTrackView())
    hass.data[f"{DOMAIN}_views"] = True
