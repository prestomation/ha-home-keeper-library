"""Unit tests for the pure loan task planner."""

from __future__ import annotations

import ex.loan_tasks as lt
import pytest

ENTRY = "e1"


def _plan(loans: dict, tasks: list, links: dict | None = None) -> lt.LoanTaskPlan:
    return lt.plan_reconcile(loans, tasks, ENTRY, links or {})


def _refused(loans: dict, event: dict, own: set[str] | None = None) -> str | None:
    """The loan whose task the user does not want, after the event."""
    deletions = lt.Deletions()
    deletions.own |= own or set()
    is_choice = deletions.note(loans, event, ENTRY)
    assert is_choice is bool(deletions.refused)
    return next(iter(deletions.refused), None)


def _deleted(task_id: str, **fields) -> dict:
    """The event of a deleted task."""
    task = _task(task_id)
    data = {"task_id": task_id, "next_due": "2026-11-01"}
    return {**data, **{k: task[k] for k in ("source", "managed_by")}, **fields}


def _loan(**fields) -> dict:
    base = {
        "id": "l1",
        "direction": "out",
        "due": "2026-11-01",
        "returned": None,
        "add_task": True,
        "hk_task_id": None,
    }
    return {**base, **fields}


def _task(task_id: str = "t1", loan_id: str | None = "l1", **fields) -> dict:
    source = {"home_keeper_library": {"loan_id": loan_id}} if loan_id else {}
    base = {"id": task_id, "source": source, "due": "2026-11-01", "next_due": None}
    base["last_completed"] = None
    base["managed_by"] = {"config_entry_id": ENTRY}
    base["next_due"] = base["due"]
    return {**base, **fields}


def test_helpers() -> None:
    assert lt.loan_id_of(_task()) == "l1"
    assert lt.loan_id_of({"source": None}) is None
    assert lt.loan_id_of({"source": {"home_keeper_library": "x"}}) is None
    assert lt.loan_id_of({"source": {"home_keeper_library": {"loan_id": ""}}}) is None
    assert lt.loan_id_of({"source": {"other": {"loan_id": "l1"}}}) is None
    assert lt.task_is_completed({"next_due": None, "last_completed": "t"})
    assert not lt.task_is_completed({"next_due": "d", "last_completed": "t"})
    assert not lt.task_is_completed({"next_due": None, "last_completed": None})
    assert lt.wants_task(_loan())
    assert not lt.wants_task(_loan(add_task=False))
    assert not lt.wants_task(_loan(due=None))
    assert not lt.wants_task(_loan(returned="2026-10-05"))
    assert lt.task_name_key(_loan()) == "loan_task.name_out"
    assert lt.task_name_key(_loan(direction="in")) == "loan_task.name_in"


def test_add_task_payload() -> None:
    payload = lt.add_task_payload(
        _loan(), name="Get Dune back", completion_prompt="Prompt", config_entry_id="e"
    )
    assert payload == {
        "name": "Get Dune back",
        "recurrence_type": "one-off",
        "due": "2026-11-01",
        "source": {"home_keeper_library": {"loan_id": "l1"}},
        "managed_by": {
            "integration": "home_keeper_library",
            "display_name": "Home Keeper Library",
            "icon": "mdi:bookshelf",
            "config_entry_id": "e",
            "locked_fields": ["name", "recurrence_type"],
            "completion_prompt": "Prompt",
        },
    }


def test_add_and_bind() -> None:
    plan = _plan({"l1": _loan()}, [])
    assert plan.adds == [lt.AddTaskOp("l1")] and not plan.empty
    plan = _plan({"l1": _loan()}, [_task()])
    assert plan.binds == [lt.BindTaskOp("l1", "t1")] and plan.adds == []
    assert _plan({"l1": _loan(due=None)}, []).empty
    assert _plan({"l1": _loan(add_task=False)}, []).empty


