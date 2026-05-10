"""Verify plugin.yaml matches what hermes-agent's manifest parser actually reads.

The parser at ``hermes_cli/plugins.py:995-1007`` recognises:
``name, version, description, author, requires_env, provides_tools,
provides_hooks, kind``.

Anything else is silently ignored — keeping dead fields in the manifest
misleads contributors and is a maintenance hazard.
"""

from __future__ import annotations

from pathlib import Path

import yaml

PLUGIN_YAML = Path(__file__).resolve().parent.parent / "plugin.yaml"

EXPECTED_TOOLS = {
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


def _load_manifest() -> dict:
    return yaml.safe_load(PLUGIN_YAML.read_text())


def test_manifest_declares_kind_standalone() -> None:
    """Setting kind explicitly avoids the loader's auto-detection heuristics."""
    assert _load_manifest().get("kind") == "standalone"


def test_manifest_lists_all_provided_tools() -> None:
    """provides_tools powers `hermes plugins list` output."""
    assert set(_load_manifest().get("provides_tools", [])) == EXPECTED_TOOLS


def test_manifest_omits_silently_ignored_fields() -> None:
    """Fields the parser does not read should not be in the manifest."""
    manifest = _load_manifest()
    for dead_field in ("entrypoint", "dependencies", "permissions", "skills"):
        assert dead_field not in manifest, (
            f"plugin.yaml contains '{dead_field}' which the loader silently ignores"
        )
