# Rides Tracking Skill

## Overview

The **rides-tracking** skill enables the Hermes agent to track, categorize, and analyze ride-hailing expenses from Grab, Gojek, and Zig.

## Capabilities

| Capability | Description |
|---|---|
| `rides.import` | Import ride receipts from Gmail or manual entry |
| `rides.list` | List recent rides with optional date/provider filters |
| `rides.summary` | Get spending summaries (daily, weekly, monthly) |
| `rides.budget` | Set and check monthly ride budgets |
| `rides.analytics` | Trend analysis and provider breakdowns |

## Supported Providers

- **Grab** — GrabCar, GrabBike, GrabShare
- **Gojek** — GoRide, GoCar, GoCar L
- **Zig** — Standard, Premium

## Configuration

```yaml
rides_tracking:
  gmail_sync: true
  budget_monthly: 500000   # in IDR (or local currency)
  currency: IDR
  alert_on_overspend: true
```

## Example Interactions

- "How much did I spend on Grab last week?"
- "Set my monthly ride budget to 500k"
- "Show me my ride expenses breakdown by provider"
