"""The registry of the integrations that keep items on the shelves."""

from __future__ import annotations

import logging
from types import SimpleNamespace

import pytest
from ex import shelf_users as su


def _user(domain: str = "my_media", name: str = "My Media", **counts: int):
    return su.ShelfUser(domain, name, lambda: counts)


def test_rows_are_sorted_and_hold_only_shelves_with_items() -> None:
    reg = su.ShelfUserRegistry()
    assert reg.rows() == []
    reg.register(_user("z_games", "A Games", s1=1))
    reg.register(_user(s1=2, s2=0, s3=-1))
    assert reg.rows() == [
        {
            "domain": "z_games",
            "name": "A Games",
            "shelf_path": None,
            "shelves": {"s1": 1},
            "failed": False,
        },
        {
            "domain": "my_media",
            "name": "My Media",
            "shelf_path": None,
            "shelves": {"s1": 2},
            "failed": False,
        },
    ]


def test_integrations_with_1_name_are_sorted_by_domain() -> None:
    reg = su.ShelfUserRegistry()
    reg.register(_user("b", "Same"))
    reg.register(_user("a", "Same"))
    assert [row["domain"] for row in reg.rows()] == ["a", "b"]


def test_the_counts_are_read_each_time() -> None:
    counts = {"s1": 1}
    reg = su.ShelfUserRegistry()
    reg.register(su.ShelfUser("my_media", "My Media", lambda: counts))
    counts["s1"] = 5
    assert reg.rows()[0]["shelves"] == {"s1": 5}


def test_a_failed_count_is_marked_and_logged_once(caplog) -> None:
    fails = True

    def broken() -> dict[str, int]:
        if fails:
            raise RuntimeError("no")
        return {"s1": 4}

    reg = su.ShelfUserRegistry()
    reg.register(su.ShelfUser("bad", "Bad", broken))
    reg.register(_user(s1=1))
    with caplog.at_level(logging.ERROR):
        rows = reg.rows()
        reg.rows()
    assert rows[0] == {
        "domain": "bad",
        "name": "Bad",
        "shelf_path": None,
        "shelves": {},
        "failed": True,
    }
    assert rows[1]["shelves"] == {"s1": 1}
    assert caplog.messages == ["Cannot count the shelf items of bad"]
    fails = False
    assert reg.rows()[0]["shelves"] == {"s1": 4}
    assert reg.rows()[0]["failed"] is False
    fails = True
    with caplog.at_level(logging.ERROR):
        reg.rows()
    assert len(caplog.messages) == 2


def test_remove_takes_only_its_own_registration() -> None:
    reg = su.ShelfUserRegistry()
    calls: list[int] = []
    reg.on_change = lambda: calls.append(1)
    first = reg.register(_user(s1=1))
    second = reg.register(_user(s1=2))
    assert len(calls) == 2
    first()
    assert len(calls) == 2
    assert reg.rows()[0]["shelves"] == {"s1": 2}
    second()
    second()
    assert reg.rows() == [] and len(calls) == 3


@pytest.mark.parametrize(
    "domain", ["", "Media", "a-b", "x" * 65, "home_keeper_library"]
)
def test_a_bad_domain_is_refused(domain: str) -> None:
    reg = su.ShelfUserRegistry()
    with pytest.raises(ValueError) as info:
        reg.register(_user(domain))
    assert str(info.value) == f"Invalid shelf user domain: {domain!r}"
    assert reg.rows() == []


def test_a_bad_name_is_refused() -> None:
    reg = su.ShelfUserRegistry()
    for name in (" ", "x" * 101):
        with pytest.raises(ValueError) as info:
            reg.register(_user(name=name))
        assert str(info.value) == f"Invalid shelf user name: {name!r}"
    reg.register(_user(name="x" * 100))


def test_on_shelf_gives_the_count_of_1_shelf() -> None:
    rows = [
        {"domain": "a", "name": "A", "shelves": {"s1": 2, "s2": 9}},
        {"domain": "b", "name": "B", "shelves": {"s2": 1}},
    ]
    assert su.on_shelf(rows, "s1") == [{"domain": "a", "name": "A", "count": 2}]
    assert su.on_shelf(rows, "s3") == []


def test_the_registry_stays_on_hass_data() -> None:
    hass = SimpleNamespace(data={})
    remove = su.async_register_shelf_user(hass, _user(s1=1))
    reg = su.registry(hass)
    assert list(hass.data) == ["home_keeper_library_shelf_users"]
    assert su.registry(hass) is reg and len(reg.rows()) == 1
    calls: list[int] = []
    reg.on_change = lambda: calls.append(1)
    su.async_shelf_items_changed(hass)
    assert calls == [1]
    remove()
    assert reg.rows() == [] and calls == [1, 1]


def test_the_path_of_a_shelf_is_in_the_row() -> None:
    reg = su.ShelfUserRegistry()
    for path in ("/{shelf_id}", "/home-keeper/media/items;shelf={shelf_id};a=1"):
        reg.register(su.ShelfUser("my_media", "My Media", dict, path))
        assert reg.rows()[0]["shelf_path"] == path


@pytest.mark.parametrize(
    "path",
    [
        "",
        "/media",
        "media/{shelf_id}",
        "//host/{shelf_id}",
        "https://host/{shelf_id}",
        "javascript:alert({shelf_id})",
        "/\\host/{shelf_id}",
        "/a b/{shelf_id}",
        "/{other}/{shelf_id}",
        "/{shelf_id}/{shelf_id}",
        "/{shelf_id}\n",
        "/media?shelf={shelf_id}",
        "/media#{shelf_id}",
        "/media/{shelf_id}?a=1",
        "/../{shelf_id}",
    ],
)
def test_a_bad_path_is_refused(path: str) -> None:
    reg = su.ShelfUserRegistry()
    with pytest.raises(ValueError) as info:
        reg.register(su.ShelfUser("my_media", "My Media", dict, path))
    assert str(info.value) == f"Invalid shelf user path: {path!r}"
    assert reg.rows() == []
