# Active-work Svvarm alerts

## Results

In three successful synthetic trials a revised decision entered Svvarm while an agent was running a 24-second preparation command. Each host retrieved the alert on its next explicit inbox check and used it before editing the output. None of these conversations requested an MCP resource subscription, and the transport trace recorded no resource-update notification. [Per-host timing and alert references](../results/active-alerts.json)

| Host | Published after work began | Inbox read after publication | Verified output |
| --- | ---: | ---: | --- |
| Codex CLI | 0.40 s | 25.73 s | `57 mm` |
| Antigravity CLI | 0.51 s | 27.97 s | `57 mm` |
| Antigravity desktop app | 0.46 s | 159.36 s | `57 mm` |

The desktop delay includes the time before the host issued the MCP call. An inbox permission prompt appeared in the app. The MCP response followed its request in under 10 ms in each of the three trials. The figures describe these runs. They are not a latency benchmark.

Antigravity CLI's first attempt timed out after 100 seconds. SQLite recorded the alert during work, and the log contained no inbox request after publication. A fresh trial with a longer timeout retrieved the alert and completed the edit.

The desktop app's first conversation completed the MCP handshake and tools listing, then stopped because it could not invoke the lazily loaded tools. On retry, the workspace entry eagerly loaded `announce_intent`, `check_inbox` and `get_alert`. The new conversation announced intent, completed preparation and used the alert from `check_inbox`. [Antigravity MCP tool loading](https://antigravity.google/docs/mcp/#eager-loading)

The standalone Antigravity IDE 2.10.0 started without an inspectable window during setup. The desktop leg switched to the current Antigravity app at the user's request. Standalone IDE delivery remains unverified.

## Method

1. Give each host a separate, disposable project and configure Svvarm with its own SQLite database. Ask the agent to announce an intent under `print/trim` before running a bounded local preparation command. Start with the tentative width of 42 mm.
2. Have the preparation command write a start marker, wait 24 seconds and write an end marker. On the start marker, a second MCP client publishes a decision for 57 mm on the same topic and records the publishing time. Confirm the publication routes to the active intent.
3. Trace only MCP method names, tool names, request IDs and timestamps. Observe whether the host issues `resources/subscribe` or receives `notifications/resources/updated` before its explicit check. Have the agent call `check_inbox` before writing the decision to `result.txt`.
4. Verify the alert cites both the new decision and the receiving agent's intent. Compare the start, publication, end, inbox response and output times. Check the file contains the revised width.

The low-level subscription test still verifies delivery to a client that subscribes explicitly. The new un-subscribed regression case covers a decision published by a separate MCP connection and retrieved before the next action. In these host runs the practical checkpoint is an explicit inbox check between preparation and edit. The trial uses synthetic inputs and records no private session history. [MCP resource subscriptions](https://modelcontextprotocol.io/specification/2025-06-18/server/resources#subscriptions) · [MCP tests](../tests/test_mcp.py)
