"""The other integrations that keep items on the shelves of the library.

A companion, such as a library for movies and music, can keep its items on the
same shelves as the books. It reads the locations with the ``list_locations``
service and changes them with the location services. It registers here so that
the library knows what else is on a shelf::

    from custom_components.home_keeper_library import shelf_users

    entry.async_on_unload(
        shelf_users.async_register_shelf_user(
            hass,
            shelf_users.ShelfUser(
                domain="my_collection",
                name="My Collection",
                shelf_counts=lambda: {"<shelf id>": 3},
                shelf_path="/home-keeper/my-collection/items;shelf={shelf_id}",
            ),
        )
    )

The library then refuses to delete a shelf with such items without ``force``, and
the tab shows their number. The library reads the counts when it needs them and
stores none of them. Call :func:`async_shelf_items_changed` after a change of the
counts, so that an open tab reads them again. Call it 1 time for a batch of changes.

The registry is on ``hass.data`` for the Home Assistant run, so a companion can
register before the library loads, and a reload of the library keeps it.

This module imports no Home Assistant code.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

#: Goes up when a change of this module breaks a caller.
API_VERSION = 1

MAX_NAME = 100
_DATA_KEY = f"{DOMAIN}_shelf_users"
_DOMAIN_RE = re.compile(r"[a-z0-9_]{1,64}")
# 1 slash at the start and no backslash keep the link on this Home Assistant. The Home
# Keeper panel drops a query and a fragment, so the path has none.
_PATH_RE = re.compile(r"/(?!/)(?!.*\.\.)[^\\\s{}?#]*\{shelf_id\}[^\\\s{}?#]*")


@dataclass(frozen=True, slots=True)
class ShelfUser:
    """An integration that keeps items on the shelves."""

    domain: str
    """The integration domain. A second registration of a domain replaces the first."""
    name: str
    """The product name, shown as is in each language."""
    shelf_counts: Callable[[], Mapping[str, int]]
    """The number of items on each shelf, by shelf id. It runs in the event loop, so
    it reads memory only."""
    shelf_path: str | None = None
    """The page with the items of 1 shelf, as a path in Home Assistant. ``{shelf_id}``
    is the place of the shelf id. It has no ``?``, ``#`` or ``..``. The tab shows the
    number as a link to this page."""


class ShelfUserRegistry:
    """The registered integrations, by domain."""

    def __init__(self) -> None:
        self._users: dict[str, ShelfUser] = {}
        self._failed: set[str] = set()
        # Set while the library is loaded. It tells the open tabs to read again.
        self.on_change: Callable[[], None] | None = None

    def register(self, user: ShelfUser) -> Callable[[], None]:
        """Add *user*. Return a callable that removes this registration only."""
        if not _DOMAIN_RE.fullmatch(user.domain) or user.domain == DOMAIN:
            raise ValueError(f"Invalid shelf user domain: {user.domain!r}")
        if not user.name.strip() or len(user.name) > MAX_NAME:
            raise ValueError(f"Invalid shelf user name: {user.name!r}")
        if user.shelf_path is not None and not _PATH_RE.fullmatch(user.shelf_path):
            raise ValueError(f"Invalid shelf user path: {user.shelf_path!r}")
        self._users[user.domain] = user
        self.changed()

        def remove() -> None:
            if self._users.get(user.domain) is user:
                del self._users[user.domain]
                self.changed()

        return remove

    def changed(self) -> None:
        """Tell the library that a count or a registration changed."""
        if self.on_change is not None:
            self.on_change()

    def rows(self) -> list[dict[str, Any]]:
        """``{domain, name, shelf_path, shelves, failed}`` of each one, sorted by name.

        ``shelves`` holds only the shelves with 1 item or more. An integration whose
        count fails has ``failed: True`` and no shelves, so it cannot break the
        library. The log has the first failure, until a count works again.
        """
        out = []
        for user in sorted(self._users.values(), key=lambda u: (u.name, u.domain)):
            try:
                shelves = {
                    str(shelf_id): int(count)
                    for shelf_id, count in user.shelf_counts().items()
                    if int(count) > 0
                }
                failed = False
                self._failed.discard(user.domain)
            except Exception:
                if user.domain not in self._failed:
                    _LOGGER.exception("Cannot count the shelf items of %s", user.domain)
                self._failed.add(user.domain)
                shelves = {}
                failed = True
            out.append(
                {
                    "domain": user.domain,
                    "name": user.name,
                    "shelf_path": user.shelf_path,
                    "shelves": shelves,
                    "failed": failed,
                }
            )
        return out


def on_shelf(rows: list[dict[str, Any]], shelf_id: str) -> list[dict[str, Any]]:
    """``{domain, name, count}`` of each integration with items on *shelf_id*."""
    return [
        {
            "domain": row["domain"],
            "name": row["name"],
            "count": row["shelves"][shelf_id],
        }
        for row in rows
        if shelf_id in row["shelves"]
    ]


def registry(hass: Any) -> ShelfUserRegistry:
    """The registry of this Home Assistant run."""
    found: ShelfUserRegistry = hass.data.setdefault(_DATA_KEY, ShelfUserRegistry())
    return found


def async_register_shelf_user(hass: Any, user: ShelfUser) -> Callable[[], None]:
    """Register *user* and return the callable that removes it.

    Raise ``ValueError`` for a bad domain, name or path. Call this in the event loop,
    and give the result to ``entry.async_on_unload``.
    """
    return registry(hass).register(user)


def async_shelf_items_changed(hass: Any) -> None:
    """Tell the library that the counts of an integration changed."""
    registry(hass).changed()
