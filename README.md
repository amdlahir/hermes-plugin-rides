# hermes-plugin-rides

Hermes agent plugin for tracking ride-hailing expenses — **Grab**, **Gojek**, **Zig** — with Gmail sync, budget tracking, and spending analytics.

## Features

- 🚗 **Multi-provider support** — Grab, Gojek, Zig
- 📧 **Gmail sync** — Automatically import ride receipts from email
- 💰 **Budget tracking** — Set monthly budgets and get overspend alerts
- 📊 **Spending analytics** — Trends, averages, and breakdowns by provider

## Installation

```bash
hermes plugin install hermes-plugin-rides
```

## Usage

Once installed, the plugin registers the `rides-tracking` skill with your Hermes agent.

## Development

```bash
git clone https://github.com/amdlahir/hermes-plugin-rides.git
cd hermes-plugin-rides
pip install -e ".[dev]"
```

### Feedback loops

```bash
pytest          # run tests
ty check        # type check
ruff check .    # lint
```

## License

MIT
