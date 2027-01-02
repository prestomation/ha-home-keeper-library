"""Pure rules for the passes of a sync: when the next one runs.

``pass_runner.py`` uses this class. It calls :meth:`Passes.request` for each change,
and :meth:`Passes.begin` and :meth:`Passes.end` around each pass of a run.

This module imports no Home Assistant code.
"""

from __future__ import annotations

from enum import Enum
from typing import NamedTuple

#: A change during a pass starts one more pass. The limit stops a sync whose own calls
#: always cause a change.
MAX_PASSES = 10


class PassResult(NamedTuple):
    """What 1 pass did."""

    #: The next pass can have a step because of this one.
    changed: bool = False
    #: The other system gave an error.
    failed: bool = False


class Next(Enum):
    """What comes after a pass."""

    PASS = "pass"
    RETRY = "retry"
    NOTHING = "nothing"


class Passes:
    """Counts the passes of a run, and loses no request."""

    def __init__(self, max_changed: int = MAX_PASSES) -> None:
        # A pass that changed something starts the next one, up to this number.
        self._max_changed = max_changed
        self._number = 0
        self._requested = False

    def request(self) -> None:
        """A change asks for a pass that starts after it."""
        self._requested = True

    def start_run(self) -> None:
        """Count the passes from the start."""
        self._number = 0

    def begin(self) -> None:
        """A pass starts. It sees each change up to now."""
        self._number += 1
        self._requested = False

    def end(self, result: PassResult) -> Next:
        """A pass is done. ``RETRY`` is a new run after some time."""
        more = result.changed and self._number < self._max_changed
        if (self._requested or more) and self._number < MAX_PASSES:
            return Next.PASS
        return Next.RETRY if self._requested or result.failed else Next.NOTHING


__all__ = ["MAX_PASSES", "Next", "PassResult", "Passes"]
