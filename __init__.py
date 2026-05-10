"""hermes-plugin-rides — Hermes agent plugin for tracking ride-hailing expenses.

Supports Grab, Gojek, and Zig ride receipts with Gmail sync,
budget tracking, and spending analytics.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

__version__ = "0.1.0"

DEFAULT_DB_PATH = Path(os.path.expanduser("~/.hermes/plugins/rides/rides.db"))


def register(
    ctx: Any,
    *,
    db_path: str | Path | None = None,
    rate_fetcher: Any | None = None,
) -> None:
    """Register the plugin's tools with the Hermes plugin context.

    Args:
        ctx: Hermes ``PluginContext``. Must expose ``register_tool(name, toolset,
            schema, handler, …)`` matching ``hermes_cli/plugins.py:296``.
        db_path: Optional override for the SQLite database location. Defaults to
            ``~/.hermes/plugins/rides/rides.db``. Useful in tests (``":memory:"``).
        rate_fetcher: Optional override for the FX rate fetcher. Defaults to the
            live Frankfurter API client. Tests pass a fake to avoid the network.
    """
    # Imports are deferred to register() so that pytest's collection of the
    # rootdir __init__.py does not require the package to already be wired up
    # under the namespaced loader. Under hermes-agent's PluginManager,
    # ``__package__`` is set to ``hermes_plugins.rides`` before exec_module,
    # making these relative imports resolve correctly.
    from .src import currency as _currency
    from .src import db as _db
    from .src.tools import budget as _budget_tools
    from .src.tools import rides as _rides_tools
    from .src.tools import stats as _stats_tools
    from .src.tools import sync as _sync_tools

    path: str | Path = db_path if db_path is not None else DEFAULT_DB_PATH
    fetcher: _currency.RateFetcher = (
        rate_fetcher if rate_fetcher is not None else _currency.fetch_rate_from_api
    )

    # Lazy-open a single shared connection on first tool invocation. We keep it
    # in a one-element dict so the closure can mutate it without `nonlocal`.
    state: dict[str, Any] = {"conn": None}

    async def _conn() -> Any:
        if state["conn"] is None:
            state["conn"] = await _db.init_db(path)
        return state["conn"]

    # hermes-agent's tool dispatcher places the handler's return value directly
    # into the OpenAI tool message ``content`` field, which must be a string.
    # Strict OpenAI-compat providers (e.g. z.ai's coding/paas/v4 endpoint)
    # reject a JSON object there with HTTP 400 / code 1210. Serialize here.
    def _as_json(result: dict[str, Any]) -> str:
        return json.dumps(result, ensure_ascii=False, default=str)

    async def _log_ride(params: dict[str, Any], **_kw: Any) -> str:
        return _as_json(
            await _rides_tools.log_ride_handler(
                await _conn(), params, rate_fetcher=fetcher
            )
        )

    async def _list_rides(params: dict[str, Any] | None = None, **_kw: Any) -> str:
        return _as_json(await _rides_tools.list_rides_handler(await _conn(), params))

    async def _search_rides(params: dict[str, Any] | None = None, **_kw: Any) -> str:
        return _as_json(await _rides_tools.search_rides_handler(await _conn(), params))

    async def _update_ride(params: dict[str, Any], **_kw: Any) -> str:
        return _as_json(
            await _rides_tools.update_ride_handler(
                await _conn(), params, rate_fetcher=fetcher
            )
        )

    async def _delete_ride(params: dict[str, Any], **_kw: Any) -> str:
        return _as_json(await _rides_tools.delete_ride_handler(await _conn(), params))

    async def _ride_spending_stats(params: dict[str, Any], **_kw: Any) -> str:
        return _as_json(
            await _stats_tools.ride_spending_stats_handler(await _conn(), params)
        )

    async def _set_ride_budget(params: dict[str, Any], **_kw: Any) -> str:
        return _as_json(
            await _budget_tools.set_ride_budget_handler(await _conn(), params)
        )

    async def _get_budget_status(
        params: dict[str, Any] | None = None, **_kw: Any
    ) -> str:
        return _as_json(
            await _budget_tools.get_budget_status_handler(await _conn(), params)
        )

    async def _sync_ride_receipts(
        params: dict[str, Any] | None = None, **_kw: Any
    ) -> str:
        return _as_json(
            await _sync_tools.sync_ride_receipts_handler(
                await _conn(), params, rate_fetcher=fetcher
            )
        )

    for descriptor, handler in (
        (_rides_tools.LOG_RIDE_TOOL, _log_ride),
        (_rides_tools.LIST_RIDES_TOOL, _list_rides),
        (_rides_tools.SEARCH_RIDES_TOOL, _search_rides),
        (_rides_tools.UPDATE_RIDE_TOOL, _update_ride),
        (_rides_tools.DELETE_RIDE_TOOL, _delete_ride),
        (_stats_tools.RIDE_SPENDING_STATS_TOOL, _ride_spending_stats),
        (_budget_tools.SET_RIDE_BUDGET_TOOL, _set_ride_budget),
        (_budget_tools.GET_BUDGET_STATUS_TOOL, _get_budget_status),
        (_sync_tools.SYNC_RIDE_RECEIPTS_TOOL, _sync_ride_receipts),
    ):
        ctx.register_tool(
            name=descriptor["name"],
            toolset="rides",
            schema=descriptor,
            handler=handler,
            is_async=True,
        )
