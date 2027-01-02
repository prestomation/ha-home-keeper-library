"""Component tests: the wishlist sync with a to-do list that gives problems."""

from __future__ import annotations

import asyncio
from datetime import timedelta

import pytest
from ha_harness import MockConfigEntry, async_capture_events, async_fire_time_changed
from homeassistant.components.todo import (
    DATA_COMPONENT,
    TodoItem,
    TodoItemStatus,
    TodoListEntity,
)
from homeassistant.core import Service
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.setup import async_setup_component

BOB = "p_bob"
WS = "home_keeper_library/"


def _list(hass, entity_id: str):
    return hass.data[DATA_COMPONENT].get_entity(entity_id)


def _open(hass, entity_id: str) -> list[str]:
    return [
        item.summary
        for item in _list(hass, entity_id).todo_items or []
        if item.status == TodoItemStatus.NEEDS_ACTION
    ]


@pytest.fixture(autouse=True)
def update_takes_time(request, monkeypatch) -> None:
    """The clock goes on while a list reads its server, also if a test stops it."""
    if "freezer" not in request.fixturenames:
        return
    freezer = request.getfixturevalue("freezer")
    real = TodoListEntity.async_update_ha_state

    async def update(self, force_refresh: bool = False) -> None:
        freezer.tick(timedelta(milliseconds=1))
        await real(self, force_refresh)

    monkeypatch.setattr(TodoListEntity, "async_update_ha_state", update)


async def _settle(hass) -> None:
    await hass.async_block_till_done(wait_background_tasks=True)


async def _sweep(hass, freezer, minutes: int = 11) -> None:
    freezer.tick(timedelta(minutes=minutes))
    async_fire_time_changed(hass)
    await _settle(hass)


async def _set_items(hass, entity_id: str, items: list[TodoItem] | None) -> None:
    entity = _list(hass, entity_id)
    entity._attr_todo_items = items
    entity.async_write_ha_state()
    await _settle(hass)


@pytest.fixture
async def emma(hass, setup_entry, call, todo_list):
    """Give Bob the list `todo.books` with 1 book to buy. Return its wishlist."""
    await call("set_person_settings", {"person_id": BOB, "wishlist_todo": todo_list})
    book = (await call("add_book", {"title": "Emma", "lookup": False}))["book"]
    data = {"book_id": book["id"], "person_id": BOB, "buy": True}
    await call("add_to_wishlist", data)
    await _settle(hass)
    assert _open(hass, todo_list) == ["Emma"]

    def wishlist() -> dict:
        books = setup_entry.runtime_data.store.state["books"]
        return {"book_id": book["id"], **books[book["id"]]["wishlist"]}

    assert wishlist()["todo_uid"]
    return wishlist


@pytest.fixture
async def second_list(hass) -> str:
    """Another in-memory to-do list."""
    entry = MockConfigEntry(domain="fake_todo", title="Shop")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await _settle(hass)
    return "todo.shop"


@pytest.mark.parametrize("lost", [[], None])
async def test_a_list_that_loses_its_items_keeps_buy(
    hass, emma, todo_list, freezer, lost
) -> None:
    items = list(_list(hass, todo_list).todo_items)
    await _set_items(hass, todo_list, lost)
    assert emma()["buy"] is True
    await _sweep(hass, freezer, 5)
    assert emma()["buy"] is True
    await _set_items(hass, todo_list, items)
    await _sweep(hass, freezer)
    assert emma()["buy"] is True
    assert _open(hass, todo_list) == ["Emma"]


async def test_a_deleted_item_turns_buy_off_later(
    hass, emma, todo_list, freezer
) -> None:
    updated = async_capture_events(hass, "home_keeper_library_book_updated")
    await _set_items(hass, todo_list, [])
    await _sweep(hass, freezer)
    assert emma()["buy"] is False
    assert [e.data["book_id"] for e in updated] == [emma()["book_id"]]
    assert emma()["todo_uid"] is None and emma()["todo_entity"] is None
    await _sweep(hass, freezer)
    assert _open(hass, todo_list) == []


