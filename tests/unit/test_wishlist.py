"""Unit tests for the pure wishlist to-do sync planner."""

from __future__ import annotations

import ex.models as m
import ex.wishlist as w

NOW = "2026-10-05T12:00:00+00:00"
LIST = "todo.books"


def _state(**entry) -> dict:
    state = m.empty_state()
    book = m.build_book({"title": "Dune", "authors": ["Frank Herbert"]}, now=NOW)
    book["id"] = "dune"
    book["wishlist"] = {**m.build_wishlist("p", buy=True, now=NOW), **entry}
    state["books"]["dune"] = book
    state["people"]["p"] = {"wishlist_todo": LIST}
    return state


def _item(uid: str, summary: str = "Dune by Frank Herbert", done: bool = False):
    return {
        "uid": uid,
        "summary": summary,
        "status": "completed" if done else "needs_action",
    }


def _plan(state, lists, *args, now: float = 0.0, absent=None) -> w.SyncPlan:
    return w.plan_sync(state, lists, *args, now=now, absent=absent or {})


def _gone(*uids: str, entity_id: str = LIST) -> dict:
    """The absent items that the plan gets, first seen at 0."""
    return {(entity_id, uid): 0.0 for uid in uids}


def test_target_list() -> None:
    state = _state()
    assert w.target_list(state, state["books"]["dune"]) == LIST
    assert w.target_list(_state(buy=False), _state(buy=False)["books"]["dune"]) is None
    bought = _state(bought=True)
    assert w.target_list(bought, bought["books"]["dune"]) is None
    state["people"]["p"] = {"wishlist_todo": None}
    assert w.target_list(state, state["books"]["dune"]) is None
    state["books"]["dune"]["wishlist"] = None
    assert w.target_list(state, state["books"]["dune"]) is None


def test_lists_to_read() -> None:
    state = _state(todo_entity="todo.old", todo_uid="u")
    state["todo_orphans"] = [{"entity_id": "todo.gone", "uid": "x"}]
    assert w.lists_to_read(state) == ["todo.books", "todo.gone", "todo.old"]
    assert w.lists_to_read(m.empty_state()) == []


def test_add_then_bind() -> None:
    state = _state()
    plan = _plan(state, {LIST: []})
    assert plan.adds == [w.AddOp("dune", LIST, "Dune by Frank Herbert")]
    assert not plan.empty
    plan = _plan(state, {LIST: [_item("u1")]})
    assert plan.binds == [w.BindOp("dune", LIST, "u1")] and plan.adds == []
    # An added item that no read found yet is not added again.
    added = _state(todo_entity=LIST)
    waits = _plan(added, {LIST: []})
    assert waits.empty and waits.absent == _gone("dune")
    late = _plan(added, {LIST: []}, now=w.ABSENT_SECONDS, absent=waits.absent)
    assert late.unbinds == [w.UnbindOp("dune", buy_off=True)]
    assert _plan(added, {LIST: [_item("u1")]}).binds == [w.BindOp("dune", LIST, "u1")]


def test_template_changes_the_summary() -> None:
    plan = _plan(_state(), {LIST: []}, "{title} von {author}")
    assert plan.adds[0].summary == "Dune von Frank Herbert"


def test_bind_skips_completed_and_claimed_items() -> None:
    state = _state()
    other = m.build_book({"title": "Dune", "authors": ["Frank Herbert"]}, now=NOW)
    other["id"] = "aaa"
    other["wishlist"] = {
        **m.build_wishlist("p", buy=True, now=NOW),
        "todo_entity": LIST,
        "todo_uid": "u1",
    }
    state["books"]["aaa"] = other
    items = [_item("u1"), _item("u0", done=True), {"summary": "Dune by Frank Herbert"}]
    plan = _plan(state, {LIST: items})
    assert plan.binds == [] and plan.adds == [
        w.AddOp("dune", LIST, plan.adds[0].summary)
    ]