def test_bound_open_loan() -> None:
    loans = {"l1": _loan(hk_task_id="t1")}
    assert _plan(loans, [_task()]).empty
    plan = _plan(loans, [_task(due="2026-10-20T00:00:00+00:00")])
    assert plan.due_updates == [lt.UpdateDueOp("t1", "2026-11-01")]
    plan = _plan(loans, [_task(next_due=None, last_completed="x")])
    assert plan.returns == [lt.ReturnLoanOp("l1")]
    plan = _plan({"l1": _loan(hk_task_id="t1", due=None)}, [_task()])
    assert plan.deletes == [lt.DeleteTaskOp("t1")]
    assert plan.forgets == [], "the delete can fail, so the link stays for now"
    plan = _plan({"l1": _loan(hk_task_id="t1", add_task=False)}, [_task()])
    assert plan.deletes == [lt.DeleteTaskOp("t1")]


def test_missing_task_is_added_again() -> None:
    plan = _plan({"l1": _loan(hk_task_id="t9")}, [])
    assert plan.adds == [lt.AddTaskOp("l1")] and plan.forgets == []
    plan = _plan({"l1": _loan(hk_task_id="t9", add_task=False)}, [])
    assert plan.forgets == [lt.ForgetTaskOp("l1", disable=False)]
    assert plan.adds == []
    returned = _loan(hk_task_id="t9", returned="2026-10-05")
    assert _plan({"l1": returned}, []).forgets == [lt.ForgetTaskOp("l1", disable=False)]


def test_returned_loan_completes_its_task() -> None:
    loans = {"l1": _loan(hk_task_id="t1", returned="2026-10-05")}
    plan = _plan(loans, [_task()])
    assert plan.completes == [lt.CompleteTaskOp("t1")]
    done = _task(next_due=None, last_completed="x")
    assert _plan(loans, [done]).empty
    unbound = {"l1": _loan(returned="2026-10-05")}
    plan = _plan(unbound, [_task()])
    assert plan.binds == [lt.BindTaskOp("l1", "t1")]
    assert plan.completes == [lt.CompleteTaskOp("t1")]
    assert _plan(unbound, []).empty


def test_orphan_tasks_are_deleted() -> None:
    plan = _plan({}, [_task("t1", "gone"), _task("t2", None)])
    assert plan.deletes == [lt.DeleteTaskOp("t1")]
    assert _plan({}, [{"source": {}}]).empty


def test_tasks_with_no_id_are_left_alone() -> None:
    no_id = _task()
    del no_id["id"]
    for task in (no_id, _task("")):
        assert _plan({}, [task]).empty
        plan = _plan({"l1": _loan()}, [task])
        assert plan.adds == [lt.AddTaskOp("l1")] and plan.binds == []


@pytest.mark.parametrize(
    "managed_by", [None, "x", {}, {"config_entry_id": "e0"}, {"config_entry_id": None}]
)
def test_a_task_that_this_entry_did_not_make_is_left_alone(managed_by) -> None:
    foreign = _task(managed_by=managed_by)
    assert _plan({}, [foreign]).empty
    assert _plan({"l1": _loan(returned="2026-10-05")}, [foreign]).empty
    plan = _plan({"l1": _loan()}, [foreign])
    assert plan.adds == [lt.AddTaskOp("l1")] and plan.binds == []
    # The link counts, also if another entry made the task, such as the entry
    # before the user removed and added the library.
    plan = _plan({"l1": _loan(hk_task_id="t1", returned="2026-10-05")}, [foreign])
    assert plan.completes == [lt.CompleteTaskOp("t1")]


def test_only_an_open_task_is_bound() -> None:
    done = _task(next_due=None, last_completed="x")
    plan = _plan({"l1": _loan()}, [done])
    assert plan.adds == [lt.AddTaskOp("l1")]
    assert plan.binds == [] and plan.returns == []
    plan = _plan({"l1": _loan()}, [done, _task("t2")])
    assert plan.binds == [lt.BindTaskOp("l1", "t2")] and plan.adds == []
    # An older document can have the id of a task that is gone.
    plan = _plan({"l1": _loan(hk_task_id="t0")}, [_task("t2")])
    assert plan.binds == [lt.BindTaskOp("l1", "t2")] and plan.adds == []


