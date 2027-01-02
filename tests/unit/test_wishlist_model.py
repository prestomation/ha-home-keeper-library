"""A model test of the wishlist sync: the real planner against simple to-do lists.

The lists load late, lose their items for minutes or days, give an old answer, refuse
calls, do not answer, change the text, get another entity id and go away. Hypothesis
mixes these with the steps of a user, also during a pass.

Known limit: the sync forgets an item that no book wants and that is gone. If a list
shows it again after that, it stays on the list.
``_sync`` does the work of ``wishlist_sync.py``.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from typing import Any

import ex.models as m
import ex.passes as p
import ex.wishlist as w
from hypothesis import settings
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, initialize, precondition, rule

NOW = "2026-10-05T12:00:00+00:00"
# 2 books with the same text on a list.
TITLES = {"b1": "Dune", "b2": "Dune", "b3": "Emma"}
MILK = {"uid": "milk", "summary": "Milk", "status": "needs_action"}
BOOKS = st.sampled_from(sorted(TITLES))
PEOPLE = st.sampled_from(["ann", "ben"])
PICK = st.integers(0, 20)


class TodoList:
    """A to-do list of another integration."""

    def __init__(self) -> None:
        self.items: list[dict[str, Any]] = [dict(MILK)]
        # The list shows no items, such as when it loads late.
        self.empty = False
        self.empty_for = 0
        self.silent = False
        self.refuses = False
        # A call gets no answer. The item comes later, or it is lost.
        self.times_out = False
        # The same for the next call only, and its item is lost.
        self.loses_one = False
        # A person deletes the next new item at once. The call worked.
        self.deletes_one = False
        # It stores each text in capitals, with other white space.
        self.changes_text = False
        self.arriving: list[dict[str, Any]] = []
        # The uids of items that the list does not show, and an old answer that it
        # gives until someone asks it to read its server again.
        self.hidden: set[str] = set()
        self.memory: list[dict[str, Any]] | None = None

    def arrive(self) -> None:
        self.items += self.arriving
        self.arriving = []

    def read(self) -> list[dict[str, Any]] | None:
        if self.silent:
            return None
        if self.memory is not None:
            return m.clone(self.memory)
        return [] if self.empty else self.visible()

    def visible(self) -> list[dict[str, Any]]:
        return m.clone([item for item in self.items if item["uid"] not in self.hidden])

    def is_healthy(self) -> bool:
        return not (self.empty or self.silent or self.refuses)

    def heal(self) -> None:
        self.empty = self.silent = self.refuses = self.times_out = self.loses_one = (
            False
        )
        self.hidden, self.memory = set(), None
        self.arrive()


class Stopped(Exception):
    """Home Assistant stops or reloads the library during a call."""


class Wishlist(RuleBasedStateMachine):
    """The document, the lists, and what a user expects."""

    def __init__(self) -> None:
        super().__init__()
        self.now = 0.0
        self.ids = 0
        self._forget()
        self.lists = {"todo.l0": TodoList(), "todo.l1": TodoList()}
        self.state = m.empty_state()
        for book_id, title in TITLES.items():
            book = m.build_book({"title": title}, now=NOW)
            self.state["books"][book_id] = {**book, "id": book_id}
        self.state["people"] = {
            "ann": {"wishlist_todo": "todo.l0"},
            "ben": {"wishlist_todo": "todo.l1"},
        }
        # The list that each person selected.
        self.selected: dict[str, str | None] = {"ann": "todo.l0", "ben": "todo.l1"}
        # ``buy`` and ``bought`` of each book on a wishlist, as a user set them.
        self.expected: dict[str, tuple[bool, bool]] = {}
        self.passes = p.Passes()
        # A user makes this change after so many calls of the sync.
        self.during: Callable[[], None] | None = None
        self.during_in = 0
        # The library stops in the next call that adds an item. The item comes or not.
        self.stop: bool | None = None

    # ── The sync of ``wishlist_sync.py`` ─────────────────────────────────────

    def _forget(self) -> None:
        """A start of the library. None of this is in the document."""
        self.absent: dict[tuple[str, str], float] = {}
        self.shown: dict[tuple[str, str], set[str]] = {}
        self.seen: dict[str, set[str]] = {}
        self.ask: set[tuple[str, str]] = set()
        self.answers: dict[tuple[str, str], bool] = {}

    def _wait_for_an_answer(self) -> None:
        """A user can change something while a call runs."""
        if self.during is not None and self.during_in == 0:
            change, self.during = self.during, None
            change()
            self.passes.request()
        self.during_in -= 1

    def _sync(self) -> None:
        try:
            self._run()
        except Stopped:
            self._forget()
            self._run()
        self._check()

    def _run(self) -> None:
        self.passes.start_run()
        step = p.Next.PASS
        while step is p.Next.PASS:
            self.passes.begin()
            refresh = w.lists_to_refresh(self.absent, now=self.now, asked=self.ask)
            for name in refresh | {name for name, _ in self.answers}:
                if name in self.lists:
                    self.lists[name].memory = None
            lists = {
                name: self.lists[name].read() if name in self.lists else None
                for name in w.lists_to_read(self.state)
            }
            self._wait_for_an_answer()
            answers, self.answers = self.answers, {}
            plan = w.plan_sync(
                self.state,
                lists,
                now=self.now,
                absent=self.absent,
                shown=self.shown,
                read=self.seen,
                answers=answers,
            )
            self.absent, self.shown, self.seen = plan.absent, plan.shown, plan.read
            plan.keep([op for op in plan.calls(self.lists) if self._call(plan, op)])
            w.apply_plan(self.state, plan)
            self.ask = (self.ask | plan.ask) & w.marked_items(self.state).keys()
            step = self.passes.end(p.PassResult(changed=not plan.empty))
        assert step is p.Next.NOTHING

    def _call(self, plan: w.SyncPlan, op: w.RemoveOp | w.AddOp) -> bool:
        if isinstance(op, w.AddOp) and not w.begin_add(self.state, plan, op):
            return False
        self._wait_for_an_answer()
        todo = self.lists.get(op.entity_id)
        if todo is None or todo.silent or todo.refuses:
            return False
        todo.memory = None
        if isinstance(op, w.RemoveOp):
            todo.items = [item for item in todo.items if item["uid"] != op.uid]
            return True
        text = f" {op.summary.upper()} " if todo.changes_text else op.summary
        item = {"uid": self._new_id("u"), "summary": text}
        todo.arriving.append({**item, "status": "needs_action"})
        if self.stop is not None:
            comes, self.stop = self.stop, None
            if not comes:
                todo.arriving.pop()
            raise Stopped
        if todo.loses_one:
            todo.loses_one = False
            todo.arriving.pop()
            return False
        if todo.deletes_one:
            todo.deletes_one = False
            todo.arriving.pop()
            return True
        if todo.times_out:
            return False
        todo.arrive()
        return True

    def _new_id(self, kind: str) -> str:
        self.ids += 1
        return f"{kind}{self.ids}"

    # ── What must be true ────────────────────────────────────────────────────

    def _check(self) -> None:
        """This is true after each sync, also with a list that gives problems."""
        entries = {
            book_id: (book["wishlist"]["buy"], book["wishlist"]["bought"])
            for book_id, book in self.state["books"].items()
            if book["wishlist"]
        }
        assert entries == self.expected
        for person_id, name in self.selected.items():
            assert self.state["people"][person_id]["wishlist_todo"] == name
        for todo in self.lists.values():
            assert MILK in todo.items

    def _wait(self) -> None:
        """Each list works again, and the sync runs for some time."""
        for todo in self.lists.values():
            todo.heal()
        self._sync()
        # An item that no read found can come again after a day. The sync then looks for
        # the earlier one for some time.
        short = [w.ABSENT_SECONDS] * 2
        for seconds in (*short, w.UNSEEN_SECONDS, *short):
            self.now += seconds
            self._sync()
        assert not self.ask, "a list that works needs no question"

    # ── The steps of a user ──────────────────────────────────────────────────

    @initialize(
        people=st.lists(st.none() | PEOPLE, min_size=3, max_size=3),
        late=st.booleans(),
        changes_text=st.booleans(),
    )
    def start_with_books_to_buy(
        self, people: list[str | None], late: bool, changes_text: bool
    ) -> None:
        for todo in self.lists.values():
            todo.empty, todo.changes_text = late, changes_text
        for book_id, person_id in zip(TITLES, people, strict=True):
            if person_id:
                self.wish(book_id, person_id, True, False)

    @rule(book_id=BOOKS, person_id=PEOPLE, buy=st.booleans(), lists_work=st.booleans())
    def wish(self, book_id: str, person_id: str, buy: bool, lists_work: bool) -> None:
        """With *lists_work*, the next read is the first one after a problem."""
        if lists_work:
            for todo in self.lists.values():
                todo.heal()
        book = self.state["books"][book_id]
        if book["wishlist"] is None:
            book["wishlist"] = m.build_wishlist(person_id, buy=buy, now=NOW)
            self.expected[book_id] = (buy, False)
        else:
            book["wishlist"].update(buy=buy, person_id=person_id)
            self.expected[book_id] = (buy, self.expected[book_id][1])
        self._sync()

    @rule(book_id=BOOKS, refused=st.booleans())
    def leave_the_wishlist(self, book_id: str, refused: bool) -> None:
        book = self.state["books"][book_id]
        name = (book["wishlist"] or {}).get("todo_entity")
        if refused and name in self.lists:
            self.lists[name].refuses = True
        self._leave(book_id)
        self._sync()

    def _wish_again(self, book_id: str) -> None:
        """The book leaves the wishlist and comes back to it."""
        person_id = self.state["books"][book_id]["wishlist"]["person_id"]
        self._leave(book_id)
        entry = m.build_wishlist(person_id, buy=True, now=NOW)
        self.state["books"][book_id]["wishlist"] = entry
        self.expected[book_id] = (True, False)

    def _leave(self, book_id: str) -> None:
        book = self.state["books"][book_id]
        w.orphan_item(self.state, book["wishlist"])
        book["wishlist"] = None
        self.expected.pop(book_id, None)

    @rule(
        book_id=BOOKS,
        person_id=PEOPLE,
        calls=st.integers(0, 3),
        change=st.sampled_from(["buy", "leave", "again"]),
    )
    def wish_and_change_it_during_the_sync(
        self, book_id: str, person_id: str, calls: int, change: str
    ) -> None:
        def during() -> None:
            if change == "again":
                self._wish_again(book_id)
            elif change == "leave":
                self._leave(book_id)
            else:
                self.state["books"][book_id]["wishlist"]["buy"] = False
                self.expected[book_id] = (False, self.expected[book_id][1])

        self.during, self.during_in = during, calls
        self.wish(book_id, person_id, True, False)
        self.during = None

    @rule(
        person_id=PEOPLE,
        books=st.permutations(["b1", "b2"]),
        seen=st.booleans(),
        leaves=st.booleans(),
        works=st.booleans(),
    )
    def wish_2_books_with_the_same_text(
        self, person_id: str, books: list[str], seen: bool, leaves: bool, works: bool
    ) -> None:
        """The list hides its items at the time of the second wish, or before it."""
        first, second = books
        self.leave_the_wishlist(first, False)
        self.leave_the_wishlist(second, False)
        self._wait()
        todo = self.lists.get(self.selected[person_id] or "") or TodoList()
        todo.empty = not seen
        self.wish(first, person_id, True, False)
        todo.empty = True
        if leaves:
            self.leave_the_wishlist(first, False)
        self.wish(second, person_id, True, works)

    @rule(person_id=PEOPLE, index=PICK, none=st.booleans())
    def select_a_list(self, person_id: str, index: int, none: bool) -> None:
        names = sorted(self.lists)
        name = None if none or not names else names[index % len(names)]
        self.state["people"][person_id]["wishlist_todo"] = name
        self.selected[person_id] = name
        self._sync()

    def _pick_item(
        self, index: int
    ) -> tuple[TodoList, dict[str, Any], str | None] | None:
        """An item that the library added, and the book that it holds now."""
        self._wait()
        rows = [
            (name, todo, item)
            for name, todo in sorted(self.lists.items())
            for item in todo.items
            if item["summary"] != "Milk"
        ]
        if not rows:
            return None
        name, todo, item = rows[index % len(rows)]
        for book_id, book in self.state["books"].items():
            entry = book["wishlist"] or {}
            if (entry.get("todo_entity"), entry.get("todo_uid")) == (name, item["uid"]):
                return todo, item, book_id
        return todo, item, None

    @rule(index=PICK)
    def complete_an_item(self, index: int) -> None:
        if (picked := self._pick_item(index)) is None:
            return
        _, item, book_id = picked
        item["status"] = "completed"
        if book_id:
            self.expected[book_id] = (False, True)
        self._sync()

    @rule(index=PICK)
    def delete_an_item(self, index: int) -> None:
        """``buy`` turns off, but not at once."""
        if (picked := self._pick_item(index)) is None:
            return
        todo, item, book_id = picked
        todo.items.remove(item)
        self._sync()
        if book_id:
            self.expected[book_id] = (False, self.expected[book_id][1])
        self.now += w.ABSENT_SECONDS
        self._sync()

    @rule(
        index=PICK,
        other=BOOKS,
        completed=st.booleans(),
        moves=st.booleans(),
        calls=st.integers(0, 2),
    )
    def change_a_book_when_its_item_goes_away(
        self, index: int, other: str, completed: bool, moves: bool, calls: int
    ) -> None:
        """The sync adds another book at that time. The change of the user wins."""
        self.leave_the_wishlist(other, False)
        if (picked := self._pick_item(index)) is None or picked[2] is None:
            return
        todo, item, book_id = picked
        before = self.expected[book_id]
        if completed:
            item["status"] = "completed"
            self.expected[book_id] = (False, True)
        else:
            todo.items.remove(item)
            self._sync()
            self.now += w.ABSENT_SECONDS
            self.expected[book_id] = (False, before[1])

        def during() -> None:
            entry = self.state["books"][book_id]["wishlist"]
            person_id = "ben" if entry["person_id"] == "ann" else "ann"
            if moves and self.selected[person_id] != self._list_of(book_id):
                entry["person_id"] = person_id
                # The plan is written before the move, or it has no effect.
                self.expected[book_id] = (entry["buy"], entry["bought"])
            else:
                self._wish_again(book_id)

        self.during, self.during_in = during, calls
        self.wish(other, "ann", True, False)
        self.during = None

    @precondition(lambda self: self.lists)
    @rule(book_id=BOOKS, index=PICK)
    def an_item_goes_away_before_a_read_finds_it(
        self, book_id: str, index: int
    ) -> None:
        """Another user deletes the new item at once. The list shows its other items."""
        self._wait()
        if self.state["books"][book_id]["wishlist"] is not None:
            return
        name = sorted(self.lists)[index % len(self.lists)]
        person_id = next((p for p, n in self.selected.items() if n == name), None)
        if person_id is None:
            return
        self.lists[name].deletes_one = True
        self.wish(book_id, person_id, True, False)
        self.lists[name].deletes_one = False
        self.expected[book_id] = (False, self.expected[book_id][1])
        self.now += w.ABSENT_SECONDS
        self._sync()

    @precondition(lambda self: self.lists)
    @rule(book_id=BOOKS, index=PICK, times=st.integers(1, 100))
    def a_list_hides_a_new_item_for_hours(
        self, book_id: str, index: int, times: int
    ) -> None:
        """It is empty by mistake, but it takes the item. Nobody removed the item."""
        self._wait()
        name = sorted(self.lists)[index % len(self.lists)]
        person_id = next((p for p, n in self.selected.items() if n == name), None)
        if self.state["books"][book_id]["wishlist"] is not None or person_id is None:
            return
        self.lists[name].empty = True
        self.wish(book_id, person_id, True, False)
        for _ in range(3):
            self.now += w.ABSENT_SECONDS * times / 3
            self._sync()
        self.each_list_has_what_to_buy()

    @rule(book_id=BOOKS, person_id=PEOPLE, times_out=st.booleans())
    def a_title_changes_before_a_read_finds_the_item(
        self, book_id: str, person_id: str, times_out: bool
    ) -> None:
        """The late item has the old title. The list does not get a second one."""
        self._wait()
        name = self.selected[person_id]
        if self.state["books"][book_id]["wishlist"] is not None or name is None:
            return
        todo = self.lists.get(name, TodoList())
        before = len(todo.items)
        todo.times_out, todo.empty = times_out, not times_out
        self.wish(book_id, person_id, True, False)
        self.state["books"][book_id]["title"] = "New title"
        self._wait()
        if name in self.lists:
            assert len(todo.items) == before + 1
        self.state["books"][book_id]["title"] = TITLES[book_id]
        self._sync()

    # ── The problems of a list ───────────────────────────────────────────────

    @precondition(lambda self: self.lists)
    @rule(
        index=PICK,
        problem=st.sampled_from(
            ["empty", "silent", "refuses", "times_out", "loses_one"]
        ),
    )
    def a_list_gets_a_problem(self, index: int, problem: str) -> None:
        name = sorted(self.lists)[index % len(self.lists)]
        setattr(self.lists[name], problem, True)
        self._sync()

    @rule(seconds=st.integers(1, 250))
    def time_passes(self, seconds: int) -> None:
        """A list shows no items for less than 10 minutes."""
        for todo in self.lists.values():
            todo.arrive()
            todo.empty_for += seconds
            if not todo.empty or todo.empty_for >= w.ABSENT_SECONDS:
                todo.empty, todo.empty_for = False, 0
        self._sync()
        self.now += seconds
        self._sync()

    @rule(book_id=BOOKS, person_id=PEOPLE, comes=st.booleans(), late=st.booleans())
    def the_library_stops_while_it_adds_an_item(
        self, book_id: str, person_id: str, comes: bool, late: bool
    ) -> None:
        """With *late*, the first read after the stop does not have the item."""
        self._wait()
        name = self.selected[person_id]
        if name in self.lists and not late:
            self.lists[name].empty = False
        self.stop = comes
        self.wish(book_id, person_id, True, False)
        self.stop = None
        if name in self.lists and not late:
            self.lists[name].arrive()
            self._sync()

    @precondition(lambda self: self.lists)
    @rule(index=PICK)
    def a_list_loses_its_items_2_times(self, index: int) -> None:
        """Each time is short, but the 2 together are not."""
        for other in self.lists.values():
            other.empty = False
            other.arrive()
        self._sync()
        todo = self.lists[sorted(self.lists)[index % len(self.lists)]]
        for _ in range(2):
            for empty in (True, False):
                todo.empty = empty
                self._sync()
                self.now += w.ABSENT_SECONDS * 0.6
                self._sync()

    @precondition(lambda self: self.lists)
    @rule(
        index=PICK,
        times=st.sampled_from([3, 300]),
        milk=st.booleans(),
        restarts=st.booleans(),
        some=st.booleans(),
        then=st.sampled_from(
            [
                "nothing",
                "buy_off",
                "put_back",
                "put_back_removed",
                "put_back_completed",
                "put_back_restored",
                "put_back_leave",
                "leave",
                "by_hand",
            ]
        ),
        hides_new=st.booleans(),
    )
    def a_list_loses_2_items_for_a_long_time(
        self,
        index: int,
        times: int,
        milk: bool,
        restarts: bool,
        some: bool,
        then: str,
        hides_new: bool,
    ) -> None:
        """Nothing says that the answer is wrong. Only an answer turns Buy off."""
        self._wait()
        name = sorted(self.lists)[index % len(self.lists)]
        todo = self.lists[name]
        ours = {
            book["wishlist"]["todo_uid"]: book_id
            for book_id, book in sorted(self.state["books"].items())
            if book["wishlist"] and book["wishlist"]["todo_entity"] == name
        }
        if len(ours) < 2:
            return
        known = {item["uid"] for item in todo.items}
        todo.hidden = set(known)
        self._sync()
        if milk:
            # A list that lost its items can still take new ones.
            todo.items.append({**MILK, "uid": self._new_id("milk")})
        if restarts:
            self._forget()
        if some:
            # 1 item comes back. That does not say what happened to the other ones.
            todo.hidden.discard(min(ours))
        for _ in range(3):
            self._sync()
            self.now += w.ABSENT_SECONDS * times / 3
        self._sync()
        gone = {uid: book_id for uid, book_id in ours.items() if uid in todo.hidden}
        assert self.ask == {(name, uid) for uid in gone}
        removed = then in ("buy_off", "put_back_removed")
        if removed:
            todo.items = [item for item in todo.items if item["uid"] not in gone]
        if then == "leave":
            uid = min(gone)
            todo.items = [item for item in todo.items if item["uid"] != uid]
            self._leave(gone[uid])
        elif then == "by_hand":
            for uid, book_id in gone.items():
                text = {"uid": f"new {uid}", "summary": TITLES[book_id]}
                todo.items.append({**MILK, **text})
            self._sync()
            assert not self.ask
        elif then != "nothing":
            self.answers = dict.fromkeys(self.ask, then == "buy_off")
            if then == "buy_off":
                for book_id in gone.values():
                    self.expected[book_id] = (False, False)
            todo.empty = hides_new
            self._sync()
            assert not self.ask
            if then == "put_back_completed":
                # A person ticks the items on a phone, and then the list works again.
                for item in todo.items:
                    if item["uid"] in gone:
                        item["status"] = "completed"
                for book_id in gone.values():
                    self.expected[book_id] = (False, True)
                todo.hidden, todo.empty = set(), False
            elif then == "put_back_restored":
                # The list goes back to its old items, and loses the new ones.
                todo.items = [i for i in todo.items if i["uid"] in known]
                todo.hidden, todo.empty = set(), False
            elif then == "put_back_leave":
                self._leave(min(gone.values()))
                todo.hidden, todo.empty = set(), False
        for _ in range(4):
            self._sync()
            self.now += w.ABSENT_SECONDS
        self.each_list_has_what_to_buy()

    @precondition(lambda self: self.lists)
    @rule(index=PICK, answer=st.booleans())
    def an_answer_comes_when_the_list_works_again(
        self, index: int, answer: bool
    ) -> None:
        """An answer is only for an item that is still gone."""
        self._wait()
        name = sorted(self.lists)[index % len(self.lists)]
        todo = self.lists[name]
        todo.hidden = {item["uid"] for item in todo.items}
        bought = [b for b in self.state["books"].values() if b["wishlist"]]
        if [b["wishlist"]["todo_entity"] for b in bought].count(name) < 2:
            todo.hidden = set()
            return
        for _ in range(2):
            self._sync()
            self.now += w.ABSENT_SECONDS
        # The entity still has the old answer in its memory.
        todo.memory, todo.hidden = todo.visible(), set()
        self.answers = dict.fromkeys(self.ask, answer)
        assert self.answers
        self._sync()
        assert not self.ask

    @rule(index=PICK)
    def a_list_gives_an_old_answer(self, index: int) -> None:
        """2 reads of 1 old answer do not say that an item is gone."""
        if (picked := self._pick_item(index)) is None:
            return
        todo, item, _ = picked
        todo.memory = [other for other in todo.items if other != item]
        for _ in range(3):
            self._sync()
            self.now += w.ABSENT_SECONDS / 2
        self._sync()

    @rule()
    def the_library_starts_again(self) -> None:
        self._forget()
        self._sync()

    @precondition(lambda self: self.lists)
    @rule(index=PICK)
    def a_list_gets_another_entity_id(self, index: int) -> None:
        old = sorted(self.lists)[index % len(self.lists)]
        new = self._new_id("todo.l")
        self.lists[new] = self.lists.pop(old)
        w.rename_list(self.state, old, new)
        for person_id, name in self.selected.items():
            if name == old:
                self.selected[person_id] = new
        self._sync()

    @precondition(lambda self: self.lists)
    @rule(index=PICK)
    def a_new_list_replaces_a_list(self, index: int) -> None:
        """The old list is gone for good. Its persons select the new one."""
        old = sorted(self.lists)[index % len(self.lists)]
        del self.lists[old]
        self._sync()
        new = self._new_id("todo.l")
        self.lists[new] = TodoList()
        for person_id, name in self.selected.items():
            if name == old:
                self.state["people"][person_id]["wishlist_todo"] = new
                self.selected[person_id] = new
        self._sync()

    @rule()
    def each_list_has_what_to_buy(self) -> None:
        """When each list works, it has 1 open item for each book to buy."""
        self._wait()
        for name, todo in self.lists.items():
            wanted = Counter(
                TITLES[book_id]
                for book_id, (buy, bought) in self.expected.items()
                if buy and not bought and self._list_of(book_id) == name
            )
            shown = Counter(
                item["summary"].strip().title()
                for item in todo.items
                if item["status"] != "completed" and item["summary"] != "Milk"
            )
            assert shown == wanted
        for row in self.state["todo_orphans"]:
            assert row["entity_id"] not in self.lists

    def _list_of(self, book_id: str) -> str | None:
        person_id = self.state["books"][book_id]["wishlist"]["person_id"]
        return self.selected[person_id]

    def teardown(self) -> None:
        self.each_list_has_what_to_buy()


TestWishlist = Wishlist.TestCase
TestWishlist.settings = settings(
    max_examples=600, stateful_step_count=25, deadline=None
)