def test_an_added_item_goes_to_its_own_book() -> None:
    """2 books have the same summary, and only the second one has an added item."""
    state = _state(todo_entity=LIST)
    first = m.clone(state["books"]["dune"])
    first["id"] = "aaa"
    first["wishlist"]["todo_entity"] = None
    state["books"]["aaa"] = first
    plan = _plan(state, {LIST: [_item("u1")]})
    assert plan.binds == [w.BindOp("dune", LIST, "u1")]
    assert [op.book_id for op in plan.adds] == ["aaa"]


def test_unreadable_list_plans_nothing() -> None:
    assert _plan(_state(), {LIST: None}).empty
    assert _plan(_state(), {}).empty
    bound = _state(todo_entity=LIST, todo_uid="u1")
    assert _plan(bound, {LIST: None}).empty


def test_bound_item_states() -> None:
    bound = _state(todo_entity=LIST, todo_uid="u1")
    assert _plan(bound, {LIST: [_item("u1")]}).empty
    plan = _plan(bound, {LIST: [_item("u1", done=True)]})
    assert plan.bought == [w.BoughtOp("dune")] and plan.removes == []


def test_an_item_is_gone_only_after_some_time() -> None:
    bound = _state(todo_entity=LIST, todo_uid="u1")
    plan = _plan(bound, {LIST: []}, now=5.0)
    assert plan.empty and plan.absent == {(LIST, "u1"): 5.0}
    plan = _plan(bound, {LIST: []}, now=604.9, absent=plan.absent)
    assert plan.empty and plan.absent == {(LIST, "u1"): 5.0}
    last = _plan(bound, {LIST: []}, now=605.0, absent=plan.absent)
    assert last.unbinds == [w.UnbindOp("dune", buy_off=True)] and last.absent == {}
    # The item comes back, or the list does not answer: the time starts again.
    for items in ([_item("u1")], None):
        again = _plan(bound, {LIST: items}, now=604.0, absent=plan.absent)
        assert again.empty and again.absent == {}


def test_unwanted_item_becomes_an_orphan() -> None:
    off = _state(buy=False, todo_entity=LIST, todo_uid="u1")
    for items in ([_item("u1")], [_item("u1", done=True)], []):
        plan = _plan(off, {LIST: items})
        assert plan == w.SyncPlan(unbinds=[w.UnbindOp("dune", "u1")])
    assert _plan(off, {LIST: None}).empty
    moved = _state(todo_entity="todo.old", todo_uid="u1")
    # The old list answers, or it can be gone for good.
    for old in ([_item("u1")], None):
        plan = _plan(moved, {LIST: [], "todo.old": old})
        assert plan == w.SyncPlan(unbinds=[w.UnbindOp("dune", "u1")])
    # The item was added, and no read found it before.
    unseen = _state(buy=False, todo_entity=LIST)
    plan = _plan(unseen, {LIST: [_item("u7")]})
    assert plan == w.SyncPlan(unbinds=[w.UnbindOp("dune", "u7")])
    assert _plan(unseen, {LIST: []}) == w.SyncPlan(unbinds=[w.UnbindOp("dune")])


def test_orphans() -> None:
    state = m.empty_state()
    state["todo_orphans"] = [
        {"entity_id": "todo.x", "uid": "y"},
        {"entity_id": LIST, "uid": "open"},
        {"entity_id": LIST, "uid": "done"},
        {"entity_id": LIST, "uid": "gone"},
        {"entity_id": LIST, "uid": "late"},
    ]
    items = [_item("open"), _item("done", done=True)]
    plan = _plan(state, {LIST: items, "todo.x": None}, now=600.0, absent=_gone("gone"))
    assert plan.removes == [w.RemoveOp(LIST, "open")]
    assert plan.drop_orphans == [
        w.DropOrphanOp(LIST, "done"),
        w.DropOrphanOp(LIST, "gone"),
    ]
    assert plan.absent == {(LIST, "late"): 600.0}