@pytest.mark.parametrize("leave", ["update_wishlist", "remove_from_wishlist"])
async def test_a_refused_removal_is_tried_again(
    hass, setup_entry, call, emma, todo_list, freezer, monkeypatch, leave
) -> None:
    async def refuse(uids: list[str]) -> None:
        raise HomeAssistantError("The list is read-only now")

    data = {"book_id": emma()["book_id"]}
    if leave == "update_wishlist":
        data["buy"] = False
    with monkeypatch.context() as patch:
        patch.setattr(_list(hass, todo_list), "async_delete_todo_items", refuse)
        await call(leave, data)
        await _settle(hass)
        assert _open(hass, todo_list) == ["Emma"]
    await _sweep(hass, freezer)
    assert _open(hass, todo_list) == []
    assert setup_entry.runtime_data.store.state["todo_orphans"] == []


async def test_a_new_list_replaces_a_list_that_is_gone(
    hass, call, emma, todo_list, second_list
) -> None:
    entry_id = er.async_get(hass).async_get(todo_list).config_entry_id
    assert await hass.config_entries.async_remove(entry_id)
    await _settle(hass)
    assert hass.states.get(todo_list) is None
    await call("set_person_settings", {"person_id": BOB, "wishlist_todo": second_list})
    await _settle(hass)
    assert _open(hass, second_list) == ["Emma"]
    assert emma()["todo_entity"] == second_list and emma()["todo_uid"]


async def test_a_list_with_another_entity_id_is_followed(
    hass, setup_entry, call, emma, todo_list, freezer
) -> None:
    changed = async_capture_events(hass, "home_keeper_library_person_settings_updated")
    uid = emma()["todo_uid"]
    store = setup_entry.runtime_data.store
    er.async_get(hass).async_update_entity(todo_list, new_entity_id="todo.to_buy")
    await _settle(hass)
    assert store.state["people"][BOB]["wishlist_todo"] == "todo.to_buy"
    assert [e.data["changed_fields"] for e in changed] == [["wishlist_todo"]]
    assert (emma()["todo_entity"], emma()["todo_uid"]) == ("todo.to_buy", uid)
    await call("remove_from_wishlist", {"book_id": emma()["book_id"]})
    await _settle(hass)
    assert _open(hass, "todo.to_buy") == []
    # Another entity that gets a new id changes nothing.
    revision = store.revision
    er.async_get(hass).async_update_entity(
        "todo.home_keeper_library_bob_to_read", new_entity_id="todo.bob_reads"
    )
    await _settle(hass)
    assert store.revision == revision


async def test_a_list_that_shows_an_item_late_gets_it_once(
    hass, setup_entry, call, todo_list, monkeypatch
) -> None:
    """A list of a cloud service can show a new item only at its next update."""
    entity = _list(hass, todo_list)
    added = []

    async def add(item: TodoItem) -> None:
        added.append(TodoItem(summary=item.summary, uid=f"u{len(added)}"))

    monkeypatch.setattr(entity, "async_create_todo_item", add)
    await call("set_person_settings", {"person_id": BOB, "wishlist_todo": todo_list})
    book = (await call("add_book", {"title": "Emma", "lookup": False}))["book"]
    data = {"book_id": book["id"], "person_id": BOB, "buy": True}
    await call("add_to_wishlist", data)
    await _settle(hass)
    assert [item.summary for item in added] == ["Emma"]


async def test_a_list_of_books_or_media_to_read_is_no_wishlist_list(
    hass, setup_entry, call, ws, todo_list
) -> None:
    media = er.async_get(hass).async_get_or_create(
        "todo", "home_keeper_media", "bob", suggested_object_id="bob_to_watch"
    )
    hass.states.async_set(media.entity_id, "0")
    own = "todo.home_keeper_library_bob_to_read"
    for entity_id in (own, media.entity_id):
        with pytest.raises(ServiceValidationError) as err:
            await call(
                "set_person_settings", {"person_id": BOB, "wishlist_todo": entity_id}
            )
        assert err.value.translation_key == "todo_entity_not_found"
    client = await ws("admin")
    await client.send_json_auto_id({"type": WS + "list_todo_entities"})
    reply = await client.receive_json()
    assert reply["result"]["entities"] == [{"entity_id": todo_list, "name": "Books"}]


async def test_a_refused_add_is_tried_again(
    hass, setup_entry, call, todo_list, freezer, monkeypatch
) -> None:
    async def refuse(item: TodoItem) -> None:
        raise HomeAssistantError("The list is read-only now")

    await call("set_person_settings", {"person_id": BOB, "wishlist_todo": todo_list})
    book = (await call("add_book", {"title": "Emma", "lookup": False}))["book"]
    with monkeypatch.context() as patch:
        patch.setattr(_list(hass, todo_list), "async_create_todo_item", refuse)
        data = {"book_id": book["id"], "person_id": BOB, "buy": True}
        await call("add_to_wishlist", data)
        await _settle(hass)
    state = setup_entry.runtime_data.store.state
    assert state["books"][book["id"]]["wishlist"]["todo_late"] is True
    await _sweep(hass, freezer)
    assert _open(hass, todo_list) == ["Emma"]


