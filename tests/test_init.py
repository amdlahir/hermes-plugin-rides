"""Tests for plugin registration."""

from __init__ import __version__, register


def test_version():
    assert __version__ == "0.1.0"


def test_register_callable():
    assert callable(register)
