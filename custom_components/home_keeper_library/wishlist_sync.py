"""The Home Assistant side of the wishlist to-do sync.

The pure planner is ``wishlist.py``. This module reads the lists with
``todo.get_items``, applies the plan with ``todo.add_item`` and
``todo.remove_item``, and writes the plan through the store. A pass runs
after each store change, when a list in use changes state, and every 10
minutes. Each ``todo`` call is best effort: a failed call is tried again
later, and it never fails the change that started the pass.

When a list gets another entity id, the store writes the new one.

An item counts as gone only after a new answer of its list. If the planner cannot tell
what happened, a repair issue asks the user (``repairs.py``).
"""

from __future__ import annotations

import asyncio
import itertools
import logging
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import timedelta
from time import monotonic
from typing import TYPE_CHECKING, Any

import aiohttp
import voluptuous as vol
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.event import (
    async_track_state_change_event,
    async_track_time_interval,
)

from .backend_i18n import resolve_string
from .const import DOMAIN
from .pass_runner import PassRunner
from .passes import PassResult
from .wishlist import (
    AddOp,
    RemoveOp,
    SyncPlan,
    is_wishlist_platform,
    lists_to_read,
    lists_to_refresh,
    marked_items,
    plan_sync,
)

if TYPE_CHECKING:
    from .coordinator import LibraryCoordinator

_LOGGER = logging.getLogger(__name__)
TODO_DOMAIN = "todo"
SWEEP_INTERVAL = timedelta(minutes=10)
# How many times to refresh a list for 1 answer that is new for sure. An entity can skip
# the full read while its server reports no change: the CalDAV entity does that 3 times
# at most. With no such skip, the calls after the first cost nearly nothing.
REFRESHES = 4
# How long to wait, in seconds, for 1 refresh.
REFRESH_TIMEOUT = 30.0
# The translation key of the repair issue about a list whose items are all gone.
ISSUE_BOOKS_GONE = "wishlist_books_gone"
# What a to-do integration can raise. After a time-out, the item can still come.
FAILURES = (
    HomeAssistantError,
    ValueError,
    vol.Invalid,
    TimeoutError,
    OSError,
    aiohttp.ClientError,
)


@dataclass(frozen=True)
class Question:
    """The question about the missing items of 1 list."""

    issue_id: str
    keys: frozenset[tuple[str, str]] = frozenset()
    #: The text of each item.
    books: tuple[str, ...] = ()


def _plain(text: str) -> str:
    """*text* as 1 line of Markdown that shows as it is."""
    return re.sub(r"([\\`*_\[\]<>~#|])", r"\\\1", " ".join(text.split()))


@callback
def todo_lists(hass: HomeAssistant) -> dict[str, str]:
    """``{entity id: name}`` of each to-do list that a wishlist can use."""
    registry = er.async_get(hass)
    out = {}
    for state in hass.states.async_all(TODO_DOMAIN):
        entry = registry.async_get(state.entity_id)
        if is_wishlist_platform(entry.platform if entry else None):
            name = state.attributes.get("friendly_name")
            out[state.entity_id] = str(name or state.entity_id)
    return out


@callback
def _is_list_rename(data: er.EventEntityRegistryUpdatedData) -> bool:
    return str(data.get("old_entity_id", "")).startswith(f"{TODO_DOMAIN}.")