async def test_an_old_choice_of_a_to_read_list_gets_no_item(
    hass, setup_entry, call
) -> None:
    """A person can have such a list from before the check."""
    own = "todo.home_keeper_library_bob_to_read"
    store = setup_entry.runtime_data.store
    await store.set_person_settings(BOB, {"wishlist_todo": own})
    book = (await call("add_book", {"title": "Emma", "lookup": False}))["book"]
    data = {"book_id": book["id"], "person_id": BOB, "buy": True}
    await call("add_to_wishlist", data)
    await _settle(hass)
    assert _open(hass, own) == []
    assert len(store.state["books"]) == 1


async def test_a_change_during_a_pass_is_not_lost(
    hass, setup_entry, emma, todo_list, monkeypatch
) -> None:
    """Buy goes off while a pass with no step reads the list."""
    runtime = setup_entry.runtime_data
    sync = runtime.wishlist_sync
    real = sync._read
    changes = []

    async def slow(entity_id: str):
        await asyncio.sleep(0)
        items = await real(entity_id)
        if not changes:
            changes.append(entity_id)
            await hass.async_create_task(
                runtime.store.update_wishlist(emma()["book_id"], {"buy": False})
            )
            return None
        return items

    monkeypatch.setattr(sync, "_read", slow)
    sync.async_schedule()
    await _settle(hass)
    assert _open(hass, todo_list) == []


async def test_a_rename_waits_for_a_pass(hass, setup_entry, emma, todo_list) -> None:
    async with setup_entry.runtime_data.wishlist_sync._lock:
        er.async_get(hass).async_update_entity(todo_list, new_entity_id="todo.to_buy")
        for _ in range(20):
            await asyncio.sleep(0)
        assert emma()["todo_entity"] == todo_list
    await _settle(hass)
    assert emma()["todo_entity"] == "todo.to_buy"


@pytest.mark.parametrize("step", ["buy_off", "remove", "other_list"])
async def test_an_item_that_shows_late_goes_away_if_nobody_wants_it(
    hass, setup_entry, call, todo_list, second_list, monkeypatch, step
) -> None:
    """The book changes before the list shows its new item."""
    entity = _list(hass, todo_list)
    late = []

    async def add(item: TodoItem) -> None:
        new = TodoItem(summary=item.summary, uid="u1", status=item.status)
        late.append(new)

    monkeypatch.setattr(entity, "async_create_todo_item", add)
    await call("set_person_settings", {"person_id": BOB, "wishlist_todo": todo_list})
    book = (await call("add_book", {"title": "Emma", "lookup": False}))["book"]
    data = {"book_id": book["id"], "person_id": BOB, "buy": True}
    await call("add_to_wishlist", data)
    await _settle(hass)
    assert len(late) == 1
    if step == "buy_off":
        await call("update_wishlist", {"book_id": book["id"], "buy": False})
    elif step == "remove":
        await call("remove_from_wishlist", {"book_id": book["id"]})
    else:
        other = {"person_id": BOB, "wishlist_todo": second_list}
        await call("set_person_settings", other)
    await _settle(hass)
    await _set_items(hass, todo_list, late)
    assert _open(hass, todo_list) == []
    assert _open(hass, second_list) == (["Emma"] if step == "other_list" else [])
    assert setup_entry.runtime_data.store.state["todo_orphans"] == []


