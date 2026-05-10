"""Tests for plugin registration via ctx.register_tool."""

from __future__ import annotations

import json
from types import ModuleType
from typing import Any


async def _call(handler: Any, params: dict[str, Any]) -> dict[str, Any]:
    """Invoke a registered handler and parse its JSON-string result.

    Handlers serialize to JSON so the agent can place the value directly into
    a tool message's ``content`` field (strict OpenAI-compat providers reject
    raw objects). Tests still want the parsed dict for ergonomic asserts.
    """
    return json.loads(await handler(params))


class FakeContext:
    """Minimal stand-in for ``hermes_cli.plugins.PluginContext``.

    Mirrors the real ``register_tool(name, toolset, schema, handler, …)``
    signature (hermes_cli/plugins.py:296) so that the plugin's ``register()``
    is exercised against the contract the agent will actually call it with.
    """

    def __init__(self) -> None:
        self.tools: dict[str, dict[str, Any]] = {}

    def register_tool(
        self,
        *,
        name: str,
        toolset: str,
        schema: dict[str, Any],
        handler: Any,
        check_fn: Any | None = None,
        requires_env: list[Any] | None = None,
        is_async: bool = False,
        description: str = "",
        emoji: str = "",
    ) -> None:
        self.tools[name] = {
            "toolset": toolset,
            "schema": schema,
            "handler": handler,
        }


def test_version(plugin_module: ModuleType) -> None:
    assert plugin_module.__version__ == "0.1.0"


def test_register_is_callable(plugin_module: ModuleType) -> None:
    assert callable(plugin_module.register)


def test_register_registers_all_tools(plugin_module: ModuleType) -> None:
    ctx = FakeContext()
    plugin_module.register(ctx, db_path=":memory:")

    assert set(ctx.tools) == {
        "log_ride",
        "list_rides",
        "search_rides",
        "update_ride",
        "delete_ride",
        "ride_spending_stats",
        "set_ride_budget",
        "get_budget_status",
        "sync_ride_receipts",
    }
    for tool in ctx.tools.values():
        assert callable(tool["handler"])
        assert tool["toolset"] == "rides"
        assert isinstance(tool["schema"], dict)
        assert tool["schema"]["parameters"]["type"] == "object"
        # The schema dict carries the public name/description/parameters that
        # the agent surfaces in its tool catalog.
        assert "name" in tool["schema"]
        assert "description" in tool["schema"]


async def test_handlers_accept_extra_dispatcher_kwargs(plugin_module: ModuleType) -> None:
    """hermes-agent's tool dispatcher passes extras like ``task_id`` to every
    handler. Closures must absorb them or every tool call dies with a TypeError
    before reaching the real handler. See logs/errors.log around 2026-05-10."""
    ctx = FakeContext()
    plugin_module.register(ctx, db_path=":memory:")

    for tool_name in (
        "log_ride", "list_rides", "search_rides", "update_ride", "delete_ride",
        "ride_spending_stats", "set_ride_budget", "get_budget_status",
        "sync_ride_receipts",
    ):
        handler = ctx.tools[tool_name]["handler"]
        # We don't care if the handler errors on bogus params — only that it
        # doesn't reject the extra kwarg before the real call site sees it.
        try:
            await handler({}, task_id="abc-123", trace_id="xyz")
        except TypeError as e:
            if "unexpected keyword argument" in str(e):
                raise AssertionError(
                    f"{tool_name} handler rejects extra dispatcher kwargs: {e}"
                ) from e
        except Exception:
            pass  # business-logic failures are fine; we only assert no kwarg-rejection


