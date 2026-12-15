"""Constants for the STIPS HUB integration."""

DOMAIN = "stips_hub"

CONF_HUB_ID = "hub_id"
CONF_TLS = "tls"
CONF_FINGERPRINT = "fingerprint"
CONF_TOKEN = "token"

DEFAULT_TLS_PORT = 443
DEFAULT_PLAIN_PORT = 80


def default_api_port(tls: bool) -> int:
    return DEFAULT_TLS_PORT if tls else DEFAULT_PLAIN_PORT


# Fired on the Home Assistant bus for every hub security event, so
# automations can react to "MOTION_DETECTED in zone 3 while away" without
# polling an entity.
EVENT_SECURITY = "stips_security_event"
EVENT_AUTOMATION_NOTICE = "stips_automation_notice"

CLIENT_NAME = "Home Assistant"
