"""hermes-plugin-rides — Hermes agent plugin for tracking ride-hailing expenses.

Supports Grab, Gojek, and Zig ride receipts with Gmail sync,
budget tracking, and spending analytics.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from src import db as _db
from src.tools import rides as _rides_tools

__version__ = "0.1.0"

DEFAULT_DB_PATH = Path(os.path.expanduser("~/.hermes/plugins/rides/rides.db"))


def register(ctx: Any, *, db_path: str | Path | None = None) -> None:
    """Register the plugin's tools with the Hermes plugin context.

    Args:
        ctx: Hermes ``PluginContext``. Must expose ``register_tool(name, description,
            parameters, handler)``.
        db_path: Optional override for the SQLite database location. Defaults to
            ``~/.hermes/plugins/rides/rides.db``. Useful in tests (``":memory:"``).
    """
    path: str | Path = db_path if db_path is not None else DEFAULT_DB_PATH

    # Lazy-open a single shared connection on first tool invocation. We keep it
    # in a one-element dict so the closure can mutate it without `nonlocal`.
    state: dict[str, Any] = {"conn": None}

    async def _conn() -> Any:
        if state["conn"] is None:
            state["conn"] = await _db.init_db(path)
        return state["conn"]

    async def _log_ride(params: dict[str, Any]) -> dict[str, Any]:
        return await _rides_tools.log_ride_handler(await _conn(), params)

    async def _list_rides(params: dict[str, Any] | None = None) -> dict[str, Any]:
        return await _rides_tools.list_rides_handler(await _conn(), params)

    ctx.register_tool(
        name=_rides_tools.LOG_RIDE_TOOL["name"],
        description=_rides_tools.LOG_RIDE_TOOL["description"],
        parameters=_rides_tools.LOG_RIDE_TOOL["parameters"],
        handler=_log_ride,
    )
    ctx.register_tool(
        name=_rides_tools.LIST_RIDES_TOOL["name"],
        description=_rides_tools.LIST_RIDES_TOOL["description"],
        parameters=_rides_tools.LIST_RIDES_TOOL["parameters"],
        handler=_list_rides,
    )
