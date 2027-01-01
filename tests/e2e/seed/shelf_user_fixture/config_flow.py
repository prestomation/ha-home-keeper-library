"""Home Assistant loads this module for each config entry, also for a seeded one."""

from homeassistant.config_entries import ConfigFlow

from . import DOMAIN


class FixtureConfigFlow(ConfigFlow, domain=DOMAIN):
    """A flow with no step. The seed has the config entry."""