async def test_log_ride_then_list_rides_end_to_end(plugin_module: ModuleType) -> None:
    """Drive the registered handlers end-to-end against an in-memory DB."""
    ctx = FakeContext()
    plugin_module.register(ctx, db_path=":memory:")

    log_result = await _call(
        ctx.tools["log_ride"]["handler"],
        {
            "provider": "grab",
            "amount": 15.5,
            "currency": "SGD",
            "date": "2026-04-27",
            "pickup": "Orchard",
            "dropoff": "Bugis",
            "category": "personal",
        },
    )
    assert log_result["status"] == "logged"
    assert log_result["ride"]["provider"] == "grab"
    assert log_result["ride"]["amount"] == 15.5

    list_result = await _call(ctx.tools["list_rides"]["handler"], {"limit": 10})
    assert len(list_result["rides"]) == 1
    assert list_result["rides"][0]["pickup"] == "Orchard"
    assert list_result["rides"][0]["dropoff"] == "Bugis"


async def test_search_update_delete_end_to_end(plugin_module: ModuleType) -> None:
    ctx = FakeContext()
    plugin_module.register(ctx, db_path=":memory:")

    logged = await _call(
        ctx.tools["log_ride"]["handler"],
        {
            "provider": "grab",
            "amount": 10.0,
            "date": "2026-04-01",
            "pickup": "Orchard",
            "dropoff": "Bugis",
        },
    )
    ride_id = logged["ride"]["id"]

    found = await _call(
        ctx.tools["search_rides"]["handler"], {"pickup_contains": "Orch"}
    )
    assert len(found["rides"]) == 1

    updated = await _call(
        ctx.tools["update_ride"]["handler"],
        {"id": ride_id, "amount": 20.0, "category": "work"},
    )
    assert updated["status"] == "updated"
    assert updated["ride"]["amount"] == 20.0
    assert updated["ride"]["category"] == "work"

    deleted = await _call(ctx.tools["delete_ride"]["handler"], {"id": ride_id})
    assert deleted["status"] == "deleted"

    after = await _call(ctx.tools["list_rides"]["handler"], {})
    assert after["rides"] == []


async def test_log_ride_with_fx_normalizes_to_sgd(plugin_module: ModuleType) -> None:
    """register() should accept a fake rate_fetcher and thread it through log_ride."""

    async def fake_fx(_from, _to):
        return 1.35

    ctx = FakeContext()
    plugin_module.register(ctx, db_path=":memory:", rate_fetcher=fake_fx)

    result = await _call(
        ctx.tools["log_ride"]["handler"],
        {"provider": "grab", "amount": 10.0, "currency": "USD", "date": "2026-04-27"},
    )
    ride = result["ride"]
    assert ride["amount"] == 10.0
    assert ride["currency"] == "USD"
    assert ride["normalized_amount"] == 13.5
    assert ride["normalized_currency"] == "SGD"


async def test_ride_spending_stats_end_to_end(plugin_module: ModuleType) -> None:
    ctx = FakeContext()
    plugin_module.register(ctx, db_path=":memory:")

    for params in (
        {"provider": "grab", "amount": 10, "date": "2026-04-01"},
        {"provider": "grab", "amount": 15, "date": "2026-04-15"},
        {"provider": "gojek", "amount": 8, "date": "2026-04-20"},
    ):
        await _call(ctx.tools["log_ride"]["handler"], params)

    stats = await _call(
        ctx.tools["ride_spending_stats"]["handler"], {"group_by": "provider"}
    )
    assert stats["total"] == 33.0
    assert stats["ride_count"] == 3
    by_group = {g["group"]: g for g in stats["groups"]}
    assert by_group["grab"]["total"] == 25.0
    assert by_group["gojek"]["total"] == 8.0


async def test_set_budget_then_get_budget_status_end_to_end(plugin_module: ModuleType) -> None:
    ctx = FakeContext()
    plugin_module.register(ctx, db_path=":memory:")

    set_result = await _call(
        ctx.tools["set_ride_budget"]["handler"],
        {"monthly_limit": 200, "alert_threshold": 0.8},
    )
    assert set_result["status"] == "set"

    await _call(
        ctx.tools["log_ride"]["handler"],
        {"provider": "grab", "amount": 170, "date": "2026-04-15"},
    )

    status = await _call(
        ctx.tools["get_budget_status"]["handler"], {"today": "2026-04-28"}
    )
    assert status["status"] == "alert"
    assert status["spent"] == 170.0
    assert status["alert"] is True
