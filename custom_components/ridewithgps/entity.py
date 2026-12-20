"""Base entities for Ride with GPS.

Every sensor belongs to one of two kinds of device:

- The account device, "Ride with GPS", which holds the account totals.
- One "Recent ride N" device per ride slot, linked to the account device.

The classes here set up the device, the unique ID and the naming once, so
the sensor platform only has to describe values.
"""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, MANUFACTURER
from .coordinator import RideWithGPSCoordinator


def account_device_info(entry: ConfigEntry) -> DeviceInfo:
    """Describe the account device, which every ride device links to."""
    return DeviceInfo(
        identifiers={(DOMAIN, entry.entry_id)},
        name="Ride with GPS",
        manufacturer=MANUFACTURER,
        entry_type=DeviceEntryType.SERVICE,
        configuration_url="https://ridewithgps.com",
    )


class RideWithGPSEntity(CoordinatorEntity[RideWithGPSCoordinator]):
    """Base for every Ride with GPS entity.

    Entity names come from translations and are shown after the device
    name, for example "Recent ride 1 Distance".
    """

    _attr_has_entity_name = True


class RideWithGPSAccountEntity(RideWithGPSEntity):
    """An entity on the account device."""

    def __init__(
        self, coordinator: RideWithGPSCoordinator, entry: ConfigEntry, key: str
    ) -> None:
        """Initialize the entity.

        Args:
            coordinator: The data coordinator.
            entry: The config entry the entity belongs to.
            key: Identifies the value, and makes the unique ID distinct.
        """
        super().__init__(coordinator)
        # Format kept stable across versions so existing entities carry over.
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = account_device_info(entry)


class RideWithGPSRideEntity(RideWithGPSEntity):
    """An entity on one of the recent ride devices.

    Slot 0 ("Recent ride 1") is always the newest ride. When a new ride is
    uploaded, every ride moves down one slot.
    """

    def __init__(
        self,
        coordinator: RideWithGPSCoordinator,
        entry: ConfigEntry,
        key: str,
        ride_index: int,
    ) -> None:
        """Initialize the entity.

        Args:
            coordinator: The data coordinator.
            entry: The config entry the entity belongs to.
            key: Identifies the value within the ride.
            ride_index: The slot, counted from 0 for the newest ride.
        """
        super().__init__(coordinator)
        self._ride_index = ride_index
        # Format kept stable across versions so existing entities carry over.
        self._attr_unique_id = f"{entry.entry_id}_ride_{ride_index}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"{entry.entry_id}_ride_{ride_index}")},
            name=f"Recent ride {ride_index + 1}",
            manufacturer=MANUFACTURER,
            entry_type=DeviceEntryType.SERVICE,
            # Links the ride to the account device. That device must exist
            # already: the sensor platform registers it before the rides.
            via_device_id=dr.async_get_device_id_by_identifier(
                coordinator.hass,
                (DOMAIN, entry.entry_id),
                config_entry_id=entry.entry_id,
            ),
        )

    @property
    def available(self) -> bool:
        """Return True when the last poll worked and this slot has a ride.

        An account with 3 rides leaves slots 4 to 10 unavailable.
        """
        return super().available and self._ride_index < len(
            self.coordinator.data.recent_trips
        )
