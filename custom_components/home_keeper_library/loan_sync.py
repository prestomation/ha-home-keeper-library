"""The Home Assistant side of the loan tasks in Home Keeper.

The pure planner is ``loan_tasks.py``. This module reads the tasks with
``home_keeper.list_tasks``, applies the plan with the Home Keeper services, and
writes the loan changes through the store. The contract is sections 1 to 6 of
``docs/INTEGRATING.md`` in Home Keeper:

* Each call to Home Keeper is guarded with ``has_service`` and sends
  ``origin: "home_keeper_library"``.
* ``home_keeper_task_completed`` of the linked task of a loan returns the loan.
  The event of a completion that the library sent itself has the library origin
  and is ignored, so there is no loop.
* ``home_keeper_task_deleted`` of the linked task of a loan clears its task id.
* A reconcile pass runs at setup, after each change of a loan, and when Home
  Keeper asks the companions to register again. After an error of Home Keeper, it
  runs again after some time.
"""

from __future__ import annotations

import contextlib
import logging
from typing import TYPE_CHECKING, Any

import voluptuous as vol
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError

from . import loan_tasks
from .backend_i18n import resolve_string
from .const import (
    HOME_KEEPER_DOMAIN,
    HOME_KEEPER_EVENT_TASK_COMPLETED,
    HOME_KEEPER_EVENT_TASK_DELETED,
    ORIGIN,
)
from .models import LibraryError
from .pass_runner import PassRunner
from .passes import PassResult

if TYPE_CHECKING:
    from .coordinator import LibraryCoordinator

_LOGGER = logging.getLogger(__name__)


