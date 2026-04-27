"""Core ride tracking handler and logic."""

SUPPORTED_PROVIDERS = ("grab", "gojek", "zig")


async def handle(context):
    """Main skill handler invoked by the Hermes agent.

    Args:
        context: The Hermes skill execution context containing
            the user message, intent, and available tools.

    Returns:
        A response string or structured result for the agent.
    """
    intent = context.get("intent", "rides.list")
    # TODO: implement intent routing
    return f"Rides tracking handler invoked with intent: {intent}"
