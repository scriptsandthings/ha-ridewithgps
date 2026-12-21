"""Sensor platform for Ride with GPS.

Two groups of sensors:

1. Account sensors, on the "Ride with GPS" device: total rides, total
   routes, total distance, total elevation gain and total moving time.

2. Ride sensors, on one "Recent ride N" device per slot for the 10 newest
   rides: name, date, activity type, distance, duration, moving time,
   elevation gain, speed, heart rate, cadence, power and calories.

Ride slots are positional: "Recent ride 1" is always the newest ride. Rides
older than slot 10 only count toward the account totals.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from urllib.parse import parse_qs, urlparse

from aioridewithgps import TripSummary

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    REVOLUTIONS_PER_MINUTE,
    UnitOfEnergy,
    UnitOfLength,
    UnitOfPower,
    UnitOfSpeed,
    UnitOfTime,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import RideWithGPSConfigEntry
from .const import CONF_SHOW_LOCATION, DEFAULT_SHOW_LOCATION, MAX_RECENT_RIDES
from .coordinator import RideWithGPSCoordinator, RideWithGPSData
from .entity import (
    RideWithGPSAccountEntity,
    RideWithGPSRideEntity,
    account_device_info,
)

# The coordinator does all the fetching, so entity updates never wait on
# each other.
PARALLEL_UPDATES = 0

# Heart rate unit. Home Assistant has no constant for it.
BEATS_PER_MINUTE = "bpm"

# Activity types that say nothing useful. Ride with GPS is a cycling app, so
# a ride without a recorded type is shown as cycling.
UNKNOWN_ACTIVITY_TYPES = (None, "unknown:generic")


@dataclass(frozen=True, kw_only=True)
class RideWithGPSAccountSensorDescription(SensorEntityDescription):
    """Describes an account sensor: one value computed from all rides."""

    value_fn: Callable[[RideWithGPSData], float | int | None]


@dataclass(frozen=True, kw_only=True)
class RideWithGPSRideSensorDescription(SensorEntityDescription):
    """Describes a ride sensor: one value taken from a single ride."""

    value_fn: Callable[[TripSummary], float | int | str | datetime | None]


def _ride_start(trip: TripSummary) -> datetime | None:
    """Return when the ride started, or when it was uploaded if unknown."""
    timestamp = trip.departed_at or trip.created_at
    return datetime.fromisoformat(timestamp) if timestamp else None


def _activity_type(trip: TripSummary) -> str:
    """Return the activity type, like "cycling:road", or "Cycling" if unset."""
    if trip.activity_type in UNKNOWN_ACTIVITY_TYPES:
        return "Cycling"
    return trip.activity_type  # type: ignore[return-value]


ACCOUNT_SENSORS: tuple[RideWithGPSAccountSensorDescription, ...] = (
    RideWithGPSAccountSensorDescription(
        key="trip_count",
        translation_key="trip_count",
        state_class=SensorStateClass.TOTAL_INCREASING,
        value_fn=lambda data: data.trip_count,
    ),
    RideWithGPSAccountSensorDescription(
        key="route_count",
        translation_key="route_count",
        state_class=SensorStateClass.TOTAL_INCREASING,
        value_fn=lambda data: data.route_count,
    ),
    RideWithGPSAccountSensorDescription(
        key="total_distance",
        translation_key="total_distance",
        native_unit_of_measurement=UnitOfLength.METERS,
        device_class=SensorDeviceClass.DISTANCE,
        state_class=SensorStateClass.TOTAL_INCREASING,
        suggested_unit_of_measurement=UnitOfLength.KILOMETERS,
        suggested_display_precision=1,
        value_fn=lambda data: data.total_distance,
    ),
    RideWithGPSAccountSensorDescription(
        key="total_elevation_gain",
        translation_key="total_elevation_gain",
        native_unit_of_measurement=UnitOfLength.METERS,
        device_class=SensorDeviceClass.DISTANCE,
        state_class=SensorStateClass.TOTAL_INCREASING,
        suggested_display_precision=0,
        value_fn=lambda data: data.total_elevation_gain,
    ),
    RideWithGPSAccountSensorDescription(
        key="total_moving_time",
        translation_key="total_moving_time",
        native_unit_of_measurement=UnitOfTime.SECONDS,
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.TOTAL_INCREASING,
        suggested_unit_of_measurement=UnitOfTime.HOURS,
        suggested_display_precision=1,
        value_fn=lambda data: data.total_moving_time,
    ),
)

# Created once for each of the MAX_RECENT_RIDES slots. Heart rate, cadence
# and power are empty for rides recorded without that sensor.
RIDE_SENSORS: tuple[RideWithGPSRideSensorDescription, ...] = (
    RideWithGPSRideSensorDescription(
        key="name",
        translation_key="ride_name",
        value_fn=lambda trip: trip.name,
    ),
    RideWithGPSRideSensorDescription(
        key="date",
        translation_key="ride_date",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=_ride_start,
    ),
    RideWithGPSRideSensorDescription(
        key="activity_type",
        translation_key="ride_activity_type",
        value_fn=_activity_type,
    ),
    RideWithGPSRideSensorDescription(
        key="distance",
        translation_key="ride_distance",
        native_unit_of_measurement=UnitOfLength.METERS,
        device_class=SensorDeviceClass.DISTANCE,
        suggested_unit_of_measurement=UnitOfLength.KILOMETERS,
        suggested_display_precision=1,
        value_fn=lambda trip: trip.distance,
    ),
    RideWithGPSRideSensorDescription(
        key="duration",
        translation_key="ride_duration",
        native_unit_of_measurement=UnitOfTime.SECONDS,
        device_class=SensorDeviceClass.DURATION,
        suggested_unit_of_measurement=UnitOfTime.MINUTES,
        suggested_display_precision=0,
        value_fn=lambda trip: trip.duration,
    ),
    RideWithGPSRideSensorDescription(
        key="moving_time",
        translation_key="ride_moving_time",
        native_unit_of_measurement=UnitOfTime.SECONDS,
        device_class=SensorDeviceClass.DURATION,
        suggested_unit_of_measurement=UnitOfTime.MINUTES,
        suggested_display_precision=0,
        value_fn=lambda trip: trip.moving_time,
    ),
    RideWithGPSRideSensorDescription(
        key="elevation_gain",
        translation_key="ride_elevation_gain",
        native_unit_of_measurement=UnitOfLength.METERS,
        device_class=SensorDeviceClass.DISTANCE,
        suggested_display_precision=0,
        value_fn=lambda trip: trip.elevation_gain,
    ),
    RideWithGPSRideSensorDescription(
        key="avg_speed",
        translation_key="ride_avg_speed",
        native_unit_of_measurement=UnitOfSpeed.KILOMETERS_PER_HOUR,
        device_class=SensorDeviceClass.SPEED,
        suggested_display_precision=1,
        value_fn=lambda trip: trip.avg_speed,
    ),
    RideWithGPSRideSensorDescription(
        key="max_speed",
        translation_key="ride_max_speed",
        native_unit_of_measurement=UnitOfSpeed.KILOMETERS_PER_HOUR,
        device_class=SensorDeviceClass.SPEED,
        suggested_display_precision=1,
        value_fn=lambda trip: trip.max_speed,
    ),
    RideWithGPSRideSensorDescription(
        key="avg_hr",
        translation_key="ride_avg_heart_rate",
        native_unit_of_measurement=BEATS_PER_MINUTE,
        suggested_display_precision=0,
        value_fn=lambda trip: trip.avg_hr,
    ),
    RideWithGPSRideSensorDescription(
        key="max_hr",
        translation_key="ride_max_heart_rate",
        native_unit_of_measurement=BEATS_PER_MINUTE,
        suggested_display_precision=0,
        value_fn=lambda trip: trip.max_hr,
    ),
    RideWithGPSRideSensorDescription(
        key="avg_cadence",
        translation_key="ride_avg_cadence",
        native_unit_of_measurement=REVOLUTIONS_PER_MINUTE,
        suggested_display_precision=0,
        value_fn=lambda trip: trip.avg_cad,
    ),
    RideWithGPSRideSensorDescription(
        key="avg_watts",
        translation_key="ride_avg_power",
        native_unit_of_measurement=UnitOfPower.WATT,
        device_class=SensorDeviceClass.POWER,
        suggested_display_precision=0,
        value_fn=lambda trip: trip.avg_watts,
    ),
    RideWithGPSRideSensorDescription(
        key="max_watts",
        translation_key="ride_max_power",
        native_unit_of_measurement=UnitOfPower.WATT,
        device_class=SensorDeviceClass.POWER,
        suggested_display_precision=0,
        value_fn=lambda trip: trip.max_watts,
    ),
    RideWithGPSRideSensorDescription(
        key="calories",
        translation_key="ride_calories",
        native_unit_of_measurement=UnitOfEnergy.KILO_CALORIE,
        device_class=SensorDeviceClass.ENERGY,
        suggested_display_precision=0,
        value_fn=lambda trip: trip.calories,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: RideWithGPSConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create the account sensors and the sensors for every ride slot."""
    coordinator = entry.runtime_data

    # Register the account device first, so the ride devices can link to it.
    dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id, **account_device_info(entry)
    )

    entities: list[SensorEntity] = [
        RideWithGPSAccountSensor(coordinator, entry, description)
        for description in ACCOUNT_SENSORS
    ]
    entities.extend(
        RideWithGPSRideSensor(coordinator, entry, description, ride_index)
        for ride_index in range(MAX_RECENT_RIDES)
        for description in RIDE_SENSORS
    )
    async_add_entities(entities)