def test_a_book_takes_its_orphan_item_back() -> None:
    """Without this, a list that removes no item gets one more at each change."""
    state = _state()
    state["todo_orphans"] = [{"entity_id": LIST, "uid": "u1"}]
    plan = _plan(state, {LIST: [_item("u1")]})
    assert plan == w.SyncPlan(binds=[w.BindOp("dune", LIST, "u1")])
    w.apply_plan(state, plan)
    assert state["todo_orphans"] == []
    assert state["books"]["dune"]["wishlist"]["todo_uid"] == "u1"
    # The book can leave the wishlist during the calls. The row then stays.
    state = _state()
    state["books"]["dune"]["wishlist"] = None
    state["todo_orphans"] = [{"entity_id": LIST, "uid": "u1"}]
    w.apply_plan(state, plan)
    assert len(state["todo_orphans"]) == 1


def test_a_book_that_waits_for_its_item_takes_no_orphan() -> None:
    state = _state(todo_entity=LIST)
    state["todo_orphans"] = [{"entity_id": LIST, "uid": "u1"}]
    plan = _plan(state, {LIST: [_item("u1")]})
    assert plan.binds == [] and plan.adds == []
    assert plan.removes == [w.RemoveOp(LIST, "u1")]


def _apply(state: dict, plan) -> list[str]:
    """Apply a plan that is made for *state* as it is now."""
    return w.apply_plan(state, _now(state, plan))


def _now(state: dict, plan) -> w.SyncPlan:
    plan.entries = {k: dict(b["wishlist"] or {}) for k, b in state["books"].items()}
    return plan


def test_apply_plan() -> None:
    state = _state()
    entry = state["books"]["dune"]["wishlist"]
    add = w.AddOp("dune", LIST, "x")
    assert w.begin_add(state, _now(state, w.SyncPlan(adds=[add])), add)
    assert entry["todo_late"] is True
    assert _apply(state, w.SyncPlan(adds=[add])) == []
    assert "todo_late" not in entry
    assert (entry["todo_entity"], entry["todo_uid"]) == (LIST, None)
    assert entry["todo_summary"] == "x"
    assert _apply(state, w.SyncPlan(binds=[w.BindOp("dune", LIST, "u1")])) == []
    assert (entry["todo_entity"], entry["todo_uid"]) == (LIST, "u1")
    assert "todo_summary" not in entry
    for _ in range(2):
        plan = w.SyncPlan(unbinds=[w.UnbindOp("dune", "u1")])
        entry.update(todo_entity=LIST)
        assert _apply(state, plan) == []
        assert (entry["todo_entity"], entry["todo_uid"]) == (None, None)
        assert entry["buy"] is True
        assert state["todo_orphans"] == [{"entity_id": LIST, "uid": "u1"}]
    state["todo_orphans"] += [
        {"entity_id": LIST, "uid": "u2"},
        {"entity_id": "todo.x", "uid": "u1"},
    ]
    drop = [w.DropOrphanOp(LIST, "u2")]
    plan = w.SyncPlan(removes=[w.RemoveOp(LIST, "u1")], drop_orphans=drop)
    assert _apply(state, plan) == []
    assert state["todo_orphans"] == [{"entity_id": "todo.x", "uid": "u1"}]


def test_apply_plan_tells_which_books_changed() -> None:
    bought = _state(todo_entity=LIST, todo_uid="u1")
    assert _apply(bought, w.SyncPlan(bought=[w.BoughtOp("dune")])) == ["dune"]
    entry = bought["books"]["dune"]["wishlist"]
    assert entry["bought"] is True and entry["buy"] is False
    assert entry["todo_entity"] is None and entry["todo_uid"] is None
    off = _state(todo_entity=LIST, todo_uid="u1")
    plan = w.SyncPlan(unbinds=[w.UnbindOp("dune", buy_off=True)])
    assert _apply(off, plan) == ["dune"]
    entry = off["books"]["dune"]["wishlist"]
    assert entry["buy"] is False and entry["todo_entity"] is None
    assert off["todo_orphans"] == []
    assert _apply(off, plan) == [], "buy is off before the step"


def test_apply_plan_to_a_book_that_left_the_wishlist() -> None:
    plan = w.SyncPlan(
        binds=[w.BindOp("dune", LIST, "u"), w.BindOp("no", LIST, "u")],
        bought=[w.BoughtOp("dune"), w.BoughtOp("no")],
        unbinds=[w.UnbindOp("dune", "u"), w.UnbindOp("no", "u", buy_off=True)],
    )
    state = _state()
    state["books"]["dune"]["wishlist"] = None
    before = m.clone(state)
    assert _apply(state, plan) == []
    assert state == before


