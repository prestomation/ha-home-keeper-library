"""Pure planner for the Home Keeper tasks of the loans.

A loan with ``add_task: true`` and a due date has 1 one-off task in Home Keeper.
The task holds ``source = {"home_keeper_library": {"loan_id": <id>}}``.
``loan_sync.py`` reads the tasks with ``home_keeper.list_tasks``, calls
:func:`plan_reconcile`, and applies the plan through the Home Keeper services
and the store. The contract is ``docs/INTEGRATING.md`` of Home Keeper.

* The linked task of a loan is the one with the id in ``hk_task_id``. Only that
  task can return the loan, because each user and each tool can add a task with
  the same source.
* An open loan that wants a task and has none gets 1. An open task of this config
  entry that already holds the loan id in its source is bound and not added again.
* A returned loan completes its open task.
* A task whose loan is deleted is deleted if this config entry made it, or if it was
  the linked task of that loan. Another task can belong to a document that the user
  restores later.
* A task that the user deletes in Home Keeper while the library runs is not
  added again: the event turns ``add_task`` off. A task that is gone for another
  reason, for example while Home Keeper was not loaded, is added again.

This module imports no Home Assistant code.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import Any

from .const import DOMAIN, ICON, NAME
from .models import is_open

SOURCE_KEY = DOMAIN

#: The most passes that start only because the pass before changed a loan. 3 are needed:
#: add a task, delete it because the user changed the loan at that moment, and clear the
#: link. A Home Keeper that lists no new task gets one in each pass, so no more than 3.
MAX_CHANGED = 3


@dataclass(frozen=True)
class AddTaskOp:
    """Add the task of a loan."""

    loan_id: str


@dataclass(frozen=True)
class BindTaskOp:
    """Record the id of the task that holds a loan."""

    loan_id: str
    task_id: str


@dataclass(frozen=True)
class CompleteTaskOp:
    """Complete the task of a returned loan."""

    task_id: str


@dataclass(frozen=True)
class DeleteTaskOp:
    """Delete a task whose loan does not exist or wants no task."""

    task_id: str


@dataclass(frozen=True)
class UpdateDueOp:
    """Move the due date of a task to the due date of its loan."""

    task_id: str
    due: str


@dataclass(frozen=True)
class ForgetTaskOp:
    """Clear the task id of a loan.

    ``disable`` also turns ``add_task`` off, so that the planner adds no other
    task. It is set when the user deleted the task in Home Keeper.
    """

    loan_id: str
    disable: bool = True


@dataclass(frozen=True)
class ReturnLoanOp:
    """The task of an open loan is completed: return the loan."""

    loan_id: str


LoanTaskOp = (
    AddTaskOp
    | BindTaskOp
    | CompleteTaskOp
    | DeleteTaskOp
    | ForgetTaskOp
    | ReturnLoanOp
    | UpdateDueOp
)


@dataclass
class LoanTaskPlan:
    """The steps of 1 reconcile pass."""

    adds: list[AddTaskOp] = field(default_factory=list)
    binds: list[BindTaskOp] = field(default_factory=list)
    completes: list[CompleteTaskOp] = field(default_factory=list)
    deletes: list[DeleteTaskOp] = field(default_factory=list)
    due_updates: list[UpdateDueOp] = field(default_factory=list)
    forgets: list[ForgetTaskOp] = field(default_factory=list)
    returns: list[ReturnLoanOp] = field(default_factory=list)
    #: The loan of each linked task that is not in the list. Home Keeper can tell later
    #: that the user deleted it. It is no step. See :class:`Deletions`.
    replaced: dict[str, str] = field(default_factory=dict, compare=False)

    @property
    def empty(self) -> bool:
        """Whether the plan has no step."""
        return not any(
            (
                self.adds,
                self.binds,
                self.completes,
                self.deletes,
                self.due_updates,
                self.forgets,
                self.returns,
            )
        )

    @property
    def changes_loans(self) -> bool:
        """Whether the next pass can have a step because of this plan."""
        return bool(self.adds or self.binds or self.deletes or self.returns)

    def steps(
        self, loans: Callable[[], dict[str, dict[str, Any]]]
    ) -> Iterator[LoanTaskOp]:
        """Each step, in the order to apply them.

        A user can change a loan while the caller applies a step. *loans* gives the
        loans of that moment, and a loan that wants no task now gets none.
        """
        yield from self.binds
        for add in self.adds:
            loan = loans().get(add.loan_id)
            if loan is not None and wants_task(loan):
                yield add
        yield from self.completes
        yield from self.deletes
        yield from self.due_updates
        yield from self.forgets
        yield from self.returns


def loan_id_of(task: dict[str, Any]) -> str | None:
    """The loan id in the source of a Home Keeper task, if it has one."""
    source = task.get("source")
    if not isinstance(source, dict):
        return None
    ours = source.get(SOURCE_KEY)
    if not isinstance(ours, dict):
        return None
    loan_id = ours.get("loan_id")
    return loan_id if isinstance(loan_id, str) and loan_id else None


def task_is_completed(task: dict[str, Any]) -> bool:
    """Whether a one-off task is completed: it has a completion and no due date."""
    return task.get("next_due") is None and bool(task.get("last_completed"))


def wants_task(loan: dict[str, Any]) -> bool:
    """Whether a loan needs a task now."""
    return bool(loan.get("add_task")) and is_open(loan) and bool(loan.get("due"))


def task_name_key(loan: dict[str, Any]) -> str:
    """The backend string key of the task name of a loan."""
    return (
        "loan_task.name_out" if loan.get("direction") == "out" else "loan_task.name_in"
    )


def add_task_payload(
    loan: dict[str, Any],
    *,
    name: str,
    completion_prompt: str,
    config_entry_id: str,
) -> dict[str, Any]:
    """The data of the ``home_keeper.add_task`` call for a loan."""
    return {
        "name": name,
        "recurrence_type": "one-off",
        "due": loan["due"],
        "source": {SOURCE_KEY: {"loan_id": loan["id"]}},
        "managed_by": {
            "integration": DOMAIN,
            "display_name": NAME,
            "icon": ICON,
            "config_entry_id": config_entry_id,
            "locked_fields": ["name", "recurrence_type"],
            "completion_prompt": completion_prompt,
        },
    }


def _is_from(task: dict[str, Any], entry_id: str) -> bool:
    """Whether the config entry *entry_id* of the library made the task."""
    managed_by = task.get("managed_by")
    return (
        isinstance(managed_by, dict) and managed_by.get("config_entry_id") == entry_id
    )


def loan_to_return(
    loans: dict[str, dict[str, Any]], event: dict[str, Any]
) -> str | None:
    """The open loan of a ``task_completed`` event, if the task is its linked one."""
    loan_id = _linked_loan(loans, event)
    return loan_id if loan_id is not None and is_open(loans[loan_id]) else None


class Deletions:
    """What the library knows about deleted tasks, for as long as Home Assistant runs.

    Home Keeper saves its file before it fires ``task_deleted``, so a pass or a reload
    of the library can come before the event. The caller keeps this object in a reload.
    """

    def __init__(self) -> None:
        #: The loans whose task the user deleted, until the document has that choice.
        self.refused: set[str] = set()
        #: The tasks that the library itself deletes now.
        self.own: set[str] = set()
        #: The loan of each linked task that was not in the list.
        self.replaced: dict[str, str] = {}
        self._done: set[str] = set()

    def forget(self) -> None:
        """Forget each choice, because the user removed the library.

        A call of the library can still run, so its tasks stay in ``own``.
        """
        self.refused.clear()
        self.replaced.clear()
        self._done.clear()

    def listed(
        self, loans: dict[str, dict[str, Any]], tasks: list[dict[str, Any]]
    ) -> None:
        """Note the tasks of a new list, before its plan."""
        ids = {task.get("id") for task in tasks}
        self.replaced = {
            task_id: loan_id
            for task_id, loan_id in self.replaced.items()
            if task_id not in ids and loan_id in loans
        }
        self._done = {t["id"] for t in tasks if t.get("id") and task_is_completed(t)}

    def note(
        self, loans: dict[str, dict[str, Any]], event: dict[str, Any], entry_id: str
    ) -> bool:
        """Note a ``task_deleted`` event. Return whether it is a choice of the user.

        The loan must want a task, and the deleted one must be its linked task, one that
        the library replaced, or a new one that has no link yet. An old task that was
        done is none of these.
        """
        task_id = event.get("task_id")
        if not isinstance(task_id, str) or task_id in self.own:
            return False
        is_new = self._is_new(loans, event, entry_id)
        loan_id = self.replaced.pop(task_id, None) or _linked_loan(loans, event)
        if loan_id is None and is_new:
            loan_id = loan_id_of(event)
        loan = loans.get(loan_id) if loan_id else None
        if loan_id is None or loan is None or not wants_task(loan):
            return False
        self.refused.add(loan_id)
        return True

    def _is_new(
        self, loans: dict[str, dict[str, Any]], event: dict[str, Any], entry_id: str
    ) -> bool:
        loan = loans.get(loan_id_of(event) or "") or {}
        link = loan.get("hk_task_id")
        return (
            bool(event.get("next_due"))
            and event["task_id"] not in self._done
            and _is_from(event, entry_id)
            and (not link or link in self.replaced)
        )


def _linked_loan(loans: dict[str, dict[str, Any]], event: dict[str, Any]) -> str | None:
    loan_id = loan_id_of(event)
    loan = loans.get(loan_id) if loan_id else None
    task_id = event.get("task_id")
    return loan_id if loan and task_id and loan.get("hk_task_id") == task_id else None


def _due_date(task: dict[str, Any]) -> str | None:
    value = task.get("due") or task.get("next_due")
    return value[:10] if isinstance(value, str) else None


def task_links(loans: dict[str, dict[str, Any]]) -> dict[str, str]:
    """The id of the linked task of each loan that has one."""
    return {
        key: loan["hk_task_id"] for key, loan in loans.items() if loan["hk_task_id"]
    }


def plan_reconcile(
    loans: dict[str, dict[str, Any]],
    tasks: list[dict[str, Any]],
    entry_id: str,
    links: dict[str, str],
) -> LoanTaskPlan:
    """The steps that make the Home Keeper tasks match the loans.

    *tasks* is each task in Home Keeper. *entry_id* is the config entry of the
    library. *links* is :func:`task_links` of each loan that the caller saw, also of
    the deleted ones.
    """
    # A task with no id cannot be bound, changed or deleted.
    by_id = {t["id"]: t for t in tasks if isinstance(t.get("id"), str) and t["id"]}
    plan = LoanTaskPlan()
    ours: dict[str, list[dict[str, Any]]] = {}
    for item in by_id.values():
        loan_id = loan_id_of(item)
        if loan_id is not None and _is_from(item, entry_id):
            ours.setdefault(loan_id, []).append(item)

    for loan_id in sorted(loans):
        loan = loans[loan_id]
        task_id = loan.get("hk_task_id")
        task: dict[str, Any] | None = by_id.get(task_id) if task_id else None
        if task is None:
            # There is no link, or the linked task is gone, for example while Home
            # Keeper was not loaded or after the user restored an older file. A
            # deletion while the library runs turns add_task off
            # (Deletions.note), but its event can come later.
            if task_id:
                plan.replaced[task_id] = loan_id
            task = next(
                (t for t in ours.get(loan_id, []) if not task_is_completed(t)), None
            )
            if task is not None:
                plan.binds.append(BindTaskOp(loan_id, task["id"]))
            elif wants_task(loan):
                plan.adds.append(AddTaskOp(loan_id))
                continue
            else:
                if task_id:
                    plan.forgets.append(ForgetTaskOp(loan_id, disable=False))
                continue
        if is_open(loan):
            if task_is_completed(task):
                plan.returns.append(ReturnLoanOp(loan_id))
            elif not wants_task(loan):
                # The next pass clears the link, if the task is gone then.
                plan.deletes.append(DeleteTaskOp(task["id"]))
            elif _due_date(task) != loan["due"]:
                plan.due_updates.append(UpdateDueOp(task["id"], loan["due"]))
        elif not task_is_completed(task):
            plan.completes.append(CompleteTaskOp(task["id"]))

    for loan_id, owned in sorted(ours.items()):
        if loan_id in loans:
            continue
        for task in owned:
            plan.deletes.append(DeleteTaskOp(task["id"]))
    for loan_id, task_id in sorted(links.items()):
        # The config entry before this one made this task.
        task = by_id.get(task_id) if loan_id not in loans else None
        if task is not None and not _is_from(task, entry_id):
            plan.deletes.append(DeleteTaskOp(task_id))
    return plan


__all__ = [
    "MAX_CHANGED",
    "AddTaskOp",
    "BindTaskOp",
    "CompleteTaskOp",
    "DeleteTaskOp",
    "Deletions",
    "ForgetTaskOp",
    "LoanTaskOp",
    "LoanTaskPlan",
    "ReturnLoanOp",
    "UpdateDueOp",
    "add_task_payload",
    "loan_id_of",
    "loan_to_return",
    "plan_reconcile",
    "task_is_completed",
    "task_links",
    "task_name_key",
    "wants_task",
]
