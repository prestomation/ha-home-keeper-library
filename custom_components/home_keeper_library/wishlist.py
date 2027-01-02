"""Pure planner for the wishlist to-do sync.

Each person can have a ``wishlist_todo``: an existing ``todo.*`` entity that an
admin selects. A wishlist book with ``buy: true`` and not ``bought`` puts 1 item
``Title by Author`` on the list of its person. ``wishlist_sync.py`` reads the
lists with ``todo.get_items``, calls :func:`plan_sync`, and applies the plan with
``todo.add_item`` and ``todo.remove_item`` and through the store.

The rules follow the shopping sync of Home Keeper (``shopping.py``):

* **The list holds what the wishlist wants bought now.** An item goes away when
  its book leaves the wishlist, when ``buy`` turns off, or when the person gets
  another list.
* **A completed item is never touched.** A completed item marks the book
  ``bought``. After that the sync leaves the item and the book alone.
* **An unreadable list is not an empty list.** The plan has no step for a list
  that the caller could not read, with 1 exception: if the person has another list
  now, the book goes there.
* **1 read does not say that an item is gone.** A list can load its items late, or
  lose them for a moment. An item is gone when each read for
  :data:`ABSENT_SECONDS` did not have it.
* ``todo.add_item`` returns no uid. An added item has only its list in the
  document until a read finds an open item with the same summary that no other
  book holds. The sync does not add it a second time.
* A call that fails, needs too long or is cancelled can still add the item. So
  :func:`begin_add` records the item as late before the call. If no read for
  :data:`ABSENT_SECONDS` finds a late item, the sync adds it again.
* If a bound item is gone from the list, ``buy`` turns off. The sync does not
  add the item again against the choice of the person who deleted it.
* An item that its book does not want is a row in ``todo_orphans``. The row stays
  there until the item is off the list. If no read found the item yet, the row has the
  text of the item until a read does.

The caller makes the calls of a plan, keeps only the steps that worked, and
writes the plan into the document with :func:`apply_plan`.

This module imports no Home Assistant code.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Container
from dataclasses import dataclass, field
from typing import Any

from .const import DOMAIN
from .models import SUMMARY_TEMPLATE, book_summary, person_settings

STATUS_COMPLETED = "completed"
#: An item that is not on its list for this many seconds is gone.
ABSENT_SECONDS = 600.0
#: The integrations with a list that is never a wishlist list. Their lists show what
#: a person wants to read or to watch, and a new item there adds a book or a movie.
EXCLUDED_PLATFORMS = (DOMAIN, "home_keeper_media")


@dataclass(frozen=True)
class AddOp:
    """Add an item to a list, and record that it is there."""

    book_id: str
    entity_id: str
    summary: str


@dataclass(frozen=True)
class BindOp:
    """Record the uid of the item that holds a book."""

    book_id: str
    entity_id: str
    uid: str


@dataclass(frozen=True)
class RemoveOp:
    """Remove the open item of an orphan row from its list, and forget the row."""

    entity_id: str
    uid: str


@dataclass(frozen=True)
class BoughtOp:
    """The item of a book is completed: mark the book bought."""

    book_id: str


@dataclass(frozen=True)
class UnbindOp:
    """Forget the item of a book.

    The item *uid* becomes an orphan. ``buy_off`` turns ``buy`` off in its place,
    because the item is gone.
    """

    book_id: str
    uid: str | None = None
    buy_off: bool = False


@dataclass(frozen=True)
class FindOrphanOp:
    """Record the uid of the item of an orphan row that has only its text."""

    entity_id: str
    summary: str
    uid: str


@dataclass(frozen=True)
class DropOrphanOp:
    """Forget an orphan row, because its item is gone or completed.

    A row that no read found has its text in place of a uid.
    """

    entity_id: str
    uid: str | None
    summary: str | None = None


@dataclass
class SyncPlan:
    """The steps of 1 sync pass."""

    adds: list[AddOp] = field(default_factory=list)
    binds: list[BindOp] = field(default_factory=list)
    removes: list[RemoveOp] = field(default_factory=list)
    bought: list[BoughtOp] = field(default_factory=list)
    unbinds: list[UnbindOp] = field(default_factory=list)
    find_orphans: list[FindOrphanOp] = field(default_factory=list)
    drop_orphans: list[DropOrphanOp] = field(default_factory=list)
    #: The items that were not on their list, with the time of the first such read.
    #: It is no step. The caller gives it to the next plan.
    absent: dict[tuple[str, str], float] = field(default_factory=dict)
    #: The wishlist entry of each book at the time of the plan. It is no step.
    entries: dict[str, dict[str, Any]] = field(default_factory=dict, compare=False)

    @property
    def empty(self) -> bool:
        """Whether the plan has no step."""
        return not (
            self.adds
            or self.binds
            or self.removes
            or self.bought
            or self.unbinds
            or self.find_orphans
            or self.drop_orphans
        )

    def calls(self, usable: Container[str]) -> list[RemoveOp | AddOp]:
        """The steps that are a call to a list, in the order to make them.

        *usable* has the lists that can get an item. A person can have another one
        from before, when the library accepted each list.
        """
        return [*self.removes, *(op for op in self.adds if op.entity_id in usable)]

    def keep(self, done: Container[RemoveOp | AddOp]) -> None:
        """Keep only the calls that worked. A later pass tries the other ones again."""
        self.removes = [op for op in self.removes if op in done]
        self.adds = [op for op in self.adds if op in done]


def is_wishlist_platform(platform: str | None) -> bool:
    """Whether a list of this integration can be the wishlist list of a person."""
    return platform not in EXCLUDED_PLATFORMS


def target_list(state: dict[str, Any], book: dict[str, Any]) -> str | None:
    """The list that the item of a wishlist book belongs on, or None."""
    entry = book.get("wishlist")
    if not entry or not entry.get("buy") or entry.get("bought"):
        return None
    target = person_settings(state["people"], entry["person_id"])["wishlist_todo"]
    return target if isinstance(target, str) else None


def lists_to_read(state: dict[str, Any]) -> list[str]:
    """Every list that a sync pass reads, sorted."""
    wanted: set[str] = set()
    for book in state["books"].values():
        if target := target_list(state, book):
            wanted.add(target)
        entry = book.get("wishlist") or {}
        if entry.get("todo_entity"):
            wanted.add(entry["todo_entity"])
    for orphan in state.get("todo_orphans", []):
        wanted.add(orphan["entity_id"])
    return sorted(wanted)


def _find(items: list[dict[str, Any]], uid: str | None) -> dict[str, Any] | None:
    return next((item for item in items if uid and item.get("uid") == uid), None)


def _find_summary(
    items: list[dict[str, Any]],
    summary: str,
    entity_id: str,
    claimed: set[tuple[str, str]],
) -> str | None:
    """The uid of the open item with this summary that no other book holds."""
    for item in items:
        uid = item.get("uid")
        if (
            item.get("summary") == summary
            and _is_open(item)
            and isinstance(uid, str)
            and uid
            and (entity_id, uid) not in claimed
        ):
            return uid
    return None


def _is_open(item: dict[str, Any]) -> bool:
    return item.get("status") != STATUS_COMPLETED


def plan_sync(
    state: dict[str, Any],
    lists: dict[str, list[dict[str, Any]] | None],
    template: str = SUMMARY_TEMPLATE,
    *,
    now: float,
    absent: dict[tuple[str, str], float],
) -> SyncPlan:
    """The steps that make the lists match the wishlist.

    *lists* maps an entity id to its items from ``todo.get_items``, or to None if
    the list could not be read. *template* is the item text template. *now* is a
    time in seconds that only goes up, and *absent* is from the plan before.
    """
    plan = SyncPlan()

    def is_gone(entity_id: str, key: str) -> bool:
        # *key* is the uid of the item, or the id of the book if no read found it.
        since = absent.get((entity_id, key), now)
        if now - since >= ABSENT_SECONDS:
            return True
        plan.absent[(entity_id, key)] = since
        return False

    orphans = {(o["entity_id"], o["uid"]) for o in state.get("todo_orphans", [])}
    # The items that a book holds. A summary never takes one of them.
    held: set[tuple[str, str]] = set()
    for book in state["books"].values():
        entry = book.get("wishlist") or {}
        if entry.get("todo_uid") and entry.get("todo_entity"):
            held.add((entry["todo_entity"], entry["todo_uid"]))

    def order(book_id: str) -> tuple[bool, bool, str]:
        # A book with a link goes first. Another book with the same summary then
        # cannot take the item that was added for it. A late item maybe never comes, so
        # its book goes after the ones whose call worked.
        entry = state["books"][book_id].get("wishlist") or {}
        return not entry.get("todo_entity"), bool(entry.get("todo_late")), book_id

    for book_id in sorted(state["books"], key=order):
        book = state["books"][book_id]
        entry = book.get("wishlist") or {}
        target = target_list(state, book)
        linked = entry.get("todo_entity")
        entity_id = linked or target
        if entity_id is None:
            continue
        plan.entries[book_id] = dict(entry)
        uid = entry.get("todo_uid")
        items = lists.get(entity_id)
        if items is None:
            if target not in (None, entity_id):
                # The person has another list now, and this one can be gone for good.
                plan.unbinds.append(UnbindOp(book_id, uid))
            continue
        # The title of the book can change before a read finds the added item.
        summary = entry.get("todo_summary") or book_summary(book, template)
        # A book with no item takes an orphan back. An added item is not an orphan.
        claimed = held | orphans if linked else held
        if not uid and (found := _find_summary(items, summary, entity_id, claimed)):
            uid = found
            held.add((entity_id, found))
            if target == entity_id:
                plan.binds.append(BindOp(book_id, entity_id, found))
        item = _find(items, uid)
        if target != entity_id:
            plan.unbinds.append(UnbindOp(book_id, uid))
        elif item is not None:
            if not _is_open(item):
                plan.bought.append(BoughtOp(book_id))
        elif not linked:
            plan.adds.append(AddOp(book_id, entity_id, summary))
        elif is_gone(entity_id, uid or book_id):
            # An item that a read found is not late. Version 0.5.0b3 can leave the mark.
            buy_off = bool(uid) or not entry.get("todo_late")
            plan.unbinds.append(UnbindOp(book_id, buy_off=buy_off))

    unseen = Counter(
        (o["entity_id"], o["summary"]) for o in state["todo_orphans"] if not o["uid"]
    )
    for orphan in state["todo_orphans"]:
        entity_id, uid = orphan["entity_id"], orphan["uid"]
        items = lists.get(entity_id)
        if items is None or (entity_id, uid) in held:
            continue
        if not uid:
            summary = orphan["summary"]
            found = _find_summary(items, summary, entity_id, held | orphans)
            if found:
                orphans.add((entity_id, found))
                plan.find_orphans.append(FindOrphanOp(entity_id, summary, found))
            # The time starts again when the number of these rows changes.
            elif is_gone(entity_id, f"{unseen[(entity_id, summary)]} {summary}"):
                plan.drop_orphans.append(DropOrphanOp(entity_id, None, summary))
            continue
        item = _find(items, uid)
        if item is not None and _is_open(item):
            plan.removes.append(RemoveOp(entity_id, uid))
        elif item is not None or is_gone(entity_id, uid):
            plan.drop_orphans.append(DropOrphanOp(entity_id, uid))
    return plan


def orphan_item(state: dict[str, Any], entry: dict[str, Any] | None) -> None:
    """Add the to-do item of a wishlist entry to the orphans of *state*.

    An item that no read found yet has no uid. Its row then has the text of the item,
    and 2 books can have the same text.
    """
    if not entry or not entry.get("todo_entity"):
        return
    row = {"entity_id": entry["todo_entity"], "uid": entry.get("todo_uid")}
    if row["uid"]:
        if row not in state["todo_orphans"]:
            state["todo_orphans"].append(row)
    elif entry.get("todo_summary"):
        state["todo_orphans"].append({**row, "summary": entry["todo_summary"]})


def begin_add(state: dict[str, Any], plan: SyncPlan, op: AddOp) -> bool:
    """Record in *state* that the next call adds an item.

    Return False, with no change, if the wishlist entry changed after the plan.
    """
    entry = (state["books"].get(op.book_id) or {}).get("wishlist")
    if not entry or plan.entries.get(op.book_id) != entry:
        return False
    entry.update(_late_link(op))
    return True


def _late_link(op: AddOp) -> dict[str, Any]:
    link = {"todo_entity": op.entity_id, "todo_uid": None, "todo_summary": op.summary}
    return {**link, "todo_late": True}


def apply_plan(state: dict[str, Any], plan: SyncPlan) -> list[str]:
    """Write a plan into *state*. Return the ids of the books that a user sees change.

    Each step in ``adds`` and ``removes`` is a call that worked. The document can
    be different from the one of the plan, because a user can change it during a
    call. A step for a book with another wishlist entry now has no effect, and the next
    pass plans it again. :func:`begin_add` recorded each item that was added.
    """
    changed: list[str] = []
    # The orphan rows that have no more use.
    dropped: set[tuple[str, str]] = set()

    def entry_of(book_id: str) -> dict[str, Any]:
        return (state["books"].get(book_id) or {}).get("wishlist") or {}

    def planned_entry(book_id: str) -> dict[str, Any]:
        entry = entry_of(book_id)
        return entry if plan.entries.get(book_id) == entry else {}

    for add in plan.adds:
        entry = entry_of(add.book_id)
        if _late_link(add).items() <= entry.items():
            del entry["todo_late"]
    for bind in plan.binds:
        if entry := planned_entry(bind.book_id):
            _unlink(entry)
            entry.update(todo_entity=bind.entity_id, todo_uid=bind.uid)
            dropped.add((bind.entity_id, bind.uid))
    for bought in plan.bought:
        if entry := planned_entry(bought.book_id):
            entry.update(bought=True, buy=False)
            _unlink(entry)
            changed.append(bought.book_id)
    for unbind in plan.unbinds:
        entry = planned_entry(unbind.book_id)
        if not entry:
            continue
        if unbind.buy_off:
            if entry.get("buy"):
                entry["buy"] = False
                changed.append(unbind.book_id)
        else:
            orphan_item(state, {**entry, "todo_uid": unbind.uid})
        _unlink(entry)
    for find in plan.find_orphans:
        row = _unseen_row(state, find.entity_id, find.summary)
        if row is not None:
            del row["summary"]
            row["uid"] = find.uid
    dropped |= {(op.entity_id, op.uid) for op in plan.removes}
    for drop in plan.drop_orphans:
        if drop.uid:
            dropped.add((drop.entity_id, drop.uid))
        elif row := _unseen_row(state, drop.entity_id, drop.summary):
            state["todo_orphans"].remove(row)
    state["todo_orphans"] = [
        row
        for row in state["todo_orphans"]
        if (row["entity_id"], row["uid"]) not in dropped
    ]
    return changed


def _unlink(entry: dict[str, Any]) -> None:
    entry.update(todo_entity=None, todo_uid=None)
    for key in ("todo_summary", "todo_late"):
        entry.pop(key, None)


def _unseen_row(
    state: dict[str, Any], entity_id: str, summary: str | None
) -> dict[str, Any] | None:
    """An orphan row with no uid and with this text."""
    row: dict[str, Any]
    for row in state["todo_orphans"]:
        if not row["uid"] and (row["entity_id"], row["summary"]) == (
            entity_id,
            summary,
        ):
            return row
    return None


def rename_list(state: dict[str, Any], old: str, new: str) -> tuple[bool, list[str]]:
    """Follow a to-do list that has another entity id now.

    Return whether *state* changed, and the ids of the persons with that list.
    """
    persons = [
        person_id
        for person_id, settings in state["people"].items()
        if settings.get("wishlist_todo") == old
    ]
    for person_id in persons:
        state["people"][person_id]["wishlist_todo"] = new
    rows = [
        entry
        for book in state["books"].values()
        if (entry := book.get("wishlist") or {}).get("todo_entity") == old
    ]
    for entry in rows:
        entry["todo_entity"] = new
    orphans = [row for row in state["todo_orphans"] if row["entity_id"] == old]
    for row in orphans:
        row["entity_id"] = new
    return bool(persons or rows or orphans), persons


__all__ = [
    "ABSENT_SECONDS",
    "AddOp",
    "BindOp",
    "BoughtOp",
    "DropOrphanOp",
    "FindOrphanOp",
    "RemoveOp",
    "SyncPlan",
    "UnbindOp",
    "apply_plan",
    "begin_add",
    "is_wishlist_platform",
    "lists_to_read",
    "orphan_item",
    "plan_sync",
    "rename_list",
    "target_list",
]
