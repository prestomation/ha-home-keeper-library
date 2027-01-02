"""Component tests: loans, their Home Keeper tasks and the overdue event."""

from __future__ import annotations

import asyncio
from datetime import timedelta

import pytest
from ha_harness import (
    MockConfigEntry,
    async_capture_events,
    async_fire_time_changed,
)
from homeassistant.util import dt as dt_util

BOB = "p_bob"


def _due(days: int) -> str:
    """A due date `days` days from today. A fixed date fails when a day passes."""
    return (dt_util.now().date() + timedelta(days=days)).isoformat()


def _fake(hass) -> dict:
    return hass.data["home_keeper_fake"]


def _calls(hass, name: str) -> list[dict]:
    return [data for call, data in _fake(hass)["calls"] if call == name]


async def _copy(call) -> dict:
    book = (await call("add_book", {"title": "Dune", "lookup": False}))["book"]
    return (await call("add_copy", {"book_id": book["id"]}))["copy"]


async def test_lend_adds_a_home_keeper_task(hass, setup_entry, call) -> None:
    copy = await _copy(call)
    started = async_capture_events(hass, "home_keeper_library_loan_started")
    due = _due(30)
    reply = await call("lend_book", {"copy_id": copy["id"], "party": "Zed", "due": due})
    loan = reply["loan"]
    assert loan["direction"] == "out" and loan["hk_task_id"]
    assert started[0].data["party"] == "Zed" and started[0].data["due"] == due
    add = _calls(hass, "add_task")[0]
    assert add["name"] == "Get Dune back from Zed"
    assert add["recurrence_type"] == "one-off" and add["due"] == due
    assert add["source"] == {"home_keeper_library": {"loan_id": loan["id"]}}
    assert add["managed_by"]["integration"] == "home_keeper_library"
    assert add["managed_by"]["config_entry_id"] == setup_entry.entry_id
    assert add["managed_by"]["locked_fields"] == ["name", "recurrence_type"]
    assert add["managed_by"]["completion_prompt"] == "Completing returns the loan."
    returned = async_capture_events(hass, "home_keeper_library_loan_returned")
    reply = await call("return_loan", {"loan_id": loan["id"]})
    assert reply["loan"]["returned"] == dt_util.now().date().isoformat()
    complete = _calls(hass, "complete_task")
    assert complete == [
        {"task_id": loan["hk_task_id"], "origin": "home_keeper_library"}
    ]
    assert len(returned) == 1, "the echo of our completion returns nothing again"
    await call("return_loan", {"loan_id": loan["id"]})
    assert len(returned) == 1


async def test_no_task_without_a_due_date_or_add_task(hass, setup_entry, call) -> None:
    copy = await _copy(call)
    loan = (await call("lend_book", {"copy_id": copy["id"], "party": "Zed"}))["loan"]
    assert loan["hk_task_id"] is None and _calls(hass, "add_task") == []
    due_30, due_60 = _due(30), _due(60)
    reply = await call("update_loan", {"loan_id": loan["id"], "due": due_30})
    assert reply["loan"]["hk_task_id"]
    reply = await call("update_loan", {"loan_id": loan["id"], "due": due_60})
    assert _calls(hass, "update_task")[-1] == {
        "task_id": reply["loan"]["hk_task_id"],
        "due": due_60,
    }
    await call("return_loan", {"loan_id": loan["id"]})
    second = await _copy(call)
    other = await call(
        "lend_book",
        {
            "copy_id": second["id"],
            "party": "Al",
            "due": _due(30),
            "add_task": False,
        },
    )
    assert other["loan"]["hk_task_id"] is None


