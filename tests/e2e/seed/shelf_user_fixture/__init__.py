"""A companion that keeps items on the shelves of the library, for the browser tests.

The service ``shelf_user_fixture.set`` takes ``counts``, the number of items by shelf
id. With no counts, no shelf has items of this integration.
"""

from __future__ import annotations

import importlib
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, ServiceCall, callback

DOMAIN = "shelf_user_fixture"
SHELF_USERS = "custom_components.home_keeper_library.shelf_users"


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Register the items and the service that sets them."""
    module: Any = await hass.async_add_import_executor_job(
        importlib.import_module, SHELF_USERS
    )
    counts: dict[str, int] = {}

    @callback
    def _set(call: ServiceCall) -> None:
        nonlocal counts
        counts = dict(call.data["counts"])
        module.async_shelf_items_changed(hass)

    user = module.ShelfUser(
        DOMAIN,
        "Home Keeper Media",
        lambda: counts,
        "/home-keeper/library/books;shelf={shelf_id}",
    )
    entry.async_on_unload(module.async_register_shelf_user(hass, user))
    schema = vol.Schema({vol.Required("counts"): {str: int}})
    hass.services.async_register(DOMAIN, "set", _set, schema)
    return True
