---
title: Wishlist and to-do sync
summary: How a book goes on the wishlist of a person, and how the books to buy go to a to-do list of that person and come back as bought.
implements:
  - custom_components/home_keeper_library/wishlist.py
  - custom_components/home_keeper_library/wishlist_sync.py
  - custom_components/home_keeper_library/pass_runner.py
  - custom_components/home_keeper_library/passes.py
related: [store-models, entities, events-api]
source_hash: 5dbc487cfc6a
---

# Wishlist and to-do sync

Each book can be on the wishlist of 1 person. An admin can link a person to an existing
`todo` entity, such as a shopping list. A wishlist book with **Buy** set then shows on
that list as "Title by Author". When the person completes the item, the book is marked
bought. The sync follows the design of the shopping sync of Home Keeper.

## Goals

- **G1. The list holds what to buy now.** An item goes away when its book leaves the
  wishlist, when **Buy** turns off, or when the person gets another list.
- **G2. A completed item is never touched.** It marks the book bought, and then the sync
  leaves the item and the book alone.
- **G3. An unreadable list is not an empty list.** A list that the sync cannot read gets
  no step, so a list that is offline loses no item.
- **G4. Best effort.** A failed `todo` call never fails the change that started the pass.

## Non-goals

- The shopping list of Home Keeper. The library uses any `todo` entity that the admin
  picks for the person.
- Reading the items that a user adds to the list by hand. The sync reads only its own
  items.
- A wishlist shared by 2 people. A book is on 1 wishlist at a time.

## Design

### Records

A book on a wishlist has `wishlist: {person_id, buy, added_at, todo_uid, todo_entity, bought}`.
During a sync it can also have `todo_summary` and `todo_late`. `add_to_wishlist` takes a `book_id`,
an ISBN or a title, and adds the book when none matches. `update_wishlist` changes `buy` or the
person. `remove_from_wishlist` removes the entry. `got_wishlist_book` adds a copy and removes the
entry in 1 change. A person's list is `wishlist_todo` in the `people` section.

### Planner

`wishlist.lists_to_read` names the lists in use. `wishlist.plan_sync` takes the
document, the items of each list, the summary template and the time, and returns a
`SyncPlan`. A list that the sync could not read is None:

- an entry that wants an item and has none gets an add step, which sets `todo_entity`;
- the `add_item` service of the `todo` domain returns no uid, so a later pass binds the
  new item: an open item with the same summary that no other book holds. Until then,
  `todo_uid` is None, `todo_summary` has the text of the item, and the sync does not add the
  item a second time. An item that no read finds is gone, and `buy` turns off;
- a call that fails, needs too long or is cancelled can still add the item. So
  `wishlist.begin_add` writes the link with `todo_late` before the call. A call that works removes
  `todo_late`. A late item that is gone clears the link, `buy` stays on, and the sync adds the
  item again;
- an entry that has no item takes an open orphan with the same summary back;
- a bound item that is gone turns `buy` off, so the sync does not add it again against
  the choice of the user who deleted it;
- a bound item that is completed marks the book `bought` and fires `book_updated`;
- the item of an entry that does not want it becomes a row in `todo_orphans`. That is also
  so if the list does not answer and the person has another list now;
- an orphan gets a remove step while its item is open. The row stays until the removal
  works, or the item is completed or gone. If no read found the item yet, the row has its
  `summary` and no uid, and the first read that finds the item gives the uid.

An item is gone when no read finds it for `wishlist.ABSENT_SECONDS` (10 minutes), because a
list can load its items late or lose them for a moment. `SyncPlan.absent` has the time of the
first such read, in memory only. `wishlist.apply_plan` writes a plan into the document, and
`wishlist.rename_list` follows a list that gets another entity id.

`tests/unit/test_wishlist_model.py` runs these functions with lists that load late, lose items,
refuse calls, give no answer, get a new entity id or go away. The library also stops during a call.

### Sync

`WishlistSync` runs a pass after each store change, when a list in use changes state, and every 10
minutes. A pass reads each list with the `todo` service `get_items`, and applies the steps of
`SyncPlan.calls` with `remove_item` and `add_item`. It then writes the plan, with only the calls
that worked (`SyncPlan.keep`), with `LibraryStore.apply_wishlist_plan`. A step for a book whose
wishlist entry changed after the plan has no effect (`SyncPlan.entries`). A pass that changed the
store runs again, so a new item is bound in the same run. A change during a pass also starts one
more pass. After the config entry unloads, a pass makes no new call and writes no plan. 1 run has
at most 10 passes (`passes.Passes`, see [loans](loans-home-keeper.md#sync)). A lock runs 1 run at a
time. A list with the state `unknown` or `unavailable` is a list that does not answer.

The summary comes from `backend_strings` `item.summary` in the Home Assistant language.
`wishlist_sync.todo_lists` has the lists that a person can use. `list_todo_entities`,
`set_person_settings` and the import use it. A list of `wishlist.EXCLUDED_PLATFORMS` is not in
it: a new item on a To read list adds a book, and one on a list of Home Keeper Media adds a
movie or a game. A person can have such a list from an older version. The sync adds no item
to it.

## Trade-offs

- **Bind by summary** over **store the uid at once**: `add_item` gives no uid back.
  2 books with the same summary on 1 list bind in order.
- **Save before each add call** over **save only the result**: each new item costs 1 more save,
  but a time-out or a reload does not give a book a 2nd item. The cost: after a refused call, the
  sync tries again only after 10 minutes.
- **Buy turns off on a deleted item** over **add it again**: the user who deleted the item
  decided. An admin turns **Buy** on again to put it back.
- **A sweep every 10 minutes** over **only state changes**: a missed state change delays
  the list by 10 minutes at most.

## One-way doors

- The `wishlist` block of a book, with `todo_late`, and the `wishlist_todo` setting of a person.
- The item summary format, because the bind step matches it.
- `bought` as the end state of an entry.
