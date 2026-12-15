# STIPS HUB for Home Assistant

Local-push integration for the STIPS security and Zigbee hub. Home Assistant
connects directly to the hub's local API; MQTT and cloud access are not required.

## Install with HACS

1. In Home Assistant, open HACS and add `hanyNaji/ha-stips-hub` as a custom
   repository of category **Integration**.
2. Download **STIPS HUB** and restart Home Assistant.
3. Open **Settings > Devices & services > Add integration > STIPS HUB**.

On supported Home Assistant versions, this link opens the repository in HACS or
Marketplace:

[![Add STIPS HUB](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=hanyNaji&repository=ha-stips-hub&category=integration)

After installation, this link opens the integration setup flow:

[![Set up STIPS HUB](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=stips_hub)

## Manual installation

Copy this `stips_hub` directory into `config/custom_components/stips_hub/` and restart
Home Assistant.

## Setup and support

The hub is discovered automatically over zeroconf (`_stips._tcp`). If it is not
discovered, add it by IP address from **Settings > Devices & services**. Pair
using the code on the hub label. See the [setup and transport guide](https://github.com/hanyNaji/ha-stips-hub/blob/main/SETUP.md).

Report integration issues at <https://github.com/hanyNaji/ha-stips-hub/issues>.


The integration exposes reported Zigbee RSSI in dBm as a diagnostic sensor. Unknown readings remain unavailable. Hub display categories do not change Home Assistant entity types.