class RideWithGPSAccountSensor(RideWithGPSAccountEntity, SensorEntity):
    """A total computed across every ride on the account."""

    entity_description: RideWithGPSAccountSensorDescription

    def __init__(
        self,
        coordinator: RideWithGPSCoordinator,
        entry: RideWithGPSConfigEntry,
        description: RideWithGPSAccountSensorDescription,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, entry, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> float | int | None:
        """Return the total from the latest data."""
        return self.entity_description.value_fn(self.coordinator.data)


# Attributes that can reveal where a rider lives or open a private ride.
# They are only set when the "show_location" option is on. Even then they
# are not written to the recorder database, so they don't pile up in history.
PRIVATE_ATTRIBUTES = frozenset(
    {
        "web_url",
        "embed_url",
        "start_lat",
        "start_lng",
        "end_lat",
        "end_lng",
        "sw_lat",
        "sw_lng",
        "ne_lat",
        "ne_lng",
    }
)


class RideWithGPSRideSensor(RideWithGPSRideEntity, SensorEntity):
    """One value of the ride in a recent ride slot."""

    entity_description: RideWithGPSRideSensorDescription
    _unrecorded_attributes = PRIVATE_ATTRIBUTES

    def __init__(
        self,
        coordinator: RideWithGPSCoordinator,
        entry: RideWithGPSConfigEntry,
        description: RideWithGPSRideSensorDescription,
        ride_index: int,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, entry, description.key, ride_index)
        self.entity_description = description
        # Changing the option reloads the entry, which recreates the sensors.
        self._show_location: bool = entry.options.get(
            CONF_SHOW_LOCATION, DEFAULT_SHOW_LOCATION
        )

    @property
    def _trip(self) -> TripSummary | None:
        """Return the ride in this slot, or None if the slot is empty."""
        trips = self.coordinator.data.recent_trips
        return trips[self._ride_index] if self._ride_index < len(trips) else None

    @property
    def native_value(self) -> float | int | str | datetime | None:
        """Return this sensor's value for the ride in this slot."""
        if (trip := self._trip) is None:
            return None
        return self.entity_description.value_fn(trip)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return details of the ride, on the name sensor only.

        Putting them on one sensor instead of all 15 keeps the database
        small. With the "show_location" option on, they also include links
        to the ride and a map embed, plus the ride's start, end and bounding
        box for map cards.
        """
        if self.entity_description.key != "name" or (trip := self._trip) is None:
            return None

        attributes: dict[str, Any] = {
            "trip_id": trip.id,
            "locality": trip.locality,
            "administrative_area": trip.administrative_area,
        }
        if not self._show_location:
            return attributes

        # Rides that aren't public carry a privacy code in their web link.
        # The map embed needs the same code to show them.
        privacy_code = None
        if trip.html_url:
            codes = parse_qs(urlparse(trip.html_url).query).get("privacy_code", [])
            privacy_code = codes[0] if codes else None

        embed_url = (
            f"https://ridewithgps.com/embeds?type=trip&id={trip.id}&sampleGraph=true"
        )
        if privacy_code:
            embed_url += f"&privacyCode={privacy_code}"

        return attributes | {
            "web_url": trip.html_url or trip.web_url,
            "embed_url": embed_url,
            "start_lat": trip.first_lat,
            "start_lng": trip.first_lng,
            "end_lat": trip.last_lat,
            "end_lng": trip.last_lng,
            "sw_lat": trip.sw_lat,
            "sw_lng": trip.sw_lng,
            "ne_lat": trip.ne_lat,
            "ne_lng": trip.ne_lng,
        }
