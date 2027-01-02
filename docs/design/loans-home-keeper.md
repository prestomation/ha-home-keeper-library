---
title: Loans and Home Keeper tasks
summary: How the library records lent and borrowed books, and keeps 1 one-off Home Keeper task for each loan with a due date.
implements:
  - custom_components/home_keeper_library/loan_tasks.py
  - custom_components/home_keeper_library/loan_sync.py
related: [store-models, home-keeper-dependency, events-api]
source_hash: 07d64c97fca8
---

# Loans and Home Keeper tasks

A loan is a copy that the household lent out (`direction: out`), or a book that a person
borrowed (`direction: in`). A loan with a due date can have a one-off task in Home
Keeper, so the return shows in the to-do list, the calendar and the notifications of Home
Keeper. The contract is sections 1 to 6 of the Home Keeper `docs/INTEGRATING.md`.

## Goals

- **G1. 1 task for each loan.** A loan with `add_task: true` and a due date has at most 1
  Home Keeper task, bound by the loan id in the task source.
- **G2. Both ways.** A return in the library completes the task. A completed task in Home
  Keeper returns the loan.
- **G3. No loops.** Each call to Home Keeper sends the library origin, and the listeners
  ignore an event with that origin.
- **G4. The user decides.** A task that a user deletes in Home Keeper is not added again.

## Non-goals

- Reminders of the library's own. Home Keeper owns the notifications of a task.
- Tasks for a loan with no due date.
- Loans of a book that the library does not hold. A borrowed book is a book with no copy.

## Design

### Loan records

- `lend_book` takes a `copy_id` and a `party`. The copy keeps its shelf and can have only 1
  open loan.
- `borrow_book` takes a `book_id`, an ISBN or a title, a `party` and a `person_id`. It
  adds the book when none matches, and adds no copy. The status of the person becomes
  `reading` if it is `want` or absent.
- `return_loan` sets `returned`. Without a date, a loan ends today, or at its start if that is
  later (`models.return_loan`). A date before `started` gives the error `returned_before_start`.
  The import uses `started` in its place. A returned loan stays in the history.
- `update_loan` changes the party, the dates, the format or the note. `delete_loan`
  removes the loan from the history.
- `LibraryStore.fire_overdue` runs at setup and each hour, and fires `loan_overdue` once
  for each due date.

### Planner

`loan_tasks.plan_reconcile` takes the loans, the task list of the Home Keeper service
`list_tasks`, the config entry id of the library and the links of the loans that the sync saw,
and returns a `LoanTaskPlan`.

Each user and each tool can add a task with the source of a loan. So 2 facts say which task
counts:

- **The linked task** is the one with the id in `hk_task_id`. Only this task returns a loan.
- **A task of this library** has the config entry id in `managed_by.config_entry_id`. Without
  a link, the planner binds or deletes only such a task.

The steps:

- an open loan that wants a task and has none gets an `adds` step, unless an open task of this
  library has its loan id: then a `binds` step records that task;
- a returned loan with an open task gets a `completes` step;
- a task of this library whose loan is deleted gets a `deletes` step, and so does the linked
  task of a deleted loan (`loan_tasks.task_links`) and of a loan that wants none;
- a task with an old due date gets a `due_updates` step;
- a linked task that is gone gets an `adds` step if the loan wants a task, else a `forgets`
  step;
- a completed linked task of an open loan gets a `returns` step.

The planner ignores a task with no id, because it cannot bind, change or delete it.

`loan_tasks.add_task_payload` builds the fields of the Home Keeper service `add_task`:
the name, the type `one-off`, the due date, `source: {"home_keeper_library": {"loan_id": id}}`, and
`managed_by` with the library name, the icon, the config entry id, the locked fields
`name` and `recurrence_type`, and the completion prompt. The name comes from
`backend_strings` in the Home Assistant language: "Get {title} back from {party}" for a
lent copy, "Return {title} to {party}" for a borrowed book.

### Sync

`LoanSync` runs a pass at start, when Home Keeper becomes available, and after each store
change that changes a loan. A lock runs 1 pass at a time. `LoanTaskPlan.steps` gives the steps
in their order, and looks at each loan again before its `adds` step. Each call is guarded with
`has_service` and is best effort. The sync runs only while `HomeKeeperLink` says that Home
Keeper takes loan tasks.

`passes.Passes` decides what comes after a pass, for this sync and for the wishlist sync:

- a pass that changed something starts the next one, at most 3 times for the loans
  (`loan_tasks.MAX_CHANGED`);
- a change during a pass starts one more pass, up to 10 passes in 1 run;
- after an error of Home Keeper, or after 10 passes with a change that still waits,
  `pass_runner.PassRunner` starts a new run after 60 seconds.

- `home_keeper_task_completed` of the linked task of an open loan returns the loan with the
  library origin (`loan_tasks.loan_to_return`).
- `home_keeper_task_deleted` is the choice of a user if the loan wants a task, and the library did
  not delete the task itself (`loan_tasks.Deletions.note`). The library then clears the task id and
  turns `add_task` off. The task can be:
  - the linked task of the loan;
  - a new open task of this config entry that the loan has no link to yet;
  - a linked task that the library replaced. Home Keeper saves its file before it fires the event,
    so a pass can add another task first. `LoanTaskPlan.replaced` has the loan of each linked task
    that was not in the list. The next pass deletes the new task.
- The listener of this event and `loan_tasks.Deletions` stay until Home Assistant stops, so a reload
  of the library loses no event. The next loan sync saves the choice when it starts. It also waits
  for the call that the old loan sync made, because both use 1 lock. A removal of the config entry
  clears this memory (`loan_sync.async_forget`), so a new installation starts with no old choice.

`tests/unit/test_loan_tasks_model.py` mixes the steps of a user, of another tool and of a
restore, and checks the goals after each step.

## Trade-offs

- **A reconcile pass** over **1 call for each change**: a pass also repairs a task that
  was lost while Home Keeper was not loaded. The cost is a `list_tasks` call for each loan
  change.
- **Delete the task of a deleted loan with `force`** over **leave it**: a task with no
  loan has no meaning in Home Keeper. A task of another config entry that no loan links
  stays, because its loan can come back with a backup. The links are in memory only. The cost:
  if the user deletes a loan while Home Keeper is off, and then restarts Home Assistant, the
  task that an old config entry made stays.
- **Lock the task name** over **let the user rename it**: the library writes the name from
  the title and the party.

## One-way doors

- The task source key `home_keeper_library` and its field `loan_id`. Home Keeper stores it
  in each task.
- The loan fields `direction`, `party`, `started`, `due`, `returned`, `add_task` and
  `hk_task_id`.
- The `managed_by` block that Home Keeper shows for a library task.