def test_an_item_that_no_read_found_becomes_an_orphan() -> None:
    """The book leaves the wishlist, or Buy turns off, before a read finds its item."""
    row = {"entity_id": LIST, "uid": None, "summary": "Old title"}
    state = _state(buy=False, todo_entity=LIST, todo_summary="Old title")
    _apply(state, _plan(state, {LIST: []}))
    entry = state["books"]["dune"]["wishlist"]
    assert entry["todo_entity"] is None and "todo_summary" not in entry
    assert state["todo_orphans"] == [row]
    # 2 books can have the same text, so 2 rows can too.
    w.orphan_item(state, {"todo_entity": LIST, "todo_summary": "Old title"})
    assert state["todo_orphans"] == [row, row]
    items = [_item("u1", "Old title"), _item("u2", "Old title", done=True)]
    plan = _plan(state, {LIST: items})
    assert plan.find_orphans == [w.FindOrphanOp(LIST, "Old title", "u1")]
    assert plan.drop_orphans == [] and plan.absent == {(LIST, "2 Old title"): 0.0}
    _apply(state, plan)
    assert state["todo_orphans"] == [{"entity_id": LIST, "uid": "u1"}, row]
    # The time starts again, because the second row can be newer than the first one.
    plan = _plan(state, {LIST: items}, now=w.ABSENT_SECONDS, absent=plan.absent)
    assert plan.removes == [w.RemoveOp(LIST, "u1")] and plan.drop_orphans == []
    assert plan.absent == {(LIST, "1 Old title"): w.ABSENT_SECONDS}
    _apply(state, plan)
    plan = _plan(state, {LIST: []}, now=2 * w.ABSENT_SECONDS, absent=plan.absent)
    assert plan.drop_orphans == [w.DropOrphanOp(LIST, None, "Old title")]
    _apply(state, plan)
    assert state["todo_orphans"] == []
    _apply(state, plan)
    assert _plan(state, {LIST: None}).empty


def test_a_row_drops_only_its_own_text() -> None:
    state = m.empty_state()
    for entity_id, text in ((LIST, "a"), ("todo.x", "b"), (LIST, "b"), (LIST, "b")):
        w.orphan_item(state, {"todo_entity": entity_id, "todo_summary": text})
    _apply(state, w.SyncPlan(drop_orphans=[w.DropOrphanOp(LIST, None, "b")]))
    left = [(row["entity_id"], row["summary"]) for row in state["todo_orphans"]]
    assert left == [(LIST, "a"), ("todo.x", "b"), (LIST, "b")]
    _apply(state, w.SyncPlan(find_orphans=[w.FindOrphanOp(LIST, "b", "u")]))
    assert state["todo_orphans"][2] == {"entity_id": LIST, "uid": "u"}


def test_an_item_for_a_book_that_left_during_the_call_is_an_orphan() -> None:
    state = _state()
    add = w.AddOp("dune", LIST, "x")
    plan = _now(state, w.SyncPlan(adds=[add]))
    assert w.begin_add(state, plan, add)
    w.orphan_item(state, state["books"]["dune"]["wishlist"])
    state["books"]["dune"]["wishlist"] = None
    row = {"entity_id": LIST, "uid": None, "summary": "x"}
    assert state["todo_orphans"] == [row]
    assert w.apply_plan(state, plan) == []
    assert state["todo_orphans"] == [row]
    # The book comes back. The item is the one of the row, and not of the new entry.
    new = m.build_wishlist("p", buy=True, now="x")
    state["books"]["dune"]["wishlist"] = dict(new)
    assert w.apply_plan(state, plan) == []
    assert state["books"]["dune"]["wishlist"] == new


