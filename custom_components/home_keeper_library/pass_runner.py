"""Run the passes of a sync, 1 at a time, and lose no request for a pass.

``loan_sync.py`` and ``wishlist_sync.py`` use this class. Each has its own ``_pass``.
"""

from __future__ import annotations

import asyncio
from abc import ABC, abstractmethod
from collections.abc import Callable
from typing import TYPE_CHECKING

from homeassistant.core import HomeAssistant, callback

if TYPE_CHECKING:
    from .coordinator import LibraryCoordinator

# A change during a pass starts one more pass. The limit stops a sync whose own
# calls always cause a change.
_MAX_REQUESTS = 10


class PassRunner(ABC):
    """Makes another system match the store, with 1 pass or more."""

    _name: str
    # A pass that changed something starts the next one, up to this number of passes.
    _max_passes = _MAX_REQUESTS

    def __init__(self, hass: HomeAssistant, coordinator: LibraryCoordinator) -> None:
        self._hass = hass
        self._coordinator = coordinator
        self._lock = asyncio.Lock()
        self._unsubs: list[Callable[[], None]] = []
        self._pending: asyncio.Task[None] | None = None
        self._again = False

    @abstractmethod
    async def _pass(self) -> bool:
        """Run 1 pass. Return whether the next one can have a step."""

    @callback
    def async_stop(self) -> None:
        """Stop the listeners and the run."""
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()
        if self._pending is not None:
            self._pending.cancel()
            self._pending = None

    @callback
    def async_schedule(self) -> None:
        """Run a pass soon. A run that is not done starts one more pass."""
        self._again = True
        if self._pending is not None and not self._pending.done():
            return
        self._pending = self._coordinator.config_entry.async_create_background_task(
            self._hass, self.async_run(), f"home_keeper_library {self._name} sync"
        )

    async def async_run(self) -> None:
        """Run passes until no pass is necessary."""
        async with self._lock:
            for number in range(1, _MAX_REQUESTS + 1):
                self._again = False
                changed = await self._pass()
                if not self._again and not (changed and number < self._max_passes):
                    break
