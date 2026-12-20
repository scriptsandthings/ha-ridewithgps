"""Shared fixtures for the Ride with GPS tests.

Every value here is made up: the account, the rides, the keys and the
tokens. The coordinates are in the middle of the Atlantic Ocean.
"""

from __future__ import annotations

from collections.abc import Generator
from unittest.mock import AsyncMock, patch

from aioridewithgps import AuthToken, RouteSummary, SyncResult, TripSummary, User
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.ridewithgps.const import CONF_API_KEY, CONF_AUTH_TOKEN, DOMAIN
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD

API_KEY = "test-api-key"
AUTH_TOKEN = "test-auth-token"
NEW_AUTH_TOKEN = "test-auth-token-2"

MOCK_USER = User(
    id=12345,
    email="",
    first_name="",
    last_name="",
    display_name="Test Rider",
    created_at="2020-01-01T00:00:00Z",
    updated_at="2026-01-01T00:00:00Z",
    name="Test Rider",
)

MOCK_AUTH_TOKEN = AuthToken(
    auth_token=AUTH_TOKEN,
    api_key=API_KEY,
    user=MOCK_USER,
)


def make_trip(trip_id: int, departed_at: str | None, **kwargs: object) -> TripSummary:
    """Build a trip with sensible defaults."""
    fields: dict[str, object] = {
        "id": trip_id,
        "user_id": 12345,
        "name": f"Ride {trip_id}",
        "distance": 32186.9,
        "duration": 5400,
        "moving_time": 4800,
        "elevation_gain": 305,
        "elevation_loss": 290,
        "created_at": "2026-06-15T14:00:00Z",
        "updated_at": "2026-06-15T16:00:00Z",
        "visibility": "public",
        "departed_at": departed_at,
        "activity_type": "cycling:road",
        "avg_speed": 24.1,
        "max_speed": 52.3,
        "avg_hr": 145.0,
        "max_hr": 172.0,
        "avg_cad": 85.0,
        "avg_watts": 180.0,
        "max_watts": 650.0,
        "calories": 850.0,
        "first_lat": 0.5,
        "first_lng": -30.5,
        "last_lat": 0.5,
        "last_lng": -30.5,
        "locality": "Sample Town",
        "administrative_area": "XX",
        "web_url": f"https://ridewithgps.com/trips/{trip_id}",
    }
    fields.update(kwargs)
    return TripSummary(**fields)  # type: ignore[arg-type]


MOCK_TRIP = make_trip(1001, "2026-06-15T08:00:00-04:00")
OLDER_TRIP = make_trip(
    1000,
    None,
    created_at="2026-06-01T08:00:00Z",
    activity_type="unknown:generic",
    avg_hr=None,
    html_url="https://ridewithgps.com/trips/1000?privacy_code=abc",
)

MOCK_ROUTE = RouteSummary(
    id=2001,
    user_id=12345,
    name="Sunday Loop",
    distance=48280.0,
    elevation_gain=457,
    elevation_loss=457,
    created_at="2026-05-01T10:00:00Z",
    updated_at="2026-05-01T10:00:00Z",
    visibility="public",
)

MOCK_SYNC_RESULT = SyncResult(items=[], rwgps_datetime="2026-06-16T00:00:00Z")


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Let Home Assistant load the integration from custom_components."""


@pytest.fixture
def mock_config_entry() -> MockConfigEntry:
    """Return a config entry for the test account."""
    return MockConfigEntry(
        domain=DOMAIN,
        title="Test Rider",
        data={CONF_API_KEY: API_KEY, CONF_AUTH_TOKEN: AUTH_TOKEN},
        unique_id="12345",
    )


@pytest.fixture
def mock_user_input() -> dict[str, str]:
    """Return what a user types into the setup form."""
    return {
        CONF_API_KEY: API_KEY,
        CONF_EMAIL: "rider@example.com",
        CONF_PASSWORD: "test-password",
    }


@pytest.fixture
def mock_client() -> Generator[AsyncMock]:
    """Replace the API client used by the integration."""
    with patch(
        "custom_components.ridewithgps.RideWithGPSClient", autospec=True
    ) as mock_cls:
        client = mock_cls.return_value
        client.get_user.return_value = MOCK_USER
        client.get_all_trips.return_value = [OLDER_TRIP, MOCK_TRIP]
        client.get_all_routes.return_value = [MOCK_ROUTE]
        client.get_trip.return_value = MOCK_TRIP
        client.get_sync.return_value = MOCK_SYNC_RESULT
        yield client


@pytest.fixture
def mock_authenticate() -> Generator[AsyncMock]:
    """Replace the login call used by the config flow."""
    with (
        patch(
            "custom_components.ridewithgps.config_flow.RideWithGPSClient.authenticate",
            return_value=MOCK_AUTH_TOKEN,
        ) as mock_auth,
        patch("custom_components.ridewithgps.async_setup_entry", return_value=True),
    ):
        yield mock_auth