async def test_completion_in_home_keeper_returns_the_loan(
    hass, setup_entry, call
) -> None:
    copy = await _copy(call)
    loan = (
        await call(
            "lend_book", {"copy_id": copy["id"], "party": "Zed", "due": _due(30)}
        )
    )["loan"]
    await hass.services.async_call(
        "home_keeper", "complete_task", {"task_id": loan["hk_task_id"]}, blocking=True
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    stored = setup_entry.runtime_data.store.state["loans"][loan["id"]]
    assert stored["returned"] is not None
    assert len(_calls(hass, "complete_task")) == 1, "no echo back to Home Keeper"


async def test_delete_in_home_keeper_and_in_the_library(
    hass, setup_entry, call
) -> None:
    copy = await _copy(call)
    loan = (
        await call(
            "lend_book", {"copy_id": copy["id"], "party": "Zed", "due": _due(30)}
        )
    )["loan"]
    await hass.services.async_call(
        "home_keeper", "delete_task", {"task_id": loan["hk_task_id"]}, blocking=True
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    stored = setup_entry.runtime_data.store.state["loans"][loan["id"]]
    assert stored["hk_task_id"] is None and stored["add_task"] is False
    await setup_entry.runtime_data.loan_sync.async_reconcile()
    assert len(_calls(hass, "add_task")) == 1, "a deleted task is not added again"
    second = await _copy(call)
    other = (
        await call(
            "lend_book", {"copy_id": second["id"], "party": "Al", "due": _due(30)}
        )
    )["loan"]
    await call("delete_loan", {"loan_id": other["id"]})
    assert {"task_id": other["hk_task_id"], "force": True} in _calls(
        hass, "delete_task"
    )


async def test_borrow_book_sets_reading(hass, setup_entry, call) -> None:
    reply = await call(
        "borrow_book",
        {
            "title": "Emma",
            "authors": ["Jane Austen"],
            "party": "City library",
            "person_id": BOB,
            "due": "2030-11-01",
            "format": "ebook",
        },
    )
    loan = reply["loan"]
    assert loan["direction"] == "in" and loan["copy_id"] is None
    assert loan["person_id"] == BOB and loan["format"] == "ebook"
    assert reply["book"]["owned"] is False
    assert reply["book"]["reading"][BOB]["status"] == "reading"
    add = _calls(hass, "add_task")[0]
    assert add["name"] == "Return Emma to City library"


async def test_reconcile_at_setup(hass, setup_entry, call) -> None:
    copy = await _copy(call)
    loan = (
        await call(
            "lend_book", {"copy_id": copy["id"], "party": "Zed", "due": _due(30)}
        )
    )["loan"]
    # A task with our source but no loan is deleted. A completed task returns
    # the loan. Both happen at the next setup.
    tasks = _fake(hass)["tasks"]
    tasks["orphan"] = {
        "id": "orphan",
        "name": "x",
        "source": {"home_keeper_library": {"loan_id": "gone"}},
        "next_due": "2026-01-01",
        "last_completed": None,
        "managed_by": {"config_entry_id": setup_entry.entry_id},
    }
    tasks[loan["hk_task_id"]].update(next_due=None, last_completed="2026-10-05")
    assert await hass.config_entries.async_reload(setup_entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert "orphan" not in tasks
    stored = setup_entry.runtime_data.store.state["loans"][loan["id"]]
    assert stored["returned"] is not None


async def test_overdue_fires_once(hass, setup_entry, call, freezer) -> None:
    copy = await _copy(call)
    today = dt_util.now().date()
    loan = (
        await call(
            "lend_book",
            {
                "copy_id": copy["id"],
                "party": "Zed",
                "started": (today - timedelta(days=10)).isoformat(),
                "due": (today + timedelta(days=1)).isoformat(),
                "add_task": False,
            },
        )
    )["loan"]
    overdue = async_capture_events(hass, "home_keeper_library_loan_overdue")
    freezer.tick(timedelta(days=3))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert len(overdue) == 1 and overdue[0].data["loan_id"] == loan["id"]
    freezer.tick(timedelta(hours=2))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert len(overdue) == 1
    entity = "sensor.home_keeper_library_loans_overdue"
    assert hass.states.get(entity).state == "1"
    assert hass.states.get("sensor.home_keeper_library_loans_out").state == "1"


async def test_home_keeper_removed_and_back(hass, setup_entry, call, hk_entry) -> None:
    """Home Keeper goes away and comes back: issue, tab, companion and tasks."""
    from ha_harness import MockConfigEntry
    from homeassistant.helpers import issue_registry as ir

    first = await _copy(call)
    kept = (
        await call(
            "lend_book", {"copy_id": first["id"], "party": "Zed", "due": _due(30)}
        )
    )["loan"]
    second = await _copy(call)
    lost = (
        await call(
            "lend_book", {"copy_id": second["id"], "party": "Al", "due": _due(31)}
        )
    )["loan"]
    assert await hass.config_entries.async_remove(hk_entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    registry = ir.async_get(hass)
    assert registry.async_get_issue("home_keeper_library", "home_keeper_not_set_up")
    assert hass.data["home_keeper_panel_tabs"].tabs() == []
    assert setup_entry.runtime_data.loan_sync.enabled is False
    # Loan changes while Home Keeper is gone make no Home Keeper call.
    calls = len(_fake(hass)["calls"])
    await call("return_loan", {"loan_id": kept["id"]})
    await call("update_loan", {"loan_id": kept["id"], "note": "x"})
    assert len(_fake(hass)["calls"]) == calls
    # The task of the open loan is gone when Home Keeper comes back.
    _fake(hass)["tasks"].pop(lost["hk_task_id"])
    registered = len(_calls(hass, "register_companion"))
    entry = MockConfigEntry(domain="home_keeper", title="Home Keeper")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert not registry.async_get_issue("home_keeper_library", "home_keeper_not_set_up")
    assert len(hass.data["home_keeper_panel_tabs"].tabs()) == 1
    assert len(_calls(hass, "register_companion")) > registered
    loans = setup_entry.runtime_data.store.state["loans"]
    assert loans[lost["id"]]["hk_task_id"] not in (None, lost["hk_task_id"])
    assert loans[lost["id"]]["hk_task_id"] in _fake(hass)["tasks"]
    # The returned loan keeps its task id and its task is completed now.
    assert loans[kept["id"]]["hk_task_id"] == kept["hk_task_id"]
    assert _fake(hass)["tasks"][kept["hk_task_id"]]["next_due"] is None


async def test_disabled_home_keeper_entry(hass, setup_entry, hk_entry) -> None:
    from homeassistant.config_entries import ConfigEntryDisabler
    from homeassistant.helpers import issue_registry as ir

    await hass.config_entries.async_set_disabled_by(
        hk_entry.entry_id, ConfigEntryDisabler.USER
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    issue = ir.async_get(hass).async_get_issue(
        "home_keeper_library", "home_keeper_not_set_up"
    )
    assert issue is not None and issue.is_fixable is False
    assert issue.severity is ir.IssueSeverity.WARNING
    assert setup_entry.runtime_data.tab_registered is False
    await hass.config_entries.async_set_disabled_by(hk_entry.entry_id, None)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert setup_entry.runtime_data.tab_registered is True


async def _lend(call, **fields) -> dict:
    copy = await _copy(call)
    data = {"copy_id": copy["id"], "party": "Zed", "due": _due(30), **fields}
    return (await call("lend_book", data))["loan"]


def _loan(entry, loan: dict) -> dict:
    return entry.runtime_data.store.state["loans"][loan["id"]]


async def _settle(hass) -> None:
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_only_the_linked_task_returns_the_loan(hass, setup_entry, call) -> None:
    """Another user or tool can add a task with the source of a loan."""
    loan = await _lend(call)
    source = {"home_keeper_library": {"loan_id": loan["id"]}}
    add = {"name": "Call Zed", "due": _due(3), "source": source}
    reply = await hass.services.async_call(
        "home_keeper", "add_task", add, blocking=True, return_response=True
    )
    done = {"task_id": reply["task_id"]}
    await hass.services.async_call("home_keeper", "complete_task", done, blocking=True)
    await _settle(hass)
    assert _loan(setup_entry, loan)["returned"] is None
    # A loan with no link does not bind the completed task, and gets its own one.
    await setup_entry.runtime_data.store.set_loan_task(loan["id"], None)
    _fake(hass)["tasks"].pop(loan["hk_task_id"])
    await setup_entry.runtime_data.loan_sync.async_reconcile()
    stored = _loan(setup_entry, loan)
    assert stored["returned"] is None
    assert stored["hk_task_id"] not in (None, reply["task_id"])


async def test_a_task_of_another_entry_is_never_deleted(
    hass, setup_entry, call
) -> None:
    source = {"home_keeper_library": {"loan_id": "gone"}}
    row = {"name": "x", "source": source, "next_due": _due(1), "last_completed": None}
    tasks = _fake(hass)["tasks"]
    own = {"config_entry_id": setup_entry.entry_id}
    tasks["own"] = {"id": "own", "managed_by": own, **row}
    tasks["other"] = {"id": "other", "managed_by": {"config_entry_id": "e0"}, **row}
    tasks["user"] = {"id": "user", "managed_by": None, **row}
    await setup_entry.runtime_data.loan_sync.async_reconcile()
    assert set(tasks) == {"other", "user"}


async def test_a_loan_that_starts_later_is_returned_at_its_start(
    hass, setup_entry, call
) -> None:
    loan = await _lend(call, started=_due(5))
    reply = await call("return_loan", {"loan_id": loan["id"]})
    assert reply["loan"]["returned"] == _due(5)


async def test_a_new_due_date_gives_a_task_again(hass, setup_entry, call) -> None:
    """The delete of the library itself is not a delete by the user."""
    loan = await _lend(call)
    await call("update_loan", {"loan_id": loan["id"], "due": None})
    await _settle(hass)
    assert _fake(hass)["tasks"] == {}
    reply = await call("update_loan", {"loan_id": loan["id"], "due": _due(9)})
    assert reply["loan"]["hk_task_id"] in _fake(hass)["tasks"]


async def test_a_change_during_a_pass_is_not_lost(
    hass, setup_entry, call, monkeypatch
) -> None:
    """The user changes the due date while the sync moves it to an earlier change."""
    copy = await _copy(call)
    data = {"copy_id": copy["id"], "party": "Zed", "due": _due(30)}
    loan = (await call("lend_book", data))["loan"]
    store = setup_entry.runtime_data.store
    sync = setup_entry.runtime_data.loan_sync
    real = sync._hk

    async def slow(service, payload, *, response=False):
        await asyncio.sleep(0)
        if service == "update_task" and payload["due"] == _due(40):
            await store.update_loan(loan["id"], {"due": _due(50)})
        return await real(service, payload, response=response)

    monkeypatch.setattr(sync, "_hk", slow)
    await store.update_loan(loan["id"], {"due": _due(40)})
    await hass.async_block_till_done(wait_background_tasks=True)
    assert [c["due"] for c in _calls(hass, "update_task")] == [_due(40), _due(50)]


async def test_home_keeper_that_lists_no_new_task_gets_3_at_most(
    hass, setup_entry, call, monkeypatch
) -> None:
    copy = await _copy(call)
    sync = setup_entry.runtime_data.loan_sync
    real = sync._hk

    async def forgets(service, payload, *, response=False):
        if service == "list_tasks":
            return {"tasks": []}
        return await real(service, payload, response=response)

    monkeypatch.setattr(sync, "_hk", forgets)
    store = setup_entry.runtime_data.store
    data = {"direction": "out", "copy_id": copy["id"], "party": "Z", "due": _due(30)}
    await store.add_loan({**data, "book_id": copy["book_id"]})
    await hass.async_block_till_done(wait_background_tasks=True)
    assert len(_calls(hass, "add_task")) == 3


async def _change_once(hass, sync, monkeypatch, service: str, change) -> None:
    """Make *change* before the first call of a Home Keeper service by the sync."""
    real = sync._hk
    left = [change]

    async def slow(name, payload, *, response=False):
        if name == service and left:
            await left.pop()()
        return await real(name, payload, response=response)

    monkeypatch.setattr(sync, "_hk", slow)


async def test_a_new_due_date_while_the_library_deletes_the_task(
    hass, setup_entry, call, monkeypatch
) -> None:
    """Our own delete is not the choice of a user, also if the event comes late."""
    loan = await _lend(call)
    store = setup_entry.runtime_data.store

    async def set_due() -> None:
        await store.update_loan(loan["id"], {"due": _due(50)})

    sync = setup_entry.runtime_data.loan_sync
    await _change_once(hass, sync, monkeypatch, "delete_task", set_due)
    await call("update_loan", {"loan_id": loan["id"], "due": None})
    await _settle(hass)
    stored = _loan(setup_entry, loan)
    assert stored["add_task"] is True
    assert _fake(hass)["tasks"][stored["hk_task_id"]]["due"] == _due(50)


async def test_a_loan_that_ends_during_a_pass_gets_no_task(
    hass, setup_entry, call, monkeypatch
) -> None:
    store = setup_entry.runtime_data.store
    sync = setup_entry.runtime_data.loan_sync
    sync.enabled = False
    loans = {loan["id"]: loan for loan in [await _lend(call), await _lend(call)]}
    first, second = sorted(loans)

    async def end() -> None:
        await store.return_loan(second)

    await _change_once(hass, sync, monkeypatch, "add_task", end)
    sync.enabled = True
    await sync.async_reconcile()
    sources = [add["source"] for add in _calls(hass, "add_task")]
    assert sources == [{"home_keeper_library": {"loan_id": first}}]


async def test_an_error_of_home_keeper_gives_a_new_try(
    hass, setup_entry, call, freezer, monkeypatch
) -> None:
    from homeassistant.exceptions import HomeAssistantError

    sync = setup_entry.runtime_data.loan_sync

    async def refuse() -> None:
        raise HomeAssistantError("Home Keeper is busy")

    with monkeypatch.context() as patch:
        real = type(hass.services).async_call

        async def busy(self, domain, service, *args, **kwargs):
            if service == "add_task":
                await refuse()
            return await real(self, domain, service, *args, **kwargs)

        patch.setattr(type(hass.services), "async_call", busy)
        loan = await _lend(call)
        await _settle(hass)
    assert _loan(setup_entry, loan)["hk_task_id"] is None
    freezer.tick(timedelta(seconds=59))
    async_fire_time_changed(hass)
    await _settle(hass)
    assert _loan(setup_entry, loan)["hk_task_id"] is None
    freezer.tick(timedelta(seconds=2))
    async_fire_time_changed(hass)
    await _settle(hass)
    assert _loan(setup_entry, loan)["hk_task_id"]
    assert sync._retry is None


async def test_the_task_of_the_entry_before_goes_with_its_loan(
    hass, setup_entry, call
) -> None:
    """The user removed and added the library. The task has the id of the old entry."""
    loan = await _lend(call)
    tasks = _fake(hass)["tasks"]
    tasks[loan["hk_task_id"]]["managed_by"] = {"config_entry_id": "e0"}
    await call("delete_loan", {"loan_id": loan["id"]})
    await _settle(hass)
    assert tasks == {}


async def test_a_loan_cannot_end_before_it_starts(hass, setup_entry, call) -> None:
    import pytest
    from homeassistant.exceptions import ServiceValidationError

    loan = await _lend(call)
    with pytest.raises(ServiceValidationError) as err:
        await call("return_loan", {"loan_id": loan["id"], "returned": _due(-1)})
    assert err.value.translation_key == "returned_before_start"
    await call("return_loan", {"loan_id": loan["id"]})
    with pytest.raises(ServiceValidationError) as err:
        await call("update_loan", {"loan_id": loan["id"], "started": _due(1)})
    assert err.value.translation_key == "returned_before_start"


async def test_a_task_that_the_user_deletes_at_once_stays_away(
    hass, setup_entry, call, monkeypatch
) -> None:
    """The user deletes the new task before the library has its id."""
    sync = setup_entry.runtime_data.loan_sync
    real = sync._hk

    async def slow(service, payload, *, response=False):
        result = await real(service, payload, response=response)
        if service == "add_task":
            data = {"task_id": result["task_id"]}
            await hass.services.async_call("home_keeper", "delete_task", data, True)
            await hass.async_block_till_done()
        return result

    monkeypatch.setattr(sync, "_hk", slow)
    loan = await _lend(call)
    await _settle(hass)
    stored = _loan(setup_entry, loan)
    assert (stored["hk_task_id"], stored["add_task"]) == (None, False)
    assert len(_calls(hass, "add_task")) == 1


async def test_a_task_of_a_restore_that_the_user_deletes_stays_away(
    hass, setup_entry, call, monkeypatch
) -> None:
    """The user deletes a task that the library found, before the link is stored."""
    sync = setup_entry.runtime_data.loan_sync
    loan = await _lend(call)
    await _settle(hass)
    stored = _loan(setup_entry, loan)
    task_id, stored["hk_task_id"] = stored["hk_task_id"], None
    real = sync._hk

    async def slow(service, payload, *, response=False):
        result = await real(service, payload, response=response)
        if service == "list_tasks" and task_id in _fake(hass)["tasks"]:
            data = {"task_id": task_id}
            await hass.services.async_call("home_keeper", "delete_task", data, True)
            await hass.async_block_till_done()
        return result

    monkeypatch.setattr(sync, "_hk", slow)
    await sync.async_reconcile()
    await _settle(hass)
    stored = _loan(setup_entry, loan)
    assert (stored["hk_task_id"], stored["add_task"]) == (None, False)
    assert len(_calls(hass, "add_task")) == 1


async def test_a_late_event_of_a_deleted_task_keeps_the_refusal(
    hass, setup_entry, call
) -> None:
    """Home Keeper takes the task off its list, saves, and only then fires the event."""
    loan = await _lend(call)
    await _settle(hass)
    store = setup_entry.runtime_data.store
    old = _fake(hass)["tasks"].pop(_loan(setup_entry, loan)["hk_task_id"])
    # Another change starts a pass before the event.
    await store.update_loan(loan["id"], {"note": "x"})
    await _settle(hass)
    assert len(_fake(hass)["tasks"]) == 1
    data = {"task_id": old["id"], "source": old["source"], "origin": None}
    hass.bus.async_fire("home_keeper_task_deleted", data)
    await hass.async_block_till_done()
    await _settle(hass)
    stored = _loan(setup_entry, loan)
    assert (stored["hk_task_id"], stored["add_task"]) == (None, False)
    assert _fake(hass)["tasks"] == {}


@pytest.mark.parametrize("linked", [True, False])
async def test_an_old_done_task_is_no_refusal(hass, setup_entry, call, linked) -> None:
    """The user deletes it before the first list after a start, or later."""
    loan = await _lend(call)
    await _settle(hass)
    stored = _loan(setup_entry, loan)
    task_id = stored["hk_task_id"]
    if not linked:
        stored["hk_task_id"] = None
    source = {"home_keeper_library": {"loan_id": loan["id"]}}
    data = {"task_id": "old", "source": source, "origin": None}
    hass.bus.async_fire("home_keeper_task_deleted", data)
    await hass.async_block_till_done()
    await setup_entry.runtime_data.loan_sync.async_reconcile()
    stored = _loan(setup_entry, loan)
    assert (stored["hk_task_id"], stored["add_task"]) == (task_id, True)


@pytest.mark.parametrize("during", [True, False])
async def test_a_late_event_of_a_deleted_task_counts_after_a_reload(
    hass, setup_entry, call, during
) -> None:
    """The library reloads between the pass that adds a task and the event."""
    loan = await _lend(call)
    await _settle(hass)
    old = _fake(hass)["tasks"].pop(_loan(setup_entry, loan)["hk_task_id"])
    await setup_entry.runtime_data.loan_sync.async_reconcile()
    assert len(_fake(hass)["tasks"]) == 1
    data = {"task_id": old["id"], "source": old["source"], "origin": None}
    if during:
        lock = setup_entry.runtime_data.loan_sync._lock
        assert await hass.config_entries.async_unload(setup_entry.entry_id)
        hass.bus.async_fire("home_keeper_task_deleted", data)
        await hass.async_block_till_done()
        async with lock:
            assert await hass.config_entries.async_setup(setup_entry.entry_id)
            await hass.async_block_till_done()
            assert _loan(setup_entry, loan)["add_task"] is False, "before a pass"
    else:
        assert await hass.config_entries.async_reload(setup_entry.entry_id)
        hass.bus.async_fire("home_keeper_task_deleted", data)
    await _settle(hass)
    await setup_entry.runtime_data.loan_sync.async_reconcile()
    stored = _loan(setup_entry, loan)
    assert (stored["hk_task_id"], stored["add_task"]) == (None, False)
    assert _fake(hass)["tasks"] == {}


@pytest.mark.parametrize("held", ["list_tasks", "add_task"])
async def test_a_reload_during_a_pass(
    hass, setup_entry, call, monkeypatch, held
) -> None:
    """The old sync stops after its call, and the new one waits for that."""
    old = setup_entry.runtime_data
    sync, store = old.loan_sync, old.store
    copies = [await _copy(call), await _copy(call)]
    await _settle(hass)
    real = sync._hk
    added: list[str] = []
    waits, ends = asyncio.Event(), asyncio.Event()

    async def slow(service, payload, *, response=False):
        if service == "add_task":
            added.append(payload["name"])
        reply = await real(service, payload, response=response)
        if service == held:
            waits.set()
            await ends.wait()
        return reply

    monkeypatch.setattr(sync, "_hk", slow)
    # A reload cancels a run that a change started, but not one of a service.
    await sync._lock.acquire()
    for copy in copies:
        data = {"direction": "out", "party": "Zed", "due": _due(30)}
        data |= {"copy_id": copy["id"], "book_id": copy["book_id"]}
        await store.add_loan(data)
    sync._pending.cancel()
    sync._lock.release()
    service = hass.async_create_task(sync.async_reconcile())
    await waits.wait()
    revision, lists = store.revision, len(_calls(hass, "list_tasks"))
    assert await hass.config_entries.async_reload(setup_entry.entry_id)
    for _ in range(20):
        await asyncio.sleep(0)
    assert len(_calls(hass, "list_tasks")) == lists, "the new sync waits"
    ends.set()
    await service
    assert store.revision == revision
    assert len(added) == (1 if held == "add_task" else 0)
    await setup_entry.runtime_data.loan_sync.async_reconcile()
    assert len(_calls(hass, "add_task")) == 2
    loans = setup_entry.runtime_data.store.state["loans"]
    assert {loan["hk_task_id"] for loan in loans.values()} == set(_fake(hass)["tasks"])


async def test_a_new_installation_does_not_know_old_refusals(
    hass, setup_entry, call
) -> None:
    """A task that goes away at the removal of the library is no refusal."""
    loan = await _lend(call)
    await _settle(hass)
    late = setup_entry.runtime_data.loan_sync._deletions
    task_id = _loan(setup_entry, loan)["hk_task_id"]
    task = _fake(hass)["tasks"][task_id]
    data = {"task_id": task_id, "source": task["source"], "origin": None}
    assert await hass.config_entries.async_unload(setup_entry.entry_id)
    hass.bus.async_fire("home_keeper_task_deleted", data)
    await hass.async_block_till_done()
    assert late.refused, "an unload alone keeps the choice"
    assert await hass.config_entries.async_remove(setup_entry.entry_id)
    _fake(hass)["tasks"].clear()
    hass.bus.async_fire("home_keeper_task_deleted", data)
    await hass.async_block_till_done()
    new = MockConfigEntry(domain="home_keeper_library", title="Home Keeper Library")
    new.add_to_hass(hass)
    assert await hass.config_entries.async_setup(new.entry_id)
    await _settle(hass)
    await new.runtime_data.loan_sync.async_reconcile()
    stored = _loan(new, loan)
    assert stored["add_task"] is True
    assert set(_fake(hass)["tasks"]) == {stored["hk_task_id"]}