@pytest.mark.parametrize("error", [TimeoutError, HomeAssistantError, "sync", "service"])
async def test_an_item_of_a_call_with_no_answer_is_added_once(
    hass, setup_entry, call, todo_list, freezer, monkeypatch, error
) -> None:
    """The item comes some minutes after a time-out or a reload of the library."""
    entity = _list(hass, todo_list)
    real = entity.async_create_todo_item
    sent: list[TodoItem] = []
    waits, ends = asyncio.Event(), asyncio.Event()

    async def slow(item: TodoItem) -> None:
        sent.append(item)
        if isinstance(error, str):
            waits.set()
            await ends.wait()
            return
        raise error("no answer")

    monkeypatch.setattr(entity, "async_create_todo_item", slow)
    await call("set_person_settings", {"person_id": BOB, "wishlist_todo": todo_list})
    book = (await call("add_book", {"title": "Emma", "lookup": False}))["book"]
    data = {"book_id": book["id"], "person_id": BOB, "buy": True}
    store = setup_entry.runtime_data.store
    if error == "sync":
        await store.add_to_wishlist(book["id"], BOB, buy=True)
    else:
        # The service waits for the sync.
        service = hass.async_create_task(call("add_to_wishlist", data))
    if isinstance(error, str):
        await waits.wait()
        revision = store.revision
        assert await hass.config_entries.async_reload(setup_entry.entry_id)
        ends.set()
    if error != "sync":
        await service
    if isinstance(error, str):
        assert store.revision == revision, "the old store writes nothing"
    await _settle(hass)
    await _sweep(hass, freezer, 5)
    await _settle(hass)
    assert len(sent) == 1
    await real(sent[0])
    await _settle(hass)
    await _sweep(hass, freezer, 11)
    assert len(sent) == 1 and _open(hass, todo_list) == ["Emma"]
    entry = setup_entry.runtime_data.store.state["books"][book["id"]]["wishlist"]
    assert entry["buy"] is True and entry["todo_uid"]
    assert "todo_late" not in entry


@pytest.mark.parametrize("held", ["lock", "read", "link", "save"])
async def test_a_stopped_sync_makes_no_call_and_no_change(
    hass, setup_entry, call, todo_list, second_list, monkeypatch, held
) -> None:
    """The sync stops while a pass waits that has an item to add or to link."""
    # The state of an empty list is unknown, and the sync then has no step.
    title = "Emma" if held == "link" else "Milk"
    item = TodoItem(summary=title, uid="1", status=TodoItemStatus.NEEDS_ACTION)
    await _set_items(hass, todo_list, [item])
    await _set_items(hass, second_list, [item])
    store = setup_entry.runtime_data.store
    sync = setup_entry.runtime_data.wishlist_sync
    await call("set_person_settings", {"person_id": BOB, "wishlist_todo": todo_list})
    book = (await call("add_book", {"title": "Emma", "lookup": False}))["book"]
    await _settle(hass)
    # Only the run of this test does the step.
    await sync._lock.acquire()
    await store.add_to_wishlist(book["id"], BOB, buy=True)
    sync._pending.cancel()
    # The sync reads 2 lists.
    store.state["todo_orphans"].append({"entity_id": second_list, "uid": "2"})
    sent: list[TodoItem] = []

    async def add(item: TodoItem) -> None:
        sent.append(item)

    monkeypatch.setattr(_list(hass, todo_list), "async_create_todo_item", add)
    waits, ends = asyncio.Event(), asyncio.Event()

    def slow(real):
        async def wait(*args):
            reply = await real(*args)
            waits.set()
            await ends.wait()
            return reply

        return wait

    if held != "lock":
        sync._lock.release()
    if held in ("read", "link"):
        monkeypatch.setattr(sync, "_read", slow(sync._read))
    elif held == "save":
        real = store.begin_wishlist_add
        monkeypatch.setattr(store, "begin_wishlist_add", slow(real))
    run = hass.async_create_task(sync.async_run())
    if held == "lock":
        await asyncio.sleep(0)
    else:
        await waits.wait()
    before = store.revision
    sync.async_stop()
    calls = async_capture_events(hass, "call_service")
    if held == "lock":
        sync._lock.release()
    ends.set()
    await run
    assert sent == [] and store.revision == before
    assert [event.data["service"] for event in calls] == []
    assert sync._track is None, "it follows no list"


@pytest.fixture
async def lost(hass, emma, call, todo_list, freezer):
    """The list loses its 2 items by mistake. Return them and the wishlists."""
    book = (await call("add_book", {"title": "Dune *1*", "lookup": False}))["book"]
    data = {"book_id": book["id"], "person_id": BOB, "buy": True}
    await call("add_to_wishlist", data)
    await _settle(hass)
    items = list(_list(hass, todo_list).todo_items)
    assert len(items) == 2
    await _set_items(hass, todo_list, [])
    await _sweep(hass, freezer)
    return items


def _issues(hass) -> list[ir.IssueEntry]:
    issues = ir.async_get(hass).issues.values()
    return [i for i in issues if i.active and i.issue_id.startswith("wishlist_")]


