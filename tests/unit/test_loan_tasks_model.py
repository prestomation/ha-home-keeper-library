"""A model test of the loan tasks: the real planner against a simple Home Keeper.

Hypothesis mixes the steps of a user, of Home Keeper and of another tool. The sync
runs as ``loan_sync.py`` does, after 1 step or after many: it can wait, Home Keeper
can be off or refuse each call, and a user can change a loan during a pass. After it,
the loans and the tasks must fit.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, timedelta
from typing import Any

import ex.loan_tasks as lt
import ex.models as m
import ex.passes as p
from hypothesis import settings
from hypothesis import strategies as st
from hypothesis.stateful import (
    RuleBasedStateMachine,
    initialize,
    invariant,
    precondition,
    rule,
)

DAY = date(2026, 10, 5)
DAYS = st.integers(0, 5)
PICK = st.integers(0, 20)
CALLS = st.integers(0, 3)
CHANGES = st.sampled_from(
    ["due", "due", "return", "delete", "complete the task", "delete the task"]
)


class LoanTasks(RuleBasedStateMachine):
    """The document, the tasks of Home Keeper, and what a user expects."""

    def __init__(self) -> None:
        super().__init__()
        self.today = DAY
        self.loans: dict[str, dict[str, Any]] = {}
        self.tasks: dict[str, dict[str, Any]] = {}
        # The tasks that the library did not make, as the other tool left them.
        self.foreign: dict[str, dict[str, Any]] = {}
        # The loans that a user ended, and the ones that a user wants no task for.
        self.ended: set[str] = set()
        self.refused: set[str] = set()
        self.backup: tuple[Any, ...] = ({}, set(), set())
        self.ids = 0
        # The sync does not run now, and it did not see the last steps.
        self.waits = False
        self.home_keeper_is_off = False
        self.home_keeper_refuses = False
        self.behind = False
        # The config entry of the library. A remove and a new setup give another one.
        self.entry = "entry"
        self.links: dict[str, str] = {}
        # It stays over a reload of the library.
        self.deletions = lt.Deletions()
        # The config entry reloads now.
        self.reloads = False
        # The deletions that Home Keeper still has to tell. It saves its file first.
        self.events: list[dict[str, Any]] = []
        self.passes = p.Passes(lt.MAX_CHANGED)
        # A user makes this change after so many calls of the sync.
        self.during: Callable[[], None] | None = None
        self.during_in = 0

    # ── The sync of ``loan_sync.py`` ─────────────────────────────────────────

    def _new_id(self, kind: str) -> str:
        self.ids += 1
        return f"{kind}{self.ids:03}"

    def _return(self, loan_id: str) -> None:
        today = self.today.isoformat()
        self.loans[loan_id] = m.return_loan(self.loans[loan_id], None, today=today)

    def _event(self, task: dict[str, Any]) -> dict[str, Any]:
        keys = ("source", "managed_by", "next_due")
        return {"task_id": task["id"], **{key: task.get(key) for key in keys}}

    def _delete_task(self, task_id: str) -> None:
        self._note_deleted(self._event(self.tasks.pop(task_id)))

    def _note_deleted(self, event: dict[str, Any]) -> None:
        """The event of a deletion, as in ``loan_sync.LoanSync.note_deleted``."""
        is_choice = self.deletions.note(self.loans, event, self.entry)
        if is_choice and not self.reloads:
            self._save_refusals()
            self.passes.request()

    def _save_refusals(self) -> None:
        while self.deletions.refused:
            if loan := self.loans.get(self.deletions.refused.pop()):
                loan.update(hk_task_id=None, add_task=False)

    def _tell_the_late_deletions(self) -> None:
        events, self.events = self.events, []
        for event in events:
            self._note_deleted(event)

    def _wait_for_an_answer(self) -> None:
        """A user can change something while a call runs."""
        if self.during is not None and self.during_in == 0:
            change, self.during = self.during, None
            change()
        self.during_in -= 1

    def _do(self, op: lt.LoanTaskOp) -> bool:
        """Apply a step. Return whether Home Keeper refused it."""
        calls = (lt.AddTaskOp, lt.CompleteTaskOp, lt.DeleteTaskOp, lt.UpdateDueOp)
        if isinstance(op, calls) and self.home_keeper_refuses:
            self._wait_for_an_answer()
            return True
        match op:
            case lt.BindTaskOp():
                self._link(op.loan_id, op.task_id)
            case lt.AddTaskOp():
                assert lt.wants_task(self.loans[op.loan_id])
                payload = lt.add_task_payload(
                    self.loans[op.loan_id],
                    name="n",
                    completion_prompt="p",
                    config_entry_id=self.entry,
                )
                self._wait_for_an_answer()
                task_id = self._add_task(payload)
                self._wait_for_an_answer()
                self._link(op.loan_id, task_id)
            case lt.CompleteTaskOp():
                self._wait_for_an_answer()
                if op.task_id not in self.tasks:
                    return True
                self._complete_task(op.task_id)
            case lt.DeleteTaskOp():
                self.deletions.own.add(op.task_id)
                self._wait_for_an_answer()
                if op.task_id in self.tasks:
                    self._delete_task(op.task_id)
                self.deletions.own.discard(op.task_id)
            case lt.UpdateDueOp():
                self._wait_for_an_answer()
                if op.task_id not in self.tasks:
                    return True
                self.tasks[op.task_id].update(due=op.due, next_due=op.due)
            case lt.ForgetTaskOp():
                if op.loan_id in self.loans:
                    self.loans[op.loan_id]["hk_task_id"] = None
            case lt.ReturnLoanOp():
                if op.loan_id in self.loans and m.is_open(self.loans[op.loan_id]):
                    self._return(op.loan_id)
        return False

    def _link(self, loan_id: str, task_id: str) -> None:
        if loan := self.loans.get(loan_id):
            loan["hk_task_id"] = task_id

    def _plan(self) -> lt.LoanTaskPlan:
        self.links.update(lt.task_links(self.loans))
        tasks = m.clone(list(self.tasks.values()))
        self._wait_for_an_answer()
        self.deletions.listed(self.loans, tasks)
        return lt.plan_reconcile(self.loans, tasks, self.entry, self.links)

    def _sync(self) -> None:
        self.passes.start_run()
        step = p.Next.PASS
        while step is p.Next.PASS:
            self.passes.begin()
            self._save_refusals()
            plan = self._plan()
            self.deletions.replaced |= plan.replaced
            refused = [self._do(op) for op in plan.steps(lambda: self.loans)]
            step = self.passes.end(p.PassResult(plan.changes_loans, any(refused)))
        self.during = None
        self.behind = step is p.Next.RETRY
        assert self._plan().empty or self.behind

    def _changed(self) -> None:
        if self.waits or self.home_keeper_is_off:
            self.behind = True
        else:
            self._sync()

    # ── Home Keeper ──────────────────────────────────────────────────────────

    def _add_task(self, payload: dict[str, Any]) -> str:
        task_id = self._new_id("t")
        due = payload["due"]
        task = {**payload, "id": task_id, "next_due": due, "last_completed": None}
        self.tasks[task_id] = task
        return task_id

    def _complete_task(self, task_id: str) -> None:
        self.tasks[task_id].update(next_due=None, last_completed="2026-10-05T12:00")

    def _pick(self, records: dict[str, Any], index: int) -> str:
        return sorted(records)[index % len(records)]

    def _expect_end(self, task_id: str) -> None:
        for loan_id, loan in self.loans.items():
            if loan["hk_task_id"] == task_id:
                self.ended.add(loan_id)

    # ── The steps ────────────────────────────────────────────────────────────

    @initialize(start=DAYS, due=DAYS)
    def start_with_a_loan(self, start: int, due: int) -> None:
        self.lend(start, due)

    @rule(start=DAYS, due=st.none() | DAYS)
    def lend(self, start: int, due: int | None) -> None:
        started = self.today + timedelta(days=start)
        data = {
            "direction": "out",
            "book_id": "b",
            "copy_id": "c",
            "party": "Zed",
            "started": started,
            "due": None if due is None else started + timedelta(days=due),
        }
        loan = m.build_loan(data, today=self.today.isoformat())
        loan["id"] = self._new_id("l")
        self.loans[loan["id"]] = loan
        self._changed()

    @precondition(lambda self: self.loans)
    @rule(index=PICK)
    def return_a_loan(self, index: int) -> None:
        loan_id = self._pick(self.loans, index)
        if m.is_open(self.loans[loan_id]):
            self._return(loan_id)
        self.ended.add(loan_id)
        self._changed()

    @precondition(lambda self: self.loans)
    @rule(index=PICK, due=st.none() | DAYS)
    def change_the_due_date(self, index: int, due: int | None) -> None:
        loan_id = self._pick(self.loans, index)
        start = date.fromisoformat(self.loans[loan_id]["started"])
        day = None if due is None else start + timedelta(days=due)
        self.loans[loan_id], _ = m.update_loan(self.loans[loan_id], {"due": day})
        self._changed()

    @precondition(lambda self: self.loans)
    @rule(index=PICK)
    def delete_a_loan(self, index: int) -> None:
        loan = self.loans.pop(self._pick(self.loans, index))
        self._changed()
        # Also a task that the library made before a remove and a new setup.
        assert self.behind or loan["hk_task_id"] not in self.tasks

    def _change_during_the_sync(
        self, calls: int, index: int, change: str, due: int
    ) -> None:
        def during() -> None:
            if not self.loans:
                return
            if change.endswith("the task"):
                self._change_a_task_during_the_sync(index, change)
                return
            self.passes.request()
            loan_id = self._pick(self.loans, index)
            loan = self.loans[loan_id]
            if change == "delete":
                del self.loans[loan_id]
            elif change == "return":
                self.ended.add(loan_id)
                if m.is_open(loan):
                    self._return(loan_id)
            else:
                day = date.fromisoformat(loan["started"]) + timedelta(days=due)
                self.loans[loan_id], _ = m.update_loan(loan, {"due": day})

        self.during, self.during_in = during, calls

    def _change_a_task_during_the_sync(self, index: int, change: str) -> None:
        """The loan can have no link to the task yet."""
        open_tasks = {
            task_id: task
            for task_id, task in self.tasks.items()
            if self._is_own(task) and not lt.task_is_completed(task)
        }
        if not open_tasks:
            return
        task_id = self._pick(open_tasks, index)
        event = self._event(self.tasks[task_id])
        loan_id = str(lt.loan_id_of(event))
        loan = self.loans.get(loan_id)
        if loan is not None and change == "complete the task":
            self.ended.add(loan_id)
        elif loan is not None and lt.wants_task(loan):
            self.refused.add(loan_id)
        if change == "delete the task":
            self._delete_task(task_id)
            return
        self._complete_task(task_id)
        if returned := lt.loan_to_return(self.loans, event):
            self._return(returned)
            self.passes.request()
        elif loan is not None:
            self.passes.request()

    @precondition(lambda self: self.loans)
    @rule(index=PICK, due=st.none() | DAYS, calls=CALLS, change=CHANGES, new_due=DAYS)
    def change_a_loan_2_times(
        self, index: int, due: int | None, calls: int, change: str, new_due: int
    ) -> None:
        """The second change comes while the sync applies the first one."""
        self._change_during_the_sync(calls, index, change, new_due)
        self.change_the_due_date(index, due)
        # The sync waits, or it made fewer calls.
        self.during = None

    @rule(dues=st.tuples(DAYS, DAYS), calls=CALLS, index=PICK, change=CHANGES)
    def lend_2_books_and_change_a_loan(
        self, dues: tuple[int, int], calls: int, index: int, change: str
    ) -> None:
        """The sync adds 2 tasks, and a loan changes between the 2 calls."""
        waits, self.waits = self.waits, True
        for due in dues:
            self.lend(0, due)
        self.waits = waits
        self._change_during_the_sync(calls, index, change, 1)
        self._changed()
        self.during = None

    @rule()
    def the_sync_waits(self) -> None:
        self.waits = True

    @rule()
    def the_sync_runs(self) -> None:
        self.waits = False
        self._changed()

    @rule()
    def home_keeper_goes_off(self) -> None:
        self.home_keeper_is_off = True

    @rule()
    def home_keeper_refuses_each_call(self) -> None:
        self.home_keeper_refuses = True

    @rule()
    def home_keeper_goes_on(self) -> None:
        self.home_keeper_is_off = self.home_keeper_refuses = False
        self._changed()

    @precondition(lambda self: self.tasks and not self.home_keeper_is_off)
    @rule(index=PICK, running=st.booleans())
    def a_user_completes_a_task(self, index: int, running: bool) -> None:
        """With *running* false, the library sees it only at its next start."""
        task_id = self._pick(self.tasks, index)
        self._expect_end(task_id)
        self._complete_task(task_id)
        if task_id in self.foreign:
            self.foreign[task_id] = dict(self.tasks[task_id])
        event = self._event(self.tasks[task_id])
        if running and (loan_id := lt.loan_to_return(self.loans, event)):
            self._return(loan_id)
        self._changed()

    @precondition(lambda self: self.tasks and not self.home_keeper_is_off)
    @rule(index=PICK, running=st.booleans())
    def a_user_deletes_a_task(self, index: int, running: bool) -> None:
        """A task that goes away while the library does not run comes back."""
        task_id = self._pick(self.tasks, index)
        self.foreign.pop(task_id, None)
        for loan_id, loan in self.loans.items():
            # Nobody saw the completion of this task.
            if loan["hk_task_id"] == task_id and m.is_open(loan):
                self.ended.discard(loan_id)
        if running:
            task = self.tasks[task_id]
            is_new = self._is_own(task) and not lt.task_is_completed(task)
            for loan_id, loan in self.loans.items():
                # Or the library knows that the loan has no link to its new task yet.
                no_link = {None, *self.deletions.replaced}
                is_its = is_new and lt.loan_id_of(task) == loan_id
                if lt.wants_task(loan) and (
                    loan["hk_task_id"] == task_id
                    or (is_its and loan["hk_task_id"] in no_link)
                ):
                    self.refused.add(loan_id)
            self._delete_task(task_id)
        else:
            del self.tasks[task_id]
        self._changed()

    @precondition(lambda self: self.tasks and not self.home_keeper_is_off)
    @rule(index=PICK, passes=st.integers(0, 3), calls=CALLS, reloads=st.booleans())
    def home_keeper_tells_of_a_deletion_late(
        self, index: int, passes: int, calls: int, reloads: bool
    ) -> None:
        """The list lacks the task first, and a pass can add a new one.

        With *reloads*, the event comes while the library reloads after that pass.
        """
        task_id = self._pick(self.tasks, index)
        event = self._event(self.tasks[task_id])
        loan = self.loans.get(str(lt.loan_id_of(event)))
        if loan is None or loan["hk_task_id"] != task_id or not lt.wants_task(loan):
            return
        if lt.task_is_completed(self.tasks[task_id]):
            return
        del self.tasks[task_id]
        self.events.append(event)
        self.refused.add(loan["id"])
        if passes:
            # The event comes between 2 calls of the last pass, or after it.
            late, self.behind = self.behind, True
            for left in reversed(range(passes)):
                if not left and not reloads:
                    self.during, self.during_in = self._tell_the_late_deletions, calls
                if not self.waits:
                    self._sync()
            self.during = None
            self.behind = self.behind or late
        self.reloads = reloads
        self._tell_the_late_deletions()
        if reloads:
            self.links = {}
            self.reloads = False
            self._save_refusals()
        self._changed()

    @precondition(lambda self: self.loans and not self.behind)
    @rule(index=PICK, linked=st.booleans())
    def a_user_deletes_an_old_done_task(self, index: int, linked: bool) -> None:
        """The task of a loan that is open again is no refusal of its new task."""
        loan_id = self._pick(self.loans, index)
        loan = self.loans[loan_id]
        linked_before = loan["hk_task_id"]
        source = {lt.SOURCE_KEY: {"loan_id": loan_id}}
        managed_by = {"config_entry_id": self.entry}
        old = self._add_task(
            {"due": "2026-12-24", "source": source, "managed_by": managed_by}
        )
        self._complete_task(old)
        if not linked and self._is_own(
            self.tasks.get(loan["hk_task_id"], self.tasks[old])
        ):
            # The library stopped before it saved the link to the new task.
            loan["hk_task_id"] = None
        self._delete_task(old)
        self._changed()
        if loan["hk_task_id"] != linked_before:
            # A backup from before can know the task of an older installation.
            self.backup = m.clone((self.loans, self.ended, self.refused))

    @precondition(lambda self: not self.home_keeper_is_off)
    @rule(
        index=PICK,
        known=st.booleans(),
        done=st.booleans(),
        entry=st.sampled_from([None, "entry of a second installation"]),
    )
    def another_tool_adds_a_task(
        self, index: int, known: bool, done: bool, entry: str | None
    ) -> None:
        loan_id = self._pick(self.loans, index) if known and self.loans else "gone"
        source = {lt.SOURCE_KEY: {"loan_id": loan_id}}
        managed_by = {"config_entry_id": entry} if entry else None
        task_id = self._add_task(
            {"due": "2026-12-24", "source": source, "managed_by": managed_by}
        )
        if done:
            self._complete_task(task_id)
        self.foreign[task_id] = dict(self.tasks[task_id])
        self._changed()

    @rule(days=DAYS)
    def days_pass_and_the_library_starts_again(self, days: int) -> None:
        self.today += timedelta(days=days)
        self.waits = False
        self.links = {}
        self.deletions = lt.Deletions()
        self._changed()

    @precondition(lambda self: not self.behind)
    @rule()
    def the_user_removes_and_adds_the_library(self) -> None:
        """The document stays, and the tasks have the id of the old config entry."""
        self.entry = self._new_id("entry")
        self.links = {}
        self._changed()

    @precondition(lambda self: self.loans and not self.behind)
    @rule(index=PICK, done=st.booleans())
    def the_library_stops_before_it_saves_a_link(self, index: int, done: bool) -> None:
        """The task is there, and the document does not know it."""
        loan = self.loans[self._pick(self.loans, index)]
        if loan["hk_task_id"] and not self._is_own(self.tasks[loan["hk_task_id"]]):
            return
        task_id, loan["hk_task_id"] = loan["hk_task_id"], None
        if done and task_id in self.tasks:
            self._complete_task(task_id)
        self._changed()
        # A backup from before can know the completed task. The loan then ends, and
        # its second task stays.
        self.backup = m.clone((self.loans, self.ended, self.refused))

    @precondition(lambda self: not self.behind)
    @rule()
    def make_a_backup(self) -> None:
        self.backup = m.clone((self.loans, self.ended, self.refused))

    @rule()
    def restore_the_backup(self) -> None:
        self.loans, self.ended, self.refused = m.clone(self.backup)
        self.links = {}
        self.deletions = lt.Deletions()
        for task in self.tasks.values():
            if lt.task_is_completed(task):
                self._expect_end(task["id"])
        self._changed()

    # ── What must be true ────────────────────────────────────────────────────

    @invariant()
    def only_the_user_ends_a_loan(self) -> None:
        if self.behind:
            return
        returned = {k for k, loan in self.loans.items() if not m.is_open(loan)}
        assert returned == self.ended & set(self.loans)

    @invariant()
    def no_loan_ends_before_it_starts(self) -> None:
        for loan in self.loans.values():
            assert m.is_open(loan) or loan["returned"] >= loan["started"]

    @invariant()
    def no_task_of_another_tool_changes(self) -> None:
        for task_id, task in self.foreign.items():
            assert self.tasks.get(task_id) == task

    def _is_own(self, task: dict[str, Any]) -> bool:
        """Whether the library knows that it made this task."""
        made_by = (task["managed_by"] or {}).get("config_entry_id")
        loan = self.loans.get(lt.loan_id_of(task) or "") or {}
        return made_by == self.entry or loan.get("hk_task_id") == task["id"]

    @invariant()
    def each_link_is_a_task(self) -> None:
        if not self.behind:
            assert set(lt.task_links(self.loans).values()) <= set(self.tasks)

    @invariant()
    def each_loan_has_its_task(self) -> None:
        if self.behind:
            return
        own: dict[str, list[str]] = {}
        for task in self.tasks.values():
            if self._is_own(task) and not lt.task_is_completed(task):
                own.setdefault(lt.loan_id_of(task) or "", []).append(task["next_due"])
        wanted = {
            loan_id: [loan["due"]]
            for loan_id, loan in self.loans.items()
            if loan_id not in self.ended | self.refused and loan["due"]
        }
        assert own == wanted

    def teardown(self) -> None:
        self.home_keeper_goes_on()
        self.the_sync_runs()
        self.only_the_user_ends_a_loan()
        self.each_loan_has_its_task()


TestLoanTasks = LoanTasks.TestCase
TestLoanTasks.settings = settings(
    max_examples=600, stateful_step_count=25, deadline=None
)
