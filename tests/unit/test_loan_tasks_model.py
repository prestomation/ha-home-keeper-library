"""A model test of the loan tasks: the real planner against a simple Home Keeper.

Hypothesis mixes the steps of a user, of Home Keeper and of another tool. The sync
runs as ``loan_sync.py`` does, after 1 step or after many: it can wait, and Home
Keeper can be off. After it, the loans and the tasks must fit.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import ex.loan_tasks as lt
import ex.models as m
from hypothesis import settings
from hypothesis import strategies as st
from hypothesis.stateful import (
    RuleBasedStateMachine,
    initialize,
    invariant,
    precondition,
    rule,
)

ENTRY = "entry"
DAY = date(2026, 10, 5)
DAYS = st.integers(0, 5)
PICK = st.integers(0, 20)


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
        self.behind = False

    # ── The sync of ``loan_sync.py`` ─────────────────────────────────────────

    def _new_id(self, kind: str) -> str:
        self.ids += 1
        return f"{kind}{self.ids:03}"

    def _return(self, loan_id: str) -> None:
        today = self.today.isoformat()
        self.loans[loan_id] = m.return_loan(self.loans[loan_id], None, today=today)

    def _event(self, task: dict[str, Any]) -> dict[str, Any]:
        return {"task_id": task["id"], "source": task["source"]}

    def _delete_task(self, task_id: str) -> None:
        event = self._event(self.tasks.pop(task_id))
        if loan_id := lt.loan_without_task(self.loans, event):
            self.loans[loan_id].update(hk_task_id=None, add_task=False)

    def _apply(self, plan: lt.LoanTaskPlan) -> None:
        for bind in plan.binds:
            self.loans[bind.loan_id]["hk_task_id"] = bind.task_id
        for add in plan.adds:
            loan = self.loans[add.loan_id]
            payload = lt.add_task_payload(
                loan, name="n", completion_prompt="p", config_entry_id=ENTRY
            )
            loan["hk_task_id"] = self._add_task(payload)
        for complete in plan.completes:
            self._complete_task(complete.task_id)
        for delete in plan.deletes:
            self._delete_task(delete.task_id)
        for update in plan.due_updates:
            self.tasks[update.task_id].update(due=update.due, next_due=update.due)
        for forget in plan.forgets:
            self.loans[forget.loan_id]["hk_task_id"] = None
            if forget.disable:
                self.loans[forget.loan_id]["add_task"] = False
        for ret in plan.returns:
            self._return(ret.loan_id)

    def _sync(self) -> None:
        # ``loan_sync.py`` does at most 2 passes at a time.
        for _ in range(2):
            plan = lt.plan_reconcile(self.loans, list(self.tasks.values()), ENTRY)
            self._apply(plan)
        plan = lt.plan_reconcile(self.loans, list(self.tasks.values()), ENTRY)
        assert plan.empty, plan
        self.behind = False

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
        del self.loans[self._pick(self.loans, index)]
        self._changed()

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
    def home_keeper_goes_on(self) -> None:
        self.home_keeper_is_off = False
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
            for loan_id, loan in self.loans.items():
                if loan["hk_task_id"] == task_id and lt.wants_task(loan):
                    self.refused.add(loan_id)
            self._delete_task(task_id)
        else:
            del self.tasks[task_id]
        self._changed()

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
        self._changed()

    @precondition(lambda self: self.loans and not self.behind)
    @rule(index=PICK, done=st.booleans())
    def the_library_stops_before_it_saves_a_link(self, index: int, done: bool) -> None:
        """The task is there, and the document does not know it."""
        loan = self.loans[self._pick(self.loans, index)]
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

    @invariant()
    def each_loan_has_its_task(self) -> None:
        if self.behind:
            return
        own: dict[str, list[str]] = {}
        for task_id, task in self.tasks.items():
            if task_id not in self.foreign and not lt.task_is_completed(task):
                own.setdefault(lt.loan_id_of(task) or "", []).append(task["next_due"])
        wanted = {
            loan_id: [loan["due"]]
            for loan_id, loan in self.loans.items()
            if loan_id not in self.ended | self.refused and loan["due"]
        }
        assert own == wanted

    def teardown(self) -> None:
        self.home_keeper_is_off = False
        self.the_sync_runs()
        self.only_the_user_ends_a_loan()
        self.each_loan_has_its_task()


TestLoanTasks = LoanTasks.TestCase
TestLoanTasks.settings = settings(
    max_examples=400, stateful_step_count=25, deadline=None
)