def _buy(setup_entry) -> dict[str, bool]:
    books = setup_entry.runtime_data.store.state["books"].values()
    return {book["title"]: book["wishlist"]["buy"] for book in books}


@pytest.fixture
async def question(hass, lost, hass_client):
    """Open the question as an admin. The result sends 1 of the 2 answers."""
    assert await async_setup_component(hass, "repairs", {})
    client = await hass_client()
    url = "/api/repairs/issues/fix"

    async def ask():
        async def answer(option: str) -> None:
            data = {"next_step_id": option}
            reply = await client.post(f"{url}/{menu['flow_id']}", json=data)
            assert (await reply.json())["type"] == "create_entry"
            await _settle(hass)

        (issue,) = _issues(hass)
        data = {"handler": issue.domain, "issue_id": issue.issue_id}
        menu = await (await client.post(url, json=data)).json()
        assert menu["menu_options"] == ["buy_off", "put_back"]
        answer.texts = menu["description_placeholders"]
        return answer

    return ask


async def test_2_items_that_go_at_once_need_an_answer(
    hass, setup_entry, lost, question, todo_list, freezer
) -> None:
    """Buy stays on until the user says something."""
    await _sweep(hass, freezer, 15)
    assert _buy(setup_entry) == {"Emma": True, "Dune *1*": True}
    (issue,) = _issues(hass)
    assert issue.is_fixable and issue.severity == ir.IssueSeverity.WARNING
    updated = async_capture_events(hass, "home_keeper_library_book_updated")
    answer = await question()
    assert answer.texts == {"list": "Books", "books": "- Dune \\*1\\*\n- Emma"}
    await answer("buy_off")
    assert _buy(setup_entry) == {"Emma": False, "Dune *1*": False}
    assert len(updated) == 2 and _issues(hass) == []


async def test_put_back_leaves_1_item_for_each_book(
    hass, setup_entry, lost, question, todo_list, freezer
) -> None:
    answer = await question()
    await answer("put_back")
    assert sorted(_open(hass, todo_list)) == ["Dune *1*", "Emma"]
    assert _issues(hass) == []
    # The list shows its old items again.
    new = list(_list(hass, todo_list).todo_items)
    await _set_items(hass, todo_list, [*lost, *new])
    assert _list(hass, todo_list).todo_items == new
    assert _buy(setup_entry) == {"Emma": True, "Dune *1*": True}


async def test_the_question_goes_when_the_items_come_back(
    hass, setup_entry, lost, question, todo_list
) -> None:
    answer = await question()
    await _set_items(hass, todo_list, lost)
    assert _issues(hass) == []
    # An answer to an old question changes nothing.
    await answer("buy_off")
    assert _buy(setup_entry) == {"Emma": True, "Dune *1*": True}


async def test_an_answer_is_only_for_the_books_in_the_question(
    hass, setup_entry, call, lost, question, todo_list, freezer
) -> None:
    (issue,) = _issues(hass)
    answer = await question()
    # The user also ignores the issue.
    ir.async_ignore_issue(hass, issue.domain, issue.issue_id, True)
    book = (await call("add_book", {"title": "Persuasion", "lookup": False}))["book"]
    data = {"book_id": book["id"], "person_id": BOB, "buy": True}
    await call("add_to_wishlist", data)
    await _settle(hass)
    await _set_items(hass, todo_list, [])
    await _sweep(hass, freezer)
    (issue,) = _issues(hass)
    assert issue.dismissed_version is None, "a new book asks again"
    assert "Persuasion" in (await question()).texts["books"]
    await answer("buy_off")
    assert _buy(setup_entry) == {"Emma": False, "Dune *1*": False, "Persuasion": True}
    assert (await question()).texts["books"] == "- Persuasion"


async def test_the_question_comes_back_after_a_restart(
    hass, setup_entry, call, lost, freezer
) -> None:
    (issue,) = _issues(hass)
    assert await hass.config_entries.async_unload(setup_entry.entry_id)
    assert _issues(hass) == []
    # A stop of Home Assistant leaves the issue that a user ignored in the registry.
    ir.async_create_issue(
        hass,
        issue.domain,
        issue.issue_id,
        is_fixable=True,
        severity=ir.IssueSeverity.WARNING,
        translation_key=issue.translation_key,
    )
    ir.async_ignore_issue(hass, issue.domain, issue.issue_id, True)
    assert await hass.config_entries.async_setup(setup_entry.entry_id)
    await _settle(hass)
    await _sweep(hass, freezer)
    (issue,) = _issues(hass)
    assert issue.dismissed_version is None
    # No book is on a wishlist, so no list is read.
    for book_id in setup_entry.runtime_data.store.state["books"]:
        await call("remove_from_wishlist", {"book_id": book_id})
    await _sweep(hass, freezer)
    await _sweep(hass, freezer)
    assert _issues(hass) == []