def test_an_event_counts_only_for_the_linked_task() -> None:
    event = {"task_id": "t1", "source": _task()["source"]}
    loans = {"l1": _loan(hk_task_id="t1")}
    assert lt.loan_to_return(loans, event) == "l1"
    assert _refused(loans, event, own={"t2"}) == "l1"
    assert _refused(loans, event, own={"t1"}) is None, "our own delete"

    for find in (lt.loan_to_return, _refused):
        assert find(loans, {**event, "task_id": "t2"}) is None
        assert find(loans, {**event, "source": {}}) is None
        assert find({}, event) is None
        assert find({"l1": _loan()}, event) is None
        assert find({"l1": _loan()}, {**event, "task_id": None}) is None
        closed = _loan(hk_task_id="t1", returned="2026-10-05")
        assert find({"l1": closed}, event) is None
    # The library itself deletes the task of a loan that wants none.
    unwanted = {"l1": _loan(hk_task_id="t1", due=None)}
    assert _refused(unwanted, event) is None
    assert lt.loan_to_return(unwanted, event) == "l1"


def test_the_linked_task_of_a_deleted_loan_is_deleted() -> None:
    """Also if the config entry before this one made it."""
    old = _task(managed_by={"config_entry_id": "e0"})
    other = _task("t2", managed_by={"config_entry_id": "e0"})
    links = lt.task_links({"l1": _loan(hk_task_id="t1"), "l2": _loan()})
    assert links == {"l1": "t1"}
    assert _plan({}, [old, other], links).deletes == [lt.DeleteTaskOp("t1")]
    assert _plan({}, [_task()], links).deletes == [lt.DeleteTaskOp("t1")], "1 time"
    assert _plan({}, [], links).empty
    assert _plan({"l1": _loan(hk_task_id="t1")}, [old], links).empty


def test_steps_see_a_change_during_the_pass() -> None:
    plan = lt.LoanTaskPlan(
        adds=[lt.AddTaskOp("l1"), lt.AddTaskOp("l2"), lt.AddTaskOp("l3")],
        binds=[lt.BindTaskOp("l4", "t4")],
        completes=[lt.CompleteTaskOp("t5")],
        deletes=[lt.DeleteTaskOp("t6")],
        due_updates=[lt.UpdateDueOp("t7", "2026-11-01")],
        forgets=[lt.ForgetTaskOp("l8")],
        returns=[lt.ReturnLoanOp("l9")],
    )
    loans = {"l1": _loan(), "l2": _loan(), "l3": _loan()}
    steps = plan.steps(lambda: loans)
    assert next(steps) == plan.binds[0]
    assert next(steps) == lt.AddTaskOp("l1")
    # The user returns 1 loan and deletes another one while the call runs.
    loans = {"l1": _loan(), "l2": _loan(returned="2026-10-05")}
    rest = [*plan.completes, *plan.deletes, *plan.due_updates]
    assert list(steps) == [*rest, *plan.forgets, *plan.returns]


def test_plan_flags() -> None:
    assert lt.LoanTaskPlan().empty
    for field, op in (
        ("adds", lt.AddTaskOp("l")),
        ("binds", lt.BindTaskOp("l", "t")),
        ("completes", lt.CompleteTaskOp("t")),
        ("deletes", lt.DeleteTaskOp("t")),
        ("due_updates", lt.UpdateDueOp("t", "d")),
        ("forgets", lt.ForgetTaskOp("l")),
        ("returns", lt.ReturnLoanOp("l")),
    ):
        plan = lt.LoanTaskPlan(**{field: [op]})
        assert not plan.empty, field
        again = field in ("adds", "binds", "deletes", "returns")
        assert plan.changes_loans is again, field


