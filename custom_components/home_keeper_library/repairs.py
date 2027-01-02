"""The repair flow for a to-do list that lost the items of the wishlist.

The library cannot tell a person who removed all items from a list that lost them, so
the repair issue asks. ``wishlist_sync.py`` makes the issue and does what the answer
says.

Only an admin can open this flow. Each signed-in user can read the issue itself, so the
list and the books are only in the flow.
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.repairs import RepairsFlow
from homeassistant.core import HomeAssistant

from .const import DOMAIN
from .wishlist_sync import WishlistSync


class BooksGoneFlow(RepairsFlow):
    """Ask whether the books that are gone from a list keep Buy."""

    def __init__(self) -> None:
        # The items that the user sees. More items can go while this is on the screen.
        self._asked: set[tuple[str, str]] = set()

    def _syncs(self) -> list[WishlistSync]:
        entries = self.hass.config_entries.async_loaded_entries(DOMAIN)
        return [entry.runtime_data.wishlist_sync for entry in entries]

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> Any:
        """Show the 2 answers."""
        placeholders = {"list": "", "books": ""}
        for sync in self._syncs():
            if question := sync.async_question(self.issue_id):
                self._asked |= question[0]
                placeholders = question[1]
        return self.async_show_menu(
            step_id="init",
            menu_options=["buy_off", "put_back"],
            description_placeholders=placeholders,
        )

    async def async_step_buy_off(self, user_input: dict[str, Any] | None = None) -> Any:
        """A person bought or removed them."""
        return await self._answer(buy_off=True)

    async def async_step_put_back(
        self, user_input: dict[str, Any] | None = None
    ) -> Any:
        """Nobody did, so the books go on the list again."""
        return await self._answer(buy_off=False)

    async def _answer(self, *, buy_off: bool) -> Any:
        for sync in self._syncs():
            await sync.async_answer(self._asked, buy_off=buy_off)
        return self.async_create_entry(data={})


async def async_create_fix_flow(
    hass: HomeAssistant,
    issue_id: str,
    data: dict[str, str | int | float | None] | None,
) -> RepairsFlow:
    """Make the flow for an issue of the library."""
    return BooksGoneFlow()