def test_no_add_starts_for_an_entry_that_changed() -> None:
    state = _state()
    add = w.AddOp("dune", LIST, "x")
    plan = _now(state, w.SyncPlan(adds=[add]))
    state["books"]["dune"]["wishlist"]["buy"] = False
    before = m.clone(state)
    assert not w.begin_add(state, plan, add) and state == before
    state["books"]["dune"]["wishlist"] = None
    assert not w.begin_add(state, plan, add)
    assert not w.begin_add(state, plan, w.AddOp("no", LIST, "x"))


def test_a_late_item_that_does_not_come_is_added_again() -> None:
    """The user did not delete it, so Buy stays on."""
    state = _state()
    add = w.AddOp("dune", LIST, "Old title")
    assert w.begin_add(state, _now(state, w.SyncPlan(adds=[add])), add)
    plan = _plan(state, {LIST: []})
    assert plan.empty
    plan = _plan(state, {LIST: []}, now=w.ABSENT_SECONDS, absent=plan.absent)
    assert plan.unbinds == [w.UnbindOp("dune")]
    assert w.apply_plan(state, plan) == []
    entry = state["books"]["dune"]["wishlist"]
    assert entry["buy"] is True and entry["todo_entity"] is None
    assert "todo_late" not in entry and "todo_summary" not in entry
    assert [op.book_id for op in _plan(state, {LIST: []}).adds] == ["dune"]
    # The item can still come after that time. It is the item of the book then.
    found = _plan(state, {LIST: [_item("u", "Old title")]})
    assert found.find_orphans == [w.FindOrphanOp(LIST, "Old title", "u")]


def test_a_deleted_item_with_an_old_late_mark_turns_buy_off() -> None:
    """Version 0.5.0b3 links an item and does not remove the mark of a newer one."""
    state = _state(todo_entity=LIST, todo_uid="u1", todo_late=True)
    plan = _plan(state, {LIST: []})
    plan = _plan(state, {LIST: []}, now=w.ABSENT_SECONDS, absent=plan.absent)
    assert plan.unbinds == [w.UnbindOp("dune", buy_off=True)]
    w.apply_plan(state, plan)
    entry = state["books"]["dune"]["wishlist"]
    assert entry["buy"] is False and "todo_late" not in entry


def test_a_new_title_does_not_lose_the_added_item() -> None:
    added = _state(todo_entity=LIST, todo_summary="Old title")
    plan = _plan(added, {LIST: [_item("u0"), _item("u1", "Old title")]})
    assert plan.binds == [w.BindOp("dune", LIST, "u1")]


def test_the_calls_of_a_plan() -> None:
    add, other = w.AddOp("a", LIST, "x"), w.AddOp("b", "todo.own", "x")
    removes = [w.RemoveOp(LIST, "u1"), w.RemoveOp("todo.own", "u2")]
    plan = w.SyncPlan(adds=[add, other], removes=list(removes))
    assert plan.calls({LIST: "Books"}) == [*removes, add]
    plan.keep([removes[1], add])
    assert plan == w.SyncPlan(adds=[add], removes=[removes[1]])


def test_orphan_item() -> None:
    state = m.empty_state()
    for entry in (None, {}, {"todo_entity": LIST}, {"todo_uid": "u"}):
        w.orphan_item(state, entry)
    assert state["todo_orphans"] == []
    for _ in range(2):
        w.orphan_item(state, {"todo_entity": LIST, "todo_uid": "u", "buy": True})
    assert state["todo_orphans"] == [{"entity_id": LIST, "uid": "u"}]


def test_rename_list() -> None:
    state = _state(todo_entity=LIST, todo_uid="u1")
    state["books"]["other"] = {"wishlist": None}
    state["people"]["q"] = {"wishlist_todo": "todo.x"}
    state["people"]["r"] = {}
    rows = [{"entity_id": LIST, "uid": "a"}, {"entity_id": "todo.x", "uid": "a"}]
    state["todo_orphans"] = rows
    before = m.clone(state)
    assert w.rename_list(state, "todo.none", "todo.new") == (False, [])
    assert state == before
    assert w.rename_list(state, LIST, "todo.new") == (True, ["p"])
    assert state["people"]["p"]["wishlist_todo"] == "todo.new"
    assert state["people"]["q"]["wishlist_todo"] == "todo.x"
    entry = state["books"]["dune"]["wishlist"]
    assert (entry["todo_entity"], entry["todo_uid"]) == ("todo.new", "u1")
    assert [o["entity_id"] for o in state["todo_orphans"]] == ["todo.new", "todo.x"]
    # Only 1 of the 3 places has the list.
    assert w.rename_list(state, "todo.x", "todo.y") == (True, ["q"])
    state["people"] = {}
    assert w.rename_list(state, "todo.new", "todo.z") == (True, [])
    state["books"] = {}
    assert w.rename_list(state, "todo.z", "todo.a") == (True, [])