@pytest.mark.parametrize("problem", ["error", "no answer", "unavailable"])
async def test_an_old_answer_of_the_list_is_no_proof(
    hass, emma, todo_list, freezer, monkeypatch, problem
) -> None:
    """The list cannot ask its server, so nobody knows if the item is gone."""
    entity = _list(hass, todo_list)

    async def update(*_args) -> None:
        if problem == "unavailable":
            entity._attr_available = False
            entity.async_write_ha_state()

    with monkeypatch.context() as patch:
        if problem == "error":
            services = hass.services.async_services_internal()["homeassistant"]

            async def fail(_call) -> None:
                raise HomeAssistantError("The server is down")

            broken = Service(fail, None, "homeassistant", "update_entity")
            patch.setitem(services, "update_entity", broken)
        elif problem == "unavailable":
            patch.setattr(entity, "async_update", update, raising=False)
        else:
            patch.setattr(entity, "async_update_ha_state", update)
        await _set_items(hass, todo_list, [])
        for _ in range(3):
            await _sweep(hass, freezer)
        assert emma()["buy"] is True
    entity._attr_available = True
    entity.async_write_ha_state()
    await _settle(hass)
    for _ in range(3):
        await _sweep(hass, freezer)
    assert emma()["buy"] is False


async def test_a_refresh_shows_the_item_again(
    hass, emma, todo_list, freezer, monkeypatch
) -> None:
    """The entity reads its server only now and then. The wrong answer was short."""
    entity = _list(hass, todo_list)
    items = list(entity.todo_items)

    async def update() -> None:
        entity._attr_todo_items = items

    monkeypatch.setattr(entity, "async_update", update, raising=False)
    await _set_items(hass, todo_list, [])
    await _sweep(hass, freezer)
    assert emma()["buy"] is True and _open(hass, todo_list) == ["Emma"]


async def test_an_answer_follows_a_list_with_another_entity_id(
    hass, setup_entry, lost, question, todo_list
) -> None:
    answer = await question()
    er.async_get(hass).async_update_entity(todo_list, new_entity_id="todo.to_buy")
    await _settle(hass)
    assert len(_issues(hass)) == 1
    await answer("buy_off")
    assert _buy(setup_entry) == {"Emma": False, "Dune *1*": False}
    assert _issues(hass) == []


async def test_buy_off_answers_the_question_while_the_list_is_away(
    hass, setup_entry, call, lost, todo_list
) -> None:
    entity = _list(hass, todo_list)
    entity._attr_available = False
    entity.async_write_ha_state()
    await _settle(hass)
    assert len(_issues(hass)) == 1
    for book_id in setup_entry.runtime_data.store.state["books"]:
        await call("update_wishlist", {"book_id": book_id, "buy": False})
    await _settle(hass)
    assert _issues(hass) == []


async def test_a_user_who_is_not_an_admin_learns_nothing_from_the_issue(
    hass, lost, question, ws, todo_list, hass_client, hass_read_only_access_token
) -> None:
    """Home Assistant shows an issue to each user, and its flow only to an admin."""
    texts = (await question()).texts
    client = await ws("user")
    await client.send_json_auto_id({"type": "repairs/list_issues"})
    reply = (await client.receive_json())["result"]["issues"]
    (issue,) = [i for i in reply if i["translation_key"] == "wishlist_books_gone"]
    assert issue["translation_placeholders"] is None
    names = {"domain": issue["domain"], "issue_id": issue["issue_id"]}
    await client.send_json_auto_id({"type": "repairs/get_issue_data", **names})
    data = (await client.receive_json())["result"]
    assert data == {"issue_data": None}
    for private in ("Emma", "Dune", todo_list, texts["list"]):
        assert private not in str(issue)
    user = await hass_client(hass_read_only_access_token)
    body = {"handler": issue["domain"], "issue_id": issue["issue_id"]}
    flow = await user.post("/api/repairs/issues/fix", json=body)
    assert flow.status == 401
