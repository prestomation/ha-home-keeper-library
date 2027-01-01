---
title: Shared shelves
summary: How another integration keeps its items on the rooms, bookcases and shelves of the library, and how a delete counts them.
implements:
  - custom_components/home_keeper_library/shelf_users.py
related: [store-models, confirm-dialog, events-api, people-privilege]
source_hash: ba4f11bcd08d
---

# Shared shelves

A household with books and other media has 1 set of rooms and shelves. The library owns the
locations. Another integration reads and changes them through the services of the library,
stores the shelf id with its own items, and registers the number of its items here.

## Goals

- **G1. 1 owner.** The locations are in the document of the library only. Another
  integration changes them through the services, so each rule and each event applies.
- **G2. A delete counts each item.** `delete_shelf` and the 3 delete dialogs of the tab name
  each integration with items on the shelves.
- **G3. No change for a home with only books.** With no registration, each service, dialog
  and page works and looks as it does for books alone.

## Non-goals

- The items of another integration in the library document, in its lists or in its sensors.
- A location that another integration owns.

## Design

`shelf_users.ShelfUser` is a frozen dataclass: `domain`, `name`, `shelf_counts` and `shelf_path`.
`shelf_counts` is a callable that returns the number of items by shelf id. `shelf_path` is an
optional path in Home Assistant with the place `{shelf_id}`.

`shelf_users.async_register_shelf_user` adds the user to the `ShelfUserRegistry` on `hass.data`
and returns a callable that removes it. The registry stays for the Home Assistant run, so the
order of the setups does not matter and a reload of the library keeps it. A second registration of
a domain replaces the first.

`ShelfUserRegistry.rows` calls each `shelf_counts` and gives
`{domain, name, shelf_path, shelves, failed}`.
These surfaces read it:

- `LibraryStore.delete_shelf` raises `shelf_has_other_items` with no `force`, or
  `shelf_has_copies_and_items` if the shelf also has copies. A room or a bookcase with shelves
  needs `force` in any case.
- `list_locations` has `other_items` for each shelf, a list of `{domain, name, count}`. It also
  has `books`, the number that the tab shows, so another integration can show the same one.
- `get_state` has `shelf_users`, the rows as they are. The tab shows the counts on each shelf,
  above the book list of 1 shelf and in the 3 delete dialogs.

A count with a `shelf_path` is a normal link. `host.navigate` opens only pages of its own tab, and
the Home Keeper panel opens a link to another tab with no page load. `register` refuses a path that
could leave this Home Assistant.

After a forced delete, the other integration hears `shelf_removed` and moves its items to no
shelf.

`async_shelf_items_changed` calls `on_change`, which `async_setup_entry` sets to the sender of
`const.SIGNAL_STORE_CHANGED`. An open tab then reads the state again. The setup sends the signal
at its end if an integration is registered, because a count can change during a reload.

A `shelf_counts` that fails gives a row with `failed: true` and no shelves, so a fault in
another integration cannot break the library. `delete_shelf` then needs `force` and raises
`shelf_items_unknown`, and the delete dialogs of the tab say that the number is unknown. The
log has the first failure of each integration.

## Trade-offs

- **The library as the owner** over **Home Keeper as the owner**: bookcases and shelves are
  for collections, and most homes have none. The locations of the library also stay in place
  with no migration.
- **Locations of the library** over **only areas of Home Assistant**: an area has no
  bookcase and no shelf. A room can link to an area.
- **A callable** over **a stored count**: a count that is read cannot go stale.
- **A Python API** over **a service**: a callable cannot go through a service call. The tab
  API of Home Keeper has the same form.

## One-way doors

- The import path `custom_components.home_keeper_library.shelf_users`, the fields of
  `ShelfUser`, `async_register_shelf_user`, `async_shelf_items_changed` and `API_VERSION`.
- `books` and `other_items` in the reply of `list_locations`.
- The error keys `shelf_has_other_items`, `shelf_has_copies_and_items` and `shelf_items_unknown`.