class WishlistSync(PassRunner):
    """Keeps the wishlist to-do lists in step with the wishlist."""

    _name = "wishlist"

    def __init__(self, hass: HomeAssistant, coordinator: LibraryCoordinator) -> None:
        super().__init__(hass, coordinator)
        self._track: Callable[[], None] | None = None
        self._tracked: tuple[str, ...] = ()
        # What the next plan needs of the last one (``wishlist.SyncPlan``).
        self._absent: dict[tuple[str, str], float] = {}
        self._shown: dict[tuple[str, str], set[str]] = {}
        self._seen: dict[str, set[str]] = {}
        self._unseen: set[tuple[str, str]] = set()
        # The items that the user has a question about, the open question of each list,
        # and the answer for each item until the next pass.
        self._ask: set[tuple[str, str]] = set()
        self._questions: dict[str, Question] = {}
        self._numbers = itertools.count(1)
        self._answers: dict[tuple[str, str], bool] = {}
        # The new entity id of each list that got one, for a question that is open.
        self._renamed: dict[str, str] = {}

    @callback
    def async_start(self) -> None:
        """Start the sweep and the store listener."""
        store = self._coordinator.store
        self._unsubs.append(store.async_add_listener(self.async_schedule))
        self._unsubs.append(
            async_track_time_interval(
                self._hass, self._sweep, SWEEP_INTERVAL, cancel_on_shutdown=True
            )
        )
        self._unsubs.append(
            self._hass.bus.async_listen(
                er.EVENT_ENTITY_REGISTRY_UPDATED,
                self._on_list_rename,
                event_filter=_is_list_rename,
            )
        )
        self.async_schedule()

    @callback
    def async_stop(self) -> None:
        """Stop the listeners."""
        super().async_stop()
        if self._track is not None:
            self._track()
            self._track = None
        self._ask = set()
        self._ask_user({})

    @callback
    def _sweep(self, _now: Any) -> None:
        self.async_schedule()

    async def _on_list_rename(self, event: Event[Any]) -> None:
        # A pass that runs now writes the old id first.
        async with self._lock:
            old, new = event.data["old_entity_id"], event.data["entity_id"]
            self._renamed.pop(new, None)
            self._renamed[old] = new

            def key(item: tuple[str, str]) -> tuple[str, str]:
                return (new, item[1]) if item[0] == old else item

            self._absent = {key(k): v for k, v in self._absent.items()}
            self._shown = {key(k): v for k, v in self._shown.items()}
            self._seen = {key((k, ""))[0]: v for k, v in self._seen.items()}
            self._answers = {key(k): v for k, v in self._answers.items()}
            self._ask = set(map(key, self._ask))
            self._unseen = set(map(key, self._unseen))
            await self._coordinator.store.rename_wishlist_list(old, new)

    async def _read(self, entity_id: str) -> list[dict[str, Any]] | None:
        state = self._hass.states.get(entity_id)
        # The state of a list with no items yet is unknown, and the service then
        # gives an empty list.
        if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            return None
        if self._stopped:
            return None
        try:
            response = await self._hass.services.async_call(
                TODO_DOMAIN,
                "get_items",
                {},
                target={"entity_id": entity_id},
                blocking=True,
                return_response=True,
            )
        except FAILURES as err:
            _LOGGER.debug("Cannot read the list %s: %s", entity_id, err)
            return None
        block = (response or {}).get(entity_id)
        items = block.get("items") if isinstance(block, dict) else None
        return (
            [i for i in items if isinstance(i, dict)]
            if isinstance(items, list)
            else None
        )

    async def _refresh(self, entity_id: str) -> bool:
        """Make a list ask its server again. Return whether it did.

        The action gives no error when the update of an entity fails: then the entity is
        unavailable, or it does not report its state again.
        """
        for _ in range(REFRESHES):
            if self._stopped:
                return False
            before = self._hass.states.get(entity_id)
            # Home Assistant changes this on the same state object.
            reported = before.last_reported if before is not None else None
            try:
                async with asyncio.timeout(REFRESH_TIMEOUT):
                    await self._hass.services.async_call(
                        "homeassistant",
                        "update_entity",
                        {"entity_id": entity_id},
                        blocking=True,
                    )
            except FAILURES as err:
                _LOGGER.debug("Cannot refresh the list %s: %s", entity_id, err)
                return False
            state = self._hass.states.get(entity_id)
            if state is None or state.last_reported == reported:
                return False
        return True

    async def _read_list(
        self, entity_id: str, *, refresh: bool
    ) -> list[dict[str, Any]] | None:
        """The items of a list. With *refresh*, only a new answer counts."""
        if refresh and not await self._refresh(entity_id):
            return None
        return await self._read(entity_id)

    async def _call(self, plan: SyncPlan, op: RemoveOp | AddOp) -> bool:
        """Make the call of a step. Return whether it worked."""
        if self._stopped:
            return False
        if isinstance(op, RemoveOp):
            service, item = "remove_item", op.uid
        elif (
            not await self._coordinator.store.begin_wishlist_add(plan, op)
            or self._stopped
        ):
            return False
        else:
            service, item = "add_item", op.summary
        try:
            await self._hass.services.async_call(
                TODO_DOMAIN,
                service,
                {"item": item},
                target={"entity_id": op.entity_id},
                blocking=True,
            )
        except FAILURES as err:
            _LOGGER.debug("todo.%s on %s failed: %s", service, op.entity_id, err)
            return False
        return True

    async def _pass(self) -> PassResult:
        state = self._coordinator.store.state
        wanted = lists_to_read(state)
        self._follow(tuple(wanted))
        if not wanted:
            self._ask_user({})
            return PassResult()
        # Before the reads: an item must not be gone if this asked no list about it.
        now = monotonic()
        # Before it does what the user said, it looks 1 last time. An answer that comes
        # during the reads waits for the next pass, which does that.
        answers = dict(self._answers)
        refresh = lists_to_refresh(
            self._absent, now=now, asked=self._ask, unseen=self._unseen
        )
        refresh |= {entity_id for entity_id, _ in answers}
        lists = {
            entity_id: await self._read_list(entity_id, refresh=entity_id in refresh)
            for entity_id in wanted
        }
        if self._stopped:
            return PassResult()
        # An answer about a list that cannot be read waits for it.
        answers = {k: v for k, v in answers.items() if lists.get(k[0], []) is not None}
        for key in answers:
            del self._answers[key]
        template = resolve_string(self._hass.config.language, "item.summary")
        plan = plan_sync(
            self._coordinator.store.state,
            lists,
            template,
            now=now,
            absent=self._absent,
            shown=self._shown,
            read=self._seen,
            answers=answers,
        )
        self._absent, self._shown, self._seen = plan.absent, plan.shown, plan.read
        self._unseen = plan.unseen
        usable = todo_lists(self._hass)
        plan.keep([op for op in plan.calls(usable) if await self._call(plan, op)])
        if self._stopped:
            # The config entry unloaded during the pass. Its store is an old one.
            return PassResult()
        await self._coordinator.store.apply_wishlist_plan(plan)
        if self._stopped:
            return PassResult()
        marked = marked_items(self._coordinator.store.state, template)
        self._ask = (self._ask | plan.ask) & marked.keys()
        self._ask_user(marked)
        return PassResult(changed=not plan.empty)

    @callback
    def _ask_user(self, marked: dict[tuple[str, str], str]) -> None:
        """Ask about each list whose items are all gone, and take back old questions.

        *marked* has the text of each item. 1 repair issue for each list. It is not
        stored: after a restart, the marks in the document bring it back when a new
        answer of the list shows the same.

        Each signed-in user can read an issue, also one who is not an admin. So the
        issue names no list and no book: its id has a number, and ``repairs.py`` shows
        the rest.

        A user can ignore the issue, and then the books have no answer. Home Assistant
        hides an ignored issue until it is deleted, so a new book in the question makes
        the issue again.
        """
        gone: dict[str, set[tuple[str, str]]] = {}
        for key in (self._ask & marked.keys()) - self._answers.keys():
            gone.setdefault(key[0], set()).add(key)
        for entity_id in self._questions.keys() - gone.keys():
            old = self._questions.pop(entity_id)
            ir.async_delete_issue(self._hass, DOMAIN, old.issue_id)
        for entity_id, keys in gone.items():
            last = self._questions.get(entity_id) or Question(
                f"{ISSUE_BOOKS_GONE}_{next(self._numbers)}"
            )
            if keys - last.keys:
                ir.async_delete_issue(self._hass, DOMAIN, last.issue_id)
            self._questions[entity_id] = Question(
                last.issue_id,
                frozenset(keys),
                tuple(sorted(marked[key] for key in keys)),
            )
            ir.async_create_issue(
                self._hass,
                DOMAIN,
                last.issue_id,
                is_fixable=True,
                severity=ir.IssueSeverity.WARNING,
                translation_key=ISSUE_BOOKS_GONE,
            )

    @callback
    def async_question(
        self, issue_id: str
    ) -> tuple[frozenset[tuple[str, str]], dict[str, str]] | None:
        """The items in the question of an issue, and its texts. Only for an admin."""
        for entity_id, question in self._questions.items():
            if question.issue_id == issue_id:
                state = self._hass.states.get(entity_id)
                return question.keys, {
                    "list": state.name if state is not None else entity_id,
                    "books": "\n".join(f"- {_plain(text)}" for text in question.books),
                }
        return None

    async def async_answer(
        self, keys: Iterable[tuple[str, str]], *, buy_off: bool
    ) -> None:
        """Do what the user said about the items that the question showed them.

        Only for the items that are still gone in a new answer of the list. An item that
        went while the question was on the screen gets its own question.
        """
        asked = {key for now in self._questions.values() for key in now.keys}
        for entity_id, item in keys:
            # The list can have another entity id since the question was opened.
            while (entity_id, item) not in asked and entity_id in self._renamed:
                entity_id = self._renamed[entity_id]
            self._answers[(entity_id, item)] = buy_off
        await self.async_run()

    @callback
    def _follow(self, entity_ids: tuple[str, ...]) -> None:
        """Run a pass when a list in use changes state."""
        if entity_ids == self._tracked:
            return
        if self._track is not None:
            self._track()
            self._track = None
        self._tracked = entity_ids
        if not entity_ids:
            return

        @callback
        def _changed(_event: Event[Any]) -> None:
            self.async_schedule()

        self._track = async_track_state_change_event(
            self._hass, list(entity_ids), _changed
        )