class LoanSync(PassRunner):
    """Keeps the Home Keeper tasks of the loans in step with the loans."""

    _name = "loan"
    # Such as: add a task, delete it because the user refused it, and clear the link.
    _max_changed = 3

    def __init__(self, hass: HomeAssistant, coordinator: LibraryCoordinator) -> None:
        super().__init__(hass, coordinator)
        self._loans_seen: str = ""
        self._links: dict[str, str] = {}
        # The tasks that the library deletes now.
        self._deleting: set[str] = set()
        # The tasks that the user deleted since the last read.
        self._deleted: set[str] = set()
        # The loan of each linked task that was not in the list.
        self._replaced: dict[str, str] = {}
        # A call of this pass gave an error.
        self._failed = False
        # The Home Keeper link turns this on while Home Keeper takes loan tasks.
        self.enabled = False

    @callback
    def async_start(self) -> None:
        """Listen for the Home Keeper task events and the store changes."""
        bus = self._hass.bus
        self._unsubs.append(
            bus.async_listen(HOME_KEEPER_EVENT_TASK_COMPLETED, self._on_completed)
        )
        self._unsubs.append(
            bus.async_listen(HOME_KEEPER_EVENT_TASK_DELETED, self._on_deleted)
        )
        self._unsubs.append(
            self._coordinator.store.async_add_listener(self._on_store_change)
        )
        self.async_schedule()

    def _loans_key(self) -> str:
        # A pass writes the task id itself, so that field asks for no pass.
        loans = self._coordinator.store.state["loans"]
        return repr(
            sorted(
                (k, sorted((f, x) for f, x in v.items() if f != "hk_task_id"))
                for k, v in loans.items()
            )
        )

    @callback
    def _on_store_change(self) -> None:
        key = self._loans_key()
        if key != self._loans_seen:
            self.async_schedule()

    def _available(self) -> bool:
        return self.enabled and self._hass.services.has_service(
            HOME_KEEPER_DOMAIN, "list_tasks"
        )

    async def _hk(
        self, service: str, data: dict[str, Any], *, response: bool = False
    ) -> Any:
        """Call a Home Keeper service. Return None if the call fails."""
        if not self._hass.services.has_service(HOME_KEEPER_DOMAIN, service):
            return None
        try:
            return await self._hass.services.async_call(
                HOME_KEEPER_DOMAIN,
                service,
                data,
                blocking=True,
                return_response=response,
            )
        except (HomeAssistantError, ValueError, vol.Invalid) as err:
            _LOGGER.debug("home_keeper.%s failed: %s", service, err)
            self._failed = True
            return None

    async def async_reconcile(self) -> None:
        """Make the Home Keeper tasks match the loans."""
        await self.async_run()

    async def _pass(self) -> PassResult:
        store = self._coordinator.store
        self._loans_seen = self._loans_key()
        self._links.update(loan_tasks.task_links(store.state["loans"]))
        if not self._available():
            return PassResult()
        self._failed = False
        self._deleted.clear()
        response = await self._hk("list_tasks", {}, response=True)
        if not isinstance(response, dict) or not isinstance(
            response.get("tasks"), list
        ):
            return PassResult(failed=self._failed)
        plan = loan_tasks.plan_reconcile(
            store.state["loans"],
            response["tasks"],
            self._coordinator.config_entry.entry_id,
            self._links,
            self._replaced,
        )
        self._replaced = plan.replaced
        for op in plan.steps(lambda: store.state["loans"]):
            await self._do(op)
        return PassResult(plan.changes_loans, self._failed)

    async def _do(self, op: loan_tasks.LoanTaskOp) -> None:
        store = self._coordinator.store
        match op:
            case loan_tasks.BindTaskOp():
                await self._link(op.loan_id, op.task_id)
            case loan_tasks.AddTaskOp():
                await self._add_task(store.state["loans"][op.loan_id])
            case loan_tasks.CompleteTaskOp():
                data = {"task_id": op.task_id, "origin": ORIGIN}
                await self._hk("complete_task", data)
            case loan_tasks.DeleteTaskOp():
                self._deleting.add(op.task_id)
                await self._hk("delete_task", {"task_id": op.task_id, "force": True})
                self._deleting.discard(op.task_id)
            case loan_tasks.UpdateDueOp():
                await self._hk("update_task", {"task_id": op.task_id, "due": op.due})
            case loan_tasks.ForgetTaskOp():
                await store.forget_loan_task(op.loan_id, disable=op.disable)
            case loan_tasks.ReturnLoanOp():
                with contextlib.suppress(LibraryError):
                    await store.return_loan(op.loan_id, origin=ORIGIN)

    async def _add_task(self, loan: dict[str, Any]) -> None:
        store = self._coordinator.store
        lang = self._hass.config.language
        book = store.state["books"].get(loan["book_id"]) or {}
        payload = loan_tasks.add_task_payload(
            loan,
            name=resolve_string(
                lang,
                loan_tasks.task_name_key(loan),
                title=book.get("title", ""),
                party=loan.get("party", ""),
            ),
            completion_prompt=resolve_string(lang, "loan_task.completion_prompt"),
            config_entry_id=self._coordinator.config_entry.entry_id,
        )
        result = await self._hk("add_task", payload, response=True)
        task_id = result.get("task_id") if isinstance(result, dict) else None
        if isinstance(task_id, str):
            await self._link(loan["id"], task_id)

    async def _link(self, loan_id: str, task_id: str) -> None:
        store = self._coordinator.store
        op = loan_tasks.link_op(store.state["loans"], loan_id, task_id, self._deleted)
        if isinstance(op, loan_tasks.BindTaskOp):
            await store.set_loan_task(loan_id, task_id)
        else:
            await store.forget_loan_task(loan_id, disable=op.disable)

    @callback
    def _on_completed(self, event: Event[Any]) -> None:
        if not self.enabled or event.data.get("origin") == ORIGIN:
            return
        loans = self._coordinator.store.state["loans"]
        if loan_id := loan_tasks.loan_to_return(loans, event.data):
            self._hass.async_create_task(self._return(loan_id))

    async def _return(self, loan_id: str) -> None:
        store = self._coordinator.store
        loan = store.state["loans"].get(loan_id)
        if loan is None or loan.get("returned"):
            return
        await store.return_loan(loan_id, origin=ORIGIN)

    @callback
    def _on_deleted(self, event: Event[Any]) -> None:
        if not self.enabled:
            return
        task_id = event.data.get("task_id")
        if task_id not in self._deleting:
            self._deleted.add(task_id)
        store = self._coordinator.store
        if loan_id := loan_tasks.loan_without_task(
            store.state["loans"], event.data, self._deleting, self._replaced
        ):
            self._hass.async_create_task(store.forget_loan_task(loan_id, disable=True))
