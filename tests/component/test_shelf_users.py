"""Component tests: another integration that keeps items on the shelves."""

from __future__ import annotations

import pytest
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.dispatcher import async_dispatcher_connect

from custom_components.home_keeper_library import shelf_users
from custom_components.home_keeper_library.const import SIGNAL_STORE_CHANGED

OTHER = {"domain": "my_media", "name": "My Media"}


async def _shelf(call) -> dict:
    room = (await call("add_room", {"name": "Den"}))["room"]
    data = {"room_id": room["id"], "name": "Left"}
    case = (await call("add_bookcase", data))["bookcase"]
    data = {"bookcase_id": case["id"], "name": "Top"}
    return (await call("add_shelf", data))["shelf"]


async def test_a_shelf_with_other_items_needs_force(
    hass, setup_entry, call, shelf_user
) -> None:
    shelf = await _shelf(call)
    shelf_user({shelf["id"]: 3})
    with pytest.raises(ServiceValidationError) as info:
        await call("delete_shelf", {"shelf_id": shelf["id"]})
    assert info.value.translation_key == "shelf_has_other_items"
    assert info.value.translation_placeholders == {"count": "3", "names": "My Media"}
    await call("delete_shelf", {"shelf_id": shelf["id"], "force": True})
    assert setup_entry.runtime_data.store.state["shelves"] == {}


async def test_the_error_counts_the_copies_and_the_other_items(
    hass, setup_entry, call, shelf_user
) -> None:
    shelf = await _shelf(call)
    book = (await call("add_book", {"title": "Dune", "lookup": False}))["book"]
    await call("add_copy", {"book_id": book["id"], "shelf_id": shelf["id"]})
    with pytest.raises(ServiceValidationError) as info:
        await call("delete_shelf", {"shelf_id": shelf["id"]})
    assert info.value.translation_key == "shelf_not_empty"
    shelf_user({shelf["id"]: 30})
    with pytest.raises(ServiceValidationError) as info:
        await call("delete_shelf", {"shelf_id": shelf["id"]})
    assert info.value.translation_key == "shelf_has_copies_and_items"
    assert info.value.translation_placeholders == {
        "copies": "1",
        "count": "30",
        "names": "My Media",
    }


async def test_an_unknown_count_needs_force(hass, setup_entry, call) -> None:
    def broken() -> dict[str, int]:
        raise RuntimeError("not ready")

    shelf = await _shelf(call)
    book = (await call("add_book", {"title": "Dune", "lookup": False}))["book"]
    await call("add_copy", {"book_id": book["id"], "shelf_id": shelf["id"]})
    user = shelf_users.ShelfUser("my_media", "My Media", broken)
    shelf_users.async_register_shelf_user(hass, user)
    with pytest.raises(ServiceValidationError) as info:
        await call("delete_shelf", {"shelf_id": shelf["id"]})
    assert info.value.translation_key == "shelf_items_unknown"
    assert info.value.translation_placeholders == {"names": "My Media"}
    await call("delete_shelf", {"shelf_id": shelf["id"], "force": True})


async def test_a_forced_room_delete_fires_shelf_removed(
    hass, setup_entry, call
) -> None:
    shelf = await _shelf(call)
    fired = []
    hass.bus.async_listen("home_keeper_library_shelf_removed", fired.append)
    room = next(iter(setup_entry.runtime_data.store.state["rooms"]))
    await call("delete_room", {"room_id": room, "force": True})
    await hass.async_block_till_done()
    assert [event.data["shelf_id"] for event in fired] == [shelf["id"]]


async def test_an_import_of_missing_shelves_keeps_the_room(
    hass, setup_entry, call
) -> None:
    """The recipe of docs/INTEGRATING.md: send only the records that are missing."""
    data = {"name": "Den", "area_id": None}
    room = (await call("add_room", data))["room"]
    data = {"room_id": room["id"], "name": "Left", "note": "oak"}
    case = (await call("add_bookcase", data))["bookcase"]
    new_id = "a" * 32
    shelves = [{"id": new_id, "bookcase_id": case["id"], "name": "Top"}]
    reply = await call("import_data", {"document": {"format": 1, "shelves": shelves}})
    assert reply["ok"]
    state = setup_entry.runtime_data.store.state
    assert state["rooms"][room["id"]] == room
    assert state["bookcases"][case["id"]] == case
    assert state["shelves"][new_id]["bookcase_id"] == case["id"]


async def test_an_empty_shelf_needs_no_force(
    hass, setup_entry, call, shelf_user
) -> None:
    shelf = await _shelf(call)
    shelf_user({"another shelf": 3})
    await call("delete_shelf", {"shelf_id": shelf["id"]})


async def test_each_user_reads_the_counts(
    hass, setup_entry, call, shelf_user, ws
) -> None:
    shelf = await _shelf(call)
    remove = shelf_user({shelf["id"]: 2})
    for who in ("admin", "user"):
        reply = await call("list_locations", {}, as_=who)
        row = reply["rooms"][0]["bookcases"][0]["shelves"][0]
        assert row["copies"] == 0
        assert row["other_items"] == [{**OTHER, "count": 2}]
        client = await ws(who)
        await client.send_json({"id": 1, "type": "home_keeper_library/get_state"})
        state = (await client.receive_json())["result"]
        assert state["shelf_users"] == [
            {
                **OTHER,
                "shelf_path": None,
                "shelves": {shelf["id"]: 2},
                "failed": False,
            }
        ]
    remove()
    reply = await call("list_locations")
    assert reply["rooms"][0]["bookcases"][0]["shelves"][0]["other_items"] == []


@pytest.mark.parametrize("registered", [True, False])
async def test_a_reload_tells_an_open_tab_about_the_items(
    hass, setup_entry, call, shelf_user, registered
) -> None:
    if registered:
        shelf_user({"s": 1})
    seen = []
    async_dispatcher_connect(hass, SIGNAL_STORE_CHANGED, seen.append)
    assert await hass.config_entries.async_reload(setup_entry.entry_id)
    await hass.async_block_till_done()
    assert len(seen) == int(registered)


async def test_a_changed_count_reaches_an_open_tab_after_a_reload(
    hass, setup_entry, call, shelf_user, ws
) -> None:
    shelf_user({"s": 1})
    assert await hass.config_entries.async_reload(setup_entry.entry_id)
    await hass.async_block_till_done()
    assert len(shelf_users.registry(hass).rows()) == 1
    client = await ws("admin")
    await client.send_json({"id": 1, "type": "home_keeper_library/subscribe"})
    assert (await client.receive_json())["success"]
    shelf_users.async_shelf_items_changed(hass)
    assert (await client.receive_json())["event"]["type"] == "changed"
    assert await hass.config_entries.async_unload(setup_entry.entry_id)
    assert shelf_users.registry(hass).on_change is None
    shelf_users.async_shelf_items_changed(hass)


async def test_list_locations_counts_books_and_copies(hass, setup_entry, call) -> None:
    shelf = await _shelf(call)
    book = (await call("add_book", {"title": "Dune"}))["book"]
    for _ in range(2):
        data = {"book_id": book["id"], "shelf_id": shelf["id"]}
        await call("add_copy", data)
    reply = await call("list_locations", {}, as_="user")
    row = reply["rooms"][0]["bookcases"][0]["shelves"][0]
    assert (row["books"], row["copies"]) == (1, 2)
    await call("delete_book", {"book_id": book["id"]})
    row = (await call("list_locations"))["rooms"][0]["bookcases"][0]["shelves"][0]
    assert (row["books"], row["copies"]) == (0, 0)
