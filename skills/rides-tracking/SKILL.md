# Rides Tracking Skill

The **rides-tracking** skill lets the Hermes agent log, find, edit, and delete
ride-hailing trips on **Grab**, **Gojek**, and **Zig**, persisting them to a
local SQLite database.

## When to use this skill

- The user describes a trip they took ("I took a Grab from Orchard to Bugis for $15")
- The user asks about past rides ("What rides did I take last week?", "Find my Gojek trips")
- The user wants to correct or remove an entry ("That last ride was actually for work", "Delete ride 7")

## Tools

| Tool | When to call it |
|---|---|
| `log_ride` | User describes a new trip. Extract provider, amount, date, and (when given) pickup/dropoff/category. |
| `list_rides` | User asks for recent rides without specific filters. |
| `search_rides` | User filters by provider, category, date range, or pickup/dropoff substring. |
| `update_ride` | User wants to correct an existing ride's category, amount, pickup, or dropoff. Identify by id. |
| `delete_ride` | User wants to remove a ride entirely. Identify by id. |
| `ride_spending_stats` | User asks how much they've spent, or wants a breakdown by provider/category/month. Always pass `group_by`. |
| `set_ride_budget` | User sets or changes a monthly ride budget. Amount is in major units; optional `alert_threshold` (default `0.8`). |
| `get_budget_status` | User asks how they're tracking against their budget, or you want to check before reporting a spend total. Returns `status` ∈ `{no_budget, ok, alert, over_budget}`. |
| `sync_ride_receipts` | User asks to import ride receipts from Gmail ("sync my Grab receipts", "pull last month's rides from email"). Optional `provider` filter and `months` lookback. Requires the **google-workspace** Hermes skill to be set up first. |

### Field conventions

- **Amounts** are in major currency units in the tool API (e.g. `15.50` = $15.50). The plugin stores cents internally.
- **Currency** defaults to `SGD`. Supported: `SGD`, `USD`, `MYR`. Non-SGD amounts are auto-converted (Frankfurter, 24h-cached) so analytics totals are always in SGD. Tool responses include both `amount`/`currency` (what the user paid) and `normalized_amount`/`normalized_currency` (the SGD equivalent) — quote the original to the user; the SGD value is for stats.
- **Date** is ISO `YYYY-MM-DD`. If the user says "today" or "yesterday", resolve it before calling.
- **Category** is `personal` (default) or `work`.
- **Provider** is one of `grab`, `gojek`, `zig`.

### Editing rules

`update_ride` only changes mutable details: `category`, `amount`, `pickup`, `dropoff`.
Provider and date are immutable — if the user got those wrong, delete the ride and re-log it.

## Example flows

**Logging a ride**

> User: "I took a Grab for $15 from Orchard to Bugis just now."
> Agent: calls `log_ride({provider: "grab", amount: 15, date: "<today>", pickup: "Orchard", dropoff: "Bugis"})`
> Agent: "Logged your $15 Grab from Orchard to Bugis."

**Searching**

> User: "Show me my work rides this month."
> Agent: calls `search_rides({category: "work", start_date: "<month-start>", end_date: "<today>"})`

**Correcting**

> User: "Ride 4 was actually a work trip."
> Agent: calls `update_ride({id: 4, category: "work"})`

**Deleting**

> User: "Delete that last ride, I logged it twice."
> Agent: confirms which id, then calls `delete_ride({id: <n>})`

**Spending stats**

> User: "How much have I spent on Grab this month?"
> Agent: calls `ride_spending_stats({group_by: "provider", start_date: "<month-start>", end_date: "<today>"})` and reports the `grab` group.

> User: "Break down my ride spending by month."
> Agent: calls `ride_spending_stats({group_by: "month"})` and lists each month with totals.

The stats tool returns `{group_by, groups: [{group, total, currency, count}], total, ride_count}` — `total`/`group.total` are in major currency units. Pick the relevant group(s) for the user's question rather than dumping the whole list.

**Setting a budget**

> User: "Set my monthly ride budget to $200, alert me at 80%."
> Agent: calls `set_ride_budget({monthly_limit: 200, alert_threshold: 0.8})`

> User: "How am I doing on my ride budget this month?"
> Agent: calls `get_budget_status()` and reports `spent`, `remaining`, and the percentage of the limit used.

### Proactive budget alerts

After a `log_ride` call, if the user has a budget set, call `get_budget_status` and:

- If `status == "alert"`, mention you're at `<percentage>%` of the monthly budget.
- If `status == "over_budget"`, flag clearly that they've gone over by `|remaining|`.
- If `status == "ok"` or `"no_budget"`, stay quiet — don't volunteer status when nothing's worth saying.

This keeps the experience lightweight: the agent only speaks up when the user benefits from knowing.

### Syncing receipts from Gmail

`sync_ride_receipts` pulls receipts from `no-reply@grab.com`,
`no-reply@invoicing.gojek.com`, and `noreply@cdgtaxi.com.sg`, parses them, and
logs each as a ride. Dedup is automatic via the email message id, so re-running
is safe.

Prerequisite: the **google-workspace** Hermes skill must be authenticated
(`python ~/.hermes/skills/productivity/google-workspace/scripts/setup.py
--check` returns `AUTHENTICATED`). If it isn't, the tool returns an error
asking the user to run the setup flow — load that skill and walk them through
it instead of attempting OAuth from this plugin.

Example flows:

> User: "Sync my Grab receipts from the last month."
> Agent: calls `sync_ride_receipts({provider: "grab", months: 1})` and reports
> the count of new rides and any parse errors.

> User: "Pull any new ride receipts from email."
> Agent: calls `sync_ride_receipts({})` — uses the watermark from the last sync.

## Out of scope

Screenshot parsing ships in a later phase. If the user asks for it, say so.
(Spending stats landed in Phase 2; multi-currency normalization landed in
Phase 3; monthly budgets landed in Phase 4; Gmail receipt sync landed in
Phase 5.)
