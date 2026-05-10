"""Shared pytest fixtures for hermes-plugin-rides."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _load_plugin_module() -> ModuleType:
    """Load the plugin the way ``hermes_cli/plugins.py:_load_directory_module`` does:

    as ``hermes_plugins.<slug>`` with ``submodule_search_locations=[plugin_dir]``.
    """
    ns_parent = "hermes_plugins"
    if ns_parent not in sys.modules:
        ns_pkg = ModuleType(ns_parent)
        ns_pkg.__path__ = []  # type: ignore[attr-defined]
        ns_pkg.__package__ = ns_parent
        sys.modules[ns_parent] = ns_pkg

    module_name = f"{ns_parent}.rides"
    init_file = PROJECT_ROOT / "__init__.py"
    spec = importlib.util.spec_from_file_location(
        module_name,
        init_file,
        submodule_search_locations=[str(PROJECT_ROOT)],
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    module.__package__ = module_name
    module.__path__ = [str(PROJECT_ROOT)]  # type: ignore[attr-defined]
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="session")
def plugin_module() -> ModuleType:
    return _load_plugin_module()
