"""Run the passes of a sync, 1 at a time, and lose no request for a pass.

``loan_sync.py`` and ``wishlist_sync.py`` use this class. Each has its own ``_pass``.
The rules for the next pass are in ``passes.py``.
"""

from __future__ import annotations

import asyncio
from abc import ABC, abstractmethod
from collections.abc import Callable
from datetime import datetime
from typing import TYPE_CHECKING

from homeassistant.core import HassJob, HomeAssistant, callback
from homeassistant.helpers.event import async_call_later

from .passes import MAX_PASSES, Next, Passes, PassResult

if TYPE_CHECKING:
    from .coordinator import LibraryCoordinator

# The time to the next run after an error, or after a run with too many passes.
RETRY_DELAY = 60.0


class PassRunner(ABC):
    """Makes another system match the store, with 1 pass or more."""

    _name: str
    # A pass that changed something starts the next one, up to this number of passes.
    _max_changed = MAX_PASSES

    def __init__(self, hass: HomeAssistant, coordinator: LibraryCoordinator) -> None:
        self._hass = hass
        self._coordinator = coordinator
        self._lock = asyncio.Lock()
        self._unsubs: list[Callable[[], None]] = []
        self._pending: asyncio.Task[None] | None = None
        self._passes = Passes(self._max_changed)
        self._retry: Callable[[], None] | None = None
        self._stopped = False

    @abstractmethod
    async def _pass(self) -> PassResult:
        """Run 1 pass."""

    @callback
    def async_stop(self) -> None:
        """Stop the listeners and the run."""
        self._stopped = True
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()
        self._cancel_retry()
        if self._pending is not None:
            self._pending.cancel()
            self._pending = None

    @callback
    def async_schedule(self) -> None:
        """Run a pass soon. A run that is not done starts one more pass."""
        self._passes.request()
        if self._pending is not None and not self._pending.done():
            return
        self._pending = self._coordinator.config_entry.async_create_background_task(
            self._hass, self.async_run(), f"home_keeper_library {self._name} sync"
        )

    async def async_run(self) -> None:
        """Run passes until no pass is necessary, or try again later."""
        async with self._lock:
            self._cancel_retry()
            self._passes.start_run()
            step = Next.PASS
            # The config entry can unload during a pass, or while a service waits for
            # the lock.
            while step is Next.PASS and not self._stopped:
                self._passes.begin()
                step = self._passes.end(await self._pass())
            if step is Next.RETRY and not self._stopped:
                job = HassJob(self._on_retry, cancel_on_shutdown=True)
                self._retry = async_call_later(self._hass, RETRY_DELAY, job)

    @callback
    def _on_retry(self, _now: datetime) -> None:
        self._retry = None
        self.async_schedule()

    @callback
    def _cancel_retry(self) -> None:
        if self._retry is not None:
            self._retry()
            self._retry = None