def test_a_new_task_that_the_user_deleted_is_a_refusal() -> None:
    """The user deletes the task before the library links the loan to it."""
    deletions = lt.Deletions()
    assert deletions.note({"l1": _loan()}, _deleted("t1"), ENTRY)
    assert deletions.refused == {"l1"}
    for loan, event in (
        (_loan(due=None), _deleted("t1")),
        (_loan(), _deleted("t1", next_due=None)),
        (_loan(), _deleted("t1", managed_by=None)),
        (_loan(), _deleted("t1", managed_by={"config_entry_id": "e0"})),
        # The loan has another task.
        (_loan(hk_task_id="t2"), _deleted("t1")),
    ):
        assert _refused({"l1": loan}, event) is None
    assert _refused({}, _deleted("t1")) is None


def test_a_removal_forgets_each_choice() -> None:
    deletions = lt.Deletions()
    deletions.refused.add("loan-1")
    deletions.replaced["t1"] = "loan-1"
    deletions.own.add("t2")
    deletions._done.add("t3")
    deletions.forget()
    assert (deletions.refused, deletions.replaced, deletions._done) == (
        set(),
        {},
        set(),
    )
    assert deletions.own == {"t2"}, "a call of the library can still run"


def test_a_done_task_that_is_open_again_is_no_refusal() -> None:
    loans = {"l1": _loan()}
    deletions = lt.Deletions()
    done = _task("t1", next_due=None, last_completed="x")
    deletions.listed(loans, [done, {"name": "no id", "last_completed": "x"}])
    assert not deletions.note(loans, _deleted("t1"), ENTRY)
    # The list shows the open task, and the library can link the loan to it.
    deletions.listed(loans, [_task("t1")])
    assert deletions.note(loans, _deleted("t1"), ENTRY)


def test_a_late_event_of_a_deletion_counts_for_the_next_task() -> None:
    """A pass adds a new task before the event of the deletion comes."""
    loans = {"l1": _loan(hk_task_id="t1")}
    plan = _plan(loans, [])
    assert plan.adds == [lt.AddTaskOp("l1")] and plan.replaced == {"t1": "l1"}

    def later(loans: dict, tasks: list) -> lt.Deletions:
        deletions = lt.Deletions()
        deletions.replaced |= plan.replaced
        deletions.listed(loans, tasks)
        return deletions

    # The event of the new task comes while the loan still has the old link.
    deletions = later(loans, [])
    assert deletions.note(loans, _deleted("t2"), ENTRY)
    loans["l1"]["hk_task_id"] = "t2"
    event = {"task_id": "t1", "source": _task()["source"]}
    deletions = later(loans, [_task("t2")])
    assert deletions.replaced == {"t1": "l1"}
    assert deletions.note(loans, event, ENTRY) and deletions.refused == {"l1"}
    assert deletions.replaced == {}, "the event comes 1 time"
    deletions = later(loans, [_task("t2")])
    deletions.own.add("t1")
    assert not deletions.note(loans, event, ENTRY)
    unwanted = {"l1": _loan(hk_task_id="t2", due=None)}
    assert not later(loans, []).note(unwanted, event, ENTRY)
    assert not later(loans, []).note({}, event, ENTRY)
    # The task is there again, such as after a restore of Home Keeper.
    assert later(loans, [_task("t1"), _task("t2")]).replaced == {}
    # The library forgets a deleted loan.
    assert later({}, []).replaced == {}


def test_an_old_done_task_is_no_refusal_of_a_new_task() -> None:
    """The user deletes it before the first list, or while the new task is added."""
    event = _deleted("old", next_due=None)
    for loan in (_loan(), _loan(hk_task_id="t1")):
        deletions = lt.Deletions()
        deletions.replaced["t0"] = "l1"
        assert not deletions.note({"l1": loan}, event, ENTRY)
        assert deletions.replaced == {"t0": "l1"}
