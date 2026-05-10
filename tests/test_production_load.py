"""Verify the plugin loads the way hermes-agent's PluginManager loads it.

The agent's ``hermes_cli/plugins.py:_load_directory_module`` imports a directory
plugin as ``hermes_plugins.<slug>`` via ``spec_from_file_location`` with
``submodule_search_locations=[plugin_dir]``. The plugin directory itself is
*not* added to ``sys.path``. Bare absolute imports of internal modules (e.g.
``from src import db``) therefore fail with ``ModuleNotFoundError``.

We verify the production behavior in a subprocess so pytest's own sys.path
injection cannot mask the failure.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent


_LOADER_PRELUDE = f"""
import importlib.util
import sys
import types

plugin_dir = {str(PROJECT_ROOT)!r}

# Mirror PluginManager._load_directory_module exactly.
ns_parent = "hermes_plugins"
ns_pkg = types.ModuleType(ns_parent)
ns_pkg.__path__ = []
ns_pkg.__package__ = ns_parent
sys.modules[ns_parent] = ns_pkg

module_name = f"{{ns_parent}}.rides"
spec = importlib.util.spec_from_file_location(
    module_name,
    plugin_dir + "/__init__.py",
    submodule_search_locations=[plugin_dir],
)
module = importlib.util.module_from_spec(spec)
module.__package__ = module_name
module.__path__ = [plugin_dir]
sys.modules[module_name] = module
spec.loader.exec_module(module)
"""


def _run_under_loader(body: str) -> subprocess.CompletedProcess:
    """Execute ``body`` in a subprocess after loading the plugin like hermes-agent does."""
    return subprocess.run(
        [sys.executable, "-c", _LOADER_PRELUDE + body],
        capture_output=True,
        text=True,
        cwd="/tmp",
        env={"PATH": "/usr/bin:/bin"},
    )


def test_plugin_loads_under_namespaced_loader() -> None:
    """The plugin's __init__.py must import internals via relative imports."""
    result = _run_under_loader(
        """
assert callable(module.register), "register() not exposed"
print("LOAD_OK")
"""
    )
    assert result.returncode == 0, (
        f"Plugin failed to load under namespaced loader.\n"
        f"stdout: {result.stdout}\nstderr: {result.stderr}"
    )
    assert "LOAD_OK" in result.stdout


def test_register_succeeds_under_namespaced_loader() -> None:
    """All 9 tools must register when ``register()`` runs under the real loader.

    Even if the top-level entrypoint loads, internal modules that use absolute
    ``from src import …`` imports will collide with any other plugin that also
    ships a ``src/`` package — the second-loaded plugin's submodules resolve to
    the first plugin's modules. Forcing a clean subprocess + a sibling fake
    ``src`` module surfaces this.
    """
    body = """
import os, tempfile

# Plant a misleading top-level ``src`` module on sys.path BEFORE register()
# runs, simulating another user plugin (e.g. ~/.hermes/plugins/mortgage/src/)
# that already loaded into sys.modules. With absolute imports, the rides
# plugin's submodules will resolve here and fail.
fake_root = tempfile.mkdtemp()
os.makedirs(fake_root + "/src")
open(fake_root + "/src/__init__.py", "w").close()
open(fake_root + "/src/types.py", "w").close()  # missing all the symbols
sys.path.insert(0, fake_root)

class FakeCtx:
    def __init__(self): self.tools = {}
    def register_tool(self, *, name, toolset, schema, handler, **_):
        self.tools[name] = (toolset, schema)

ctx = FakeCtx()
module.register(ctx, db_path=":memory:")

expected = {
    "log_ride", "list_rides", "search_rides", "update_ride", "delete_ride",
    "ride_spending_stats", "set_ride_budget", "get_budget_status",
    "sync_ride_receipts",
}
got = set(ctx.tools)
assert got == expected, f"tool set mismatch: missing={expected - got}, extra={got - expected}"
for toolset, schema in ctx.tools.values():
    assert toolset == "rides", f"expected toolset=rides, got {toolset}"
print("REGISTER_OK")
"""
    result = _run_under_loader(body)
    assert result.returncode == 0, (
        f"register() failed under namespaced loader.\n"
        f"stdout: {result.stdout}\nstderr: {result.stderr}"
    )
    assert "REGISTER_OK" in result.stdout
