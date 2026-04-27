"""Tests for plugin registration."""

from __future__ import annotations

from types import ModuleType


def test_version(plugin_module: ModuleType) -> None:
    assert plugin_module.__version__ == "0.1.0"


def test_register_is_callable(plugin_module: ModuleType) -> None:
    assert callable(plugin_module.register)


def test_register_invokes_registry(plugin_module: ModuleType) -> None:
    """register() should call registry.register_skill with the rides-tracking skill."""
    calls: list[dict[str, object]] = []

    class FakeRegistry:
        def register_skill(self, **kwargs: object) -> None:
            calls.append(kwargs)

    plugin_module.register(FakeRegistry())

    assert len(calls) == 1
    skill = calls[0]
    assert skill["name"] == "rides-tracking"
    assert callable(skill["handler"])
