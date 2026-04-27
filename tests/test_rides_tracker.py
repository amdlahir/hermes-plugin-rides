"""Tests for the rides_tracker handler stub."""

from __future__ import annotations

import pytest

from src import rides_tracker


def test_supported_providers() -> None:
    assert set(rides_tracker.SUPPORTED_PROVIDERS) == {"grab", "gojek", "zig"}


@pytest.mark.asyncio
async def test_handle_default_intent() -> None:
    result = await rides_tracker.handle({})
    assert "rides.list" in result


@pytest.mark.asyncio
async def test_handle_passes_through_intent() -> None:
    result = await rides_tracker.handle({"intent": "rides.summary"})
    assert "rides.summary" in result