def test_which_integrations_give_a_wishlist_list() -> None:
    assert w.is_wishlist_platform("local_todo") and w.is_wishlist_platform(None)
    assert not w.is_wishlist_platform("home_keeper_library")
    assert not w.is_wishlist_platform("home_keeper_media")


def test_plan_flags() -> None:
    assert w.SyncPlan(absent=_gone("u")).empty
    for field, op in (
        ("adds", w.AddOp("b", LIST, "x")),
        ("binds", w.BindOp("b", LIST, "u")),
        ("removes", w.RemoveOp(LIST, "u")),
        ("bought", w.BoughtOp("b")),
        ("unbinds", w.UnbindOp("b")),
        ("find_orphans", w.FindOrphanOp(LIST, "x", "u")),
        ("drop_orphans", w.DropOrphanOp(LIST, "u")),
    ):
        assert not w.SyncPlan(**{field: [op]}).empty, field


def test_a_problem_with_1_book_does_not_stop_the_other_ones() -> None:
    state = _state()
    second = m.clone(state["books"]["dune"])
    second["wishlist"]["person_id"] = "q"
    state["books"]["emma"] = {**second, "id": "emma"}
    third = m.clone(second)
    third["wishlist"]["buy"] = False
    state["books"]["a"] = {**third, "id": "a"}
    state["people"]["q"] = {"wishlist_todo": "todo.q"}
    plan = _plan(state, {LIST: None, "todo.q": []})
    assert [op.book_id for op in plan.adds] == ["emma"]
    state["books"]["emma"]["wishlist"].update(todo_entity="todo.q", todo_uid="u")
    unbinds = [w.UnbindOp("gone", "x"), w.UnbindOp("emma", "u")]
    _apply(state, w.SyncPlan(unbinds=unbinds))
    assert state["todo_orphans"] == [{"entity_id": "todo.q", "uid": "u"}]


def test_a_step_for_an_entry_that_changed_has_no_effect() -> None:
    """The book leaves the wishlist and comes back while a call of the plan runs."""
    summary = "Dune by Frank Herbert"
    gone = {(LIST, "u"): -w.ABSENT_SECONDS}
    for entry, items, field in (
        ({"todo_entity": LIST, "todo_uid": "u"}, [], "unbinds"),
        ({"todo_entity": LIST, "todo_uid": "u"}, [_item("u", done=True)], "bought"),
        ({}, [_item("u", summary)], "binds"),
    ):
        state = _state(**entry)
        plan = _plan(state, {LIST: items}, absent=gone)
        assert getattr(plan, field), field
        state["books"]["dune"]["wishlist"] = m.build_wishlist("p", buy=True, now="x")
        before = m.clone(state)
        assert w.apply_plan(state, plan) == [], field
        assert state == before, field


def test_a_late_item_does_not_take_the_item_of_another_book() -> None:
    """2 books have the same summary, and only the item of the second one arrives."""
    state = _state()
    state["books"]["other"] = m.clone(state["books"]["dune"])
    first, second = w.AddOp("dune", LIST, "x"), w.AddOp("other", LIST, "x")
    plan = _now(state, w.SyncPlan(adds=[first, second]))
    assert w.begin_add(state, plan, first) and w.begin_add(state, plan, second)
    plan.keep([second])
    w.apply_plan(state, plan)
    plan = _plan(state, {LIST: [_item("u", "x")]})
    assert plan.binds == [w.BindOp("other", LIST, "u")]
