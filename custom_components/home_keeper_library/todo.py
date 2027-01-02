"""The ``To read`` to-do list of each person.

The items are the books with status ``want`` for the person. The summary is
``Title by Author`` and the uid is the book id.

* Completing an item sets the status to ``read``, with ``finished`` today.
* Adding an item by name gives a ``want`` row to the book with that title. If no
  book has that title, a new book with ``needs_details: true`` is added, and the
  lookup queue reads Open Library for it.
* Deleting an item removes the ``want`` row.

Home Assistant lets each user call the ``todo`` services on each list. So a
change must come from the user of the person, from an admin user or from Home
Assistant itself (no user). Other users get ``todo_not_allowed``. Assist calls the
methods with no service call and gives no user, and it can change each list. While the
person does not share their reading, the list is unavailable and has no items.
"""

from __future__ import annotations

import asyncio
from collections.abc import Coroutine
from contextvars import ContextVar
from typing import Any

from homeassistant.components.todo import (
    TodoItem,
    TodoItemStatus,
    TodoListEntity,
    TodoListEntityFeature,
)
from homeassistant.core import Context, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import LibraryConfigEntry, people
from .backend_i18n import resolve_string
from .const import DOMAIN
from .coordinator import LibraryCoordinator
from .entity import PersonEntity, async_track_people
from .models import LibraryError, book_summary, fold, may_change_to_read_list
from .projections import want_to_read
from .services import service_error


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LibraryConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the to-do list of each person."""
    coordinator = entry.runtime_data

    def _build(person: dict[str, Any]) -> list[TodoListEntity]:
        return [ToReadList(coordinator, person)]

    entry.async_on_unload(
        async_track_people(hass, coordinator, _build, async_add_entities)
    )


class _ServiceCall:
    """The context of 1 service call, which 1 method can take 1 time.

    ``Entity._context`` stays after the call, and the next call replaces it. So it
    does not show who calls a method.
    """

    def __init__(
        self, context: Context | None = None, reader: asyncio.Task[Any] | None = None
    ) -> None:
        self.context = context
        # This task made the call, and the method of the call runs in another one.
        self._reader = reader
        self._is_open = True

    @property
    def is_new(self) -> bool:
        """Whether Home Assistant did not set the context yet."""
        return self._is_open and self.context is None

    def take(self, task: asyncio.Task[Any] | None) -> Context | None:
        """Close the record. Return its context if *task* runs the method."""
        was_open, self._is_open = self._is_open, False
        if not was_open or (task is not None and task is self._reader):
            return None
        return self.context


# A task inherits this from the task that starts it, so 2 calls at the same time do not
# mix their users.
_CALL: ContextVar[_ServiceCall] = ContextVar(f"{DOMAIN}_to_read_call")


class ToReadList(PersonEntity, TodoListEntity):
    """The books that a person wants to read."""

    _attr_translation_key = "to_read"
    _attr_icon = "mdi:book-heart"
    _attr_supported_features = (
        TodoListEntityFeature.CREATE_TODO_ITEM
        | TodoListEntityFeature.UPDATE_TODO_ITEM
        | TodoListEntityFeature.DELETE_TODO_ITEM
    )

    def __init__(self, coordinator: LibraryCoordinator, person: dict[str, Any]) -> None:
        super().__init__(coordinator, person, "to_read")

    @callback
    def async_set_context(self, context: Context) -> None:
        """Keep the context for the method that the service call starts now.

        An older Home Assistant makes a call for 1 entity without
        ``async_request_call``. It starts the method in a new task and in the same
        step of the event loop. So the record closes after that step, and a method in
        the task of the call itself is a later caller, such as Assist after a read.
        """
        super().async_set_context(context)
        call = _CALL.get(None)
        if call is not None and call.is_new:
            call.context = context
            return
        call = _ServiceCall(context, asyncio.current_task())
        _CALL.set(call)
        self.hass.loop.call_soon(call.take, None)

    async def async_request_call[T](self, coro: Coroutine[Any, Any, T]) -> T:
        """Run a service call with its own record, and close the record after it."""

        async def run() -> T:
            call = _ServiceCall()
            _CALL.set(call)
            try:
                return await coro
            finally:
                call.take(None)

        return await super().async_request_call(run())

    async def _check_caller(self) -> None:
        """Refuse a service call from a user who is not the person or an admin.

        Call it before any other ``await``, because it uses the record of the call.
        """
        call = _CALL.get(None)
        context = call.take(asyncio.current_task()) if call is not None else None
        user_id = context.user_id if context is not None else None
        actor = await people.actor_for_user(self.hass, user_id)
        if may_change_to_read_list(
            self.person_id,
            is_service_call=context is not None,
            user_id=user_id,
            is_admin=actor.is_admin,
            caller=actor.person_id,
        ):
            return
        found = people.person(self.hass, self.person_id)
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="todo_not_allowed",
            translation_placeholders={
                "person": str(found["name"] if found else self.person_id)
            },
        )

    @property
    def todo_items(self) -> list[TodoItem]:
        if not self.available:
            return []
        template = resolve_string(self.hass.config.language, "item.summary")
        return [
            TodoItem(
                summary=book_summary(book, template),
                uid=book["id"],
                status=TodoItemStatus.NEEDS_ACTION,
            )
            for book in want_to_read(self.state_doc, self.person_id)
        ]

    async def async_create_todo_item(self, item: TodoItem) -> None:
        """Give the book with this title a ``want`` row, or add a new book."""
        await self._check_caller()
        summary = (item.summary or "").strip()
        if not summary:
            return
        store = self.coordinator.store
        template = resolve_string(self.hass.config.language, "item.summary")
        wanted = fold(summary)
        match = next(
            (
                book
                for book in store.state["books"].values()
                if wanted
                in (fold(book.get("title")), fold(book_summary(book, template)))
            ),
            None,
        )
        try:
            if match is None:
                match, _ = await store.add_book(
                    {"title": summary, "needs_details": True}
                )
                self.coordinator.lookup.async_enqueue(match["id"])
            await store.set_reading(match["id"], self.person_id, {"status": "want"})
        except LibraryError as err:
            raise service_error(err) from err

    async def async_update_todo_item(self, item: TodoItem) -> None:
        """A completed item sets the status to ``read``."""
        await self._check_caller()
        if item.uid is None or item.status != TodoItemStatus.COMPLETED:
            return
        try:
            await self.coordinator.store.set_reading(
                item.uid, self.person_id, {"status": "read"}
            )
        except LibraryError as err:
            raise service_error(err) from err

    async def async_delete_todo_items(self, uids: list[str]) -> None:
        """Remove the ``want`` row of each item."""
        await self._check_caller()
        store = self.coordinator.store
        for uid in uids:
            row = store.reading_row(self.person_id, uid)
            if row is None or row["status"] != "want":
                continue
            try:
                await store.set_reading(uid, self.person_id, {"status": "none"})
            except LibraryError as err:
                raise service_error(err) from err
