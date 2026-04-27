"""Shared pytest fixtures for hermes-plugin-rides."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _load_plugin_module() -> ModuleType:
    """Load the plugin entrypoint (root __init__.py) the way Hermes does — by file path."""
    spec = importlib.util.spec_from_file_location(
        "hermes_plugin_rides", PROJECT_ROOT / "__init__.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="session")
def plugin_module() -> ModuleType:
    return _load_plugin_module()
