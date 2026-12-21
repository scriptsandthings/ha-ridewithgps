"""Constants for the Ride with GPS integration."""

from typing import Final

# Integration domain. Must match the folder name and manifest.json.
DOMAIN: Final = "ridewithgps"

# Keys in the config entry's data. Only these two values are stored; the
# password is used once during setup to get the token and then discarded.
CONF_API_KEY: Final = "api_key"  # Ride with GPS API key (identifies the app)
CONF_AUTH_TOKEN: Final = "auth_token"  # The user's auth token (identifies the user)

# How often to ask Ride with GPS for changes, in seconds. Rides are uploaded
# after they finish, so every 30 minutes is plenty and keeps API use low.
DEFAULT_SCAN_INTERVAL: Final = 1800

# How many of the most recent rides get their own device and sensors.
# Each ride slot has 15 sensors, so 10 slots make 150 sensors.
MAX_RECENT_RIDES: Final = 10

# Option: also put each ride's coordinates and links on its name sensor.
# Off by default: rides usually start at home, and the links of private
# rides carry a code that lets anyone with the link see the ride.
CONF_SHOW_LOCATION: Final = "show_location"
DEFAULT_SHOW_LOCATION: Final = False

# Shown on every device this integration creates.
MANUFACTURER: Final = "Ride with GPS"
