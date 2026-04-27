"""
hermes-plugin-rides — Hermes agent plugin for tracking ride-hailing expenses.

Supports Grab, Gojek, and Zig ride receipts with Gmail sync,
budget tracking, and spending analytics.
"""

__version__ = "0.1.0"


def register(registry):
    """Register the rides-tracking plugin with the Hermes agent.

    Args:
        registry: The Hermes plugin registry instance used to
            register skills, handlers, and configuration schemas.
    """
    from src import rides_tracker  # noqa: F401

    registry.register_skill(
        name="rides-tracking",
        description="Track and analyze ride-hailing expenses from Grab, Gojek, and Zig.",
        handler=rides_tracker.handle,
    )
