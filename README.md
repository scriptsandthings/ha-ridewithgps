# Ride with GPS for Home Assistant

[![hacs_badge](https://img.shields.io/badge/HACS-Custom-orange.svg)](https://github.com/hacs/integration)
[![GitHub Release](https://img.shields.io/github/release/scriptsandthings/ha-ridewithgps.svg)](https://github.com/scriptsandthings/ha-ridewithgps/releases)
[![Validate](https://github.com/scriptsandthings/ha-ridewithgps/actions/workflows/validate.yaml/badge.svg)](https://github.com/scriptsandthings/ha-ridewithgps/actions/workflows/validate.yaml)
[![License](https://img.shields.io/github/license/scriptsandthings/ha-ridewithgps.svg)](LICENSE)

<img src="custom_components/ridewithgps/brand/icon.png" alt="Ride with GPS integration icon" width="96" align="right">

A Home Assistant custom integration for [Ride with GPS](https://ridewithgps.com),
the route planning and ride tracking service for cyclists. It turns your ride
history into sensors: account totals, plus detailed stats for your 10 most
recent rides.

All communication goes through the
[aioridewithgps](https://github.com/scriptsandthings/aioridewithgps) library.

## Features

- **Account totals**: total rides, routes, distance, elevation gain and moving time.
- **Your 10 most recent rides**, each as its own device with name, date,
  activity type, distance, duration, moving time, elevation gain, average and
  max speed, heart rate, cadence, power and calories.
- **Map-ready attributes**: each ride's name sensor carries its start and end
  coordinates, bounding box, a link to the ride and a Ride with GPS map embed URL.
- **Light on the API**: after the first load it only asks for what changed.
- **Your password is never stored**: it's used once to get an auth token.

## Prerequisites

- A [Ride with GPS](https://ridewithgps.com) account.
- A Ride with GPS **API key**:
  1. Log in at [ridewithgps.com](https://ridewithgps.com).
  2. Open the [API clients page](https://ridewithgps.com/api/api_clients).
  3. Create a new API client, for example named "Home Assistant", and copy its **API key**.

## Installation

### HACS / Marketplace (recommended)

Home Assistant 2026.11 and later has HACS built in as the **Marketplace**. On
older versions, install [HACS](https://hacs.xyz) first. The button works with both.

1. Search for **Ride with GPS** in HACS or the Marketplace, or click the button
   to go straight to it:

   [![Open Ride with GPS in your Home Assistant.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=scriptsandthings&repository=ha-ridewithgps&category=integration)

   If it doesn't appear, add `https://github.com/scriptsandthings/ha-ridewithgps`
   under **Custom repositories** as an **Integration**, then search again.
2. Click **Download**.
3. Restart Home Assistant.
4. Continue with [Configuration](#configuration).

### Manual

1. Download the [latest release](https://github.com/scriptsandthings/ha-ridewithgps/releases/latest).
2. Open your Home Assistant configuration folder (the one with
   `configuration.yaml`). Create a `custom_components` folder there if you don't
   have one.
3. Copy the `custom_components/ridewithgps` folder from the download into it. The
   result should be `custom_components/ridewithgps/`.
4. Restart Home Assistant.
5. Continue with [Configuration](#configuration).

## Configuration

1. After the restart, click the button to add the integration:

   [![Add Ride with GPS to your Home Assistant.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=ridewithgps)

   Or go to **Settings → Devices & services**, click **+ Add integration** and
   search for "Ride with GPS".
2. Fill in the form:

| Field | What to enter |
|-|-|
| API key | The key of the API client you created in your Ride with GPS account. |
| Email | The email you use to log in to Ride with GPS. |
| Password | Your Ride with GPS password. It's used once to get an auth token and is not stored. |

Each Ride with GPS account can be added once.

### Options

To change them, go to **Settings → Devices & services → Ride with GPS →
Configure**. Saving reloads the integration.

| Option | Default | What it does |
|-|-|-|
| Show ride locations and links | Off | Adds each ride's start and end coordinates, bounding box, `web_url` and `embed_url` to its name sensor. See [Privacy](#privacy) before turning it on. |

## Entities

### Account device: "Ride with GPS"

| Sensor | Unit |
|-|-|
| Total rides | count |
| Total routes | count |
| Total distance | km (follows your unit system) |
| Total elevation gain | m |
| Total moving time | h |

### Ride devices: "Recent ride 1" to "Recent ride 10"

"Recent ride 1" is always your newest ride. When you upload a new ride, every
ride moves down one slot. Slots without a ride are unavailable.

| Sensor | Unit | Notes |
|-|-|-|
| Name | | Attributes: `trip_id`, `locality`, `administrative_area`. With **Show ride locations and links** on, also `web_url`, `embed_url`, start and end coordinates and bounding box |
| Date | timestamp | Start of the ride, or upload time if unknown |
| Activity type | | For example `cycling:road`; "Cycling" when not set |
| Distance | km | |
| Duration | min | Includes stops |
| Moving time | min | |
| Elevation gain | m | |
| Average speed, Max speed | km/h | |
| Average heart rate, Max heart rate | bpm | Empty without a heart rate monitor |
| Average cadence | rpm | Empty without a cadence sensor |
| Average power, Max power | W | Empty without a power meter |
| Calories | kcal | |

## Ride map API

For dashboards that draw your rides on a map, the integration serves your
recent rides and their GPS tracks from Home Assistant's own API. Every request
needs a Home Assistant login, so nothing is published under `/local/`.

| Endpoint | Returns |
|-|-|
| `GET /api/ridewithgps/rides` | The 10 most recent rides, newest first, with stats and start and end coordinates |
| `GET /api/ridewithgps/rides/{index}/track` | The GPS track of the ride in slot `{index}` (0 is the newest), as `[latitude, longitude]` pairs |

Send a Home Assistant access token in the `Authorization: Bearer` header. A page
in an iframe card on your dashboard can borrow the dashboard's login:

```js
const hass = window.parent.document.querySelector("home-assistant").hass;
const resp = await fetch("/api/ridewithgps/rides", {
  headers: { Authorization: `Bearer ${hass.auth.accessToken}` },
});
const rides = await resp.json();
```

With more than one account, add `?entry_id=<config entry ID>` to pick one.
Tracks are fetched from Ride with GPS the first time they're asked for, then
kept in memory.

## Privacy

Ride locations and links are **off by default**. The **Show ride locations
and links** option adds each ride's start and end coordinates, its bounding
box and links to the ride to its name sensor. Rides usually start at home, and
for rides that aren't public the links include the ride's privacy code, which
lets anyone with the link see the ride.

- These attributes are **not saved to the recorder database**, so they don't
  build up in history. Only the current value is kept.
- Every Home Assistant user, and every dashboard, can read the current value.
  Keep that in mind before turning the option on or sharing a dashboard that
  shows them.
- The [ride map API](#ride-map-api) serves coordinates and tracks whatever the
  option is set to, but only to logged-in Home Assistant users.

## How data is updated

The integration polls Ride with GPS every 30 minutes. The first poll after
Home Assistant starts loads every trip and route. Later polls ask the
Ride with GPS sync endpoint what changed and fetch only those rides.

If Ride with GPS can't be reached, the sensors become unavailable and come back
on the next successful poll.

## Example

Get a notification when a new ride is uploaded:

```yaml
automation:
  - alias: New ride uploaded
    triggers:
      - trigger: state
        entity_id: sensor.recent_ride_1_name
    conditions:
      - condition: template
        value_template: "{{ trigger.from_state.state not in ['unavailable', 'unknown'] }}"
    actions:
      - action: notify.notify
        data:
          message: >
            New ride: {{ states('sensor.recent_ride_1_name') }},
            {{ states('sensor.recent_ride_1_distance') }} km
```

## Known limitations

- Only your own rides are shown, not rides shared with you.
- Only the 10 newest rides get their own sensors. Older rides count toward the totals.
- Planned routes are only counted; they have no sensors of their own.

## Troubleshooting

- **"Ride with GPS rejected the login"**: check the API key, email and password.
  The API key must belong to an API client in your own account.
- **Home Assistant asks you to log in again**: the auth token was revoked, for
  example because the API client was deleted or your password changed. Log in
  again from the notification. A login for a different account is refused.
- **Sensors are unavailable**: Ride with GPS couldn't be reached. Check the
  Home Assistant log for `ridewithgps` errors; the sensors recover on the next poll.

To get debug logs, add this to `configuration.yaml` and restart:

```yaml
logger:
  logs:
    custom_components.ridewithgps: debug
    aioridewithgps: debug
```

## Removal

1. Go to **Settings → Devices & services → Ride with GPS**.
2. Open the ⋮ menu and select **Delete**.
3. If you installed with HACS, remove the repository from HACS too; otherwise
   delete `custom_components/ridewithgps`.
4. Optionally, delete the API client on the
   [API clients page](https://ridewithgps.com/api/api_clients) of your Ride with GPS account.

## Disclaimer

This is an unofficial integration. It is not affiliated with or endorsed by
Ride with GPS.

## License

[MIT](LICENSE)
