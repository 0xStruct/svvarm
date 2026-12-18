# Svvarm

Svvarm gives MCP agents a shared project memory and individual inboxes. An agent declares a plan. When another agent publishes a related discovery, Svvarm puts a warning or reference in the first agent's inbox, even if the two agents never spoke to each other.

Shared project memory and routing run locally. A separate synthetic evaluation tests how well SubQ Savant can route findings from plain text. No API key is needed to use the MCP tools, dashboard or replay.

See the [implementation plan](docs/implementation-plan.md) for the next release, proposed benchmarks and model recommendations.

## Start here

Use Python 3.12 or 3.13 and uv. From the repository root, run

```sh
uv sync --frozen --python 3.12
uv run svvarm dashboard
```

Open [the synthetic monitor](http://127.0.0.1:8732). Select Gemini-19. Event 648 publishes a size in KiB. Event 3846 forwards the value unchanged under a new name. At 5978 Gemini-19 expects bytes. The evidence trail shows why Savant routed an alert to that agent. Search Memory for a channel name or download the four saved reviews from Benchmark.

This is a replay of a real model evaluation on fictional reports. It runs in a temporary database separate from your project. No agents are launched by the viewer.

## Connect two local clients

For a fresh checkout run `uv run svvarm init` once. If the two host files already exist, use `uv run svvarm config` to inspect the entries and merge any missing settings. The generator refuses to replace existing files. To target another directory, pass its path after `init` or `config`. Generated entries include absolute paths to the installed interpreter and shared database. Regenerate them if you move the installation.

* [Codex](https://learn.chatgpt.com/docs/extend/mcp?surface=cli) reads the project entry in `.codex/config.toml` for trusted projects. Open the Svvarm directory itself as the project. Check the MCP list in a new session. If your host ignores project configuration, use the printed stdio command and arguments in its MCP settings.
* [Claude Code](https://code.claude.com/docs/en/mcp) uses `.mcp.json`. Open the same project and enable the server in the host when prompted.
* Any stdio client can run the equivalent of `svvarm mcp --agent reviewer --db /absolute/project/.svvarm/memory.sqlite`. Use a unique name for each concurrent worker. Reuse a name on restart to pick up the same inbox.

Run the project monitor separately in the project directory.

```sh
uv run svvarm dashboard --db .svvarm/memory.sqlite --port 8733
```

Open [local project activity](http://127.0.0.1:8733). The monitor refreshes every two seconds and displays up to 100 active alerts, unread first. Search returns the most recent 60 matching events. The Benchmark tab always shows the saved synthetic trial.

### Try a handoff

1. Ask Codex to call `announce_intent` with topic `preview/width`, body `Render the preview` and unit `mm`.
2. Ask Claude to call `publish_discovery` with topic `paper/width`, body `Paper sizes are recorded in inches`, unit `inches` and evidence `spec.md:24`.
3. Ask Claude to call `link_topics` with upstream `paper/width`, topic `preview/width` and body `The preview copies the value unchanged`.
4. Ask Codex to call `get_alert` for the oldest unread alert and all three citations. Verify the conversion, call `acknowledge` with the alert ID and retire the finished plan through `close_event`.

The same warning fires when the discovery comes first. For an automated version using two MCP clients with no paid model calls, run `uv run pytest -q tests/test_mcp.py`.

## Coordination protocol

| Tool | What the agent does |
| --- | --- |
| `get_briefing` | Search shared memory by optional literal `query`. Page with `before` and `limit` up to 40. Use `include_closed` to see retired events. |
| `announce_intent` | Publish a plan with `topic`, `body`, optional `unit` and `evidence`. Another agent planning work on the same topic triggers a warning for both. |
| `publish_discovery` | Publish a fact with the same fields. An optional unit describes a producer. |
| `link_topics` | Declare that `upstream` feeds `topic` without conversion. Include `body` and optional `evidence`. |
| `get_alert` | Read the oldest unread alert or a specific owned `alert` and its ordered evidence. A read never acknowledges it. |
| `get_event` | Read the cited `event` even after closure. |
| `check_inbox` | Return up to 20 unread alerts, optionally waiting up to 30 seconds using `wait_seconds`. |
| `acknowledge` | Mark an `alert` for the current identity handled. |
| `close_event` | Retire an owned `event` and invalidate alerts that used it. Publish a replacement to revise it. |

The original eight tools include the caller's unread inbox by default. Pass an optional `cursor` for incremental updates. The new `get_alert` tool returns only the requested bundle. Hosts supporting [MCP resource subscriptions](https://modelcontextprotocol.io/specification/2025-06-18/server/resources) can subscribe to `svvarm://local/inbox`. The server checks for changes every 250 ms while subscribed. A notification tells the host to reread the resource. Hosts decide when to surface changes. Agents without subscriptions should check at milestones. An idle model may need another turn to react.

Each MCP process has a fixed agent name. SQLite serializes writes and commits each event with its alerts. Repeating an identical active event reuses its ID. Topics are case-insensitive exact keys. Discovery routing follows unchanged links upstream, guards against cycles and cites a path. When both sides give units, matching strings suppress a warning and different strings trigger one. Use consistent case and spelling. General discoveries from peers route by topic. Monitor citations before acting. No automatic code changes, task cancellation, agent spawning or semantic matching of unrelated topics occurs.

### Read only what changed

Call `check_inbox` with `{"cursor":0}` to start. An example response for one new alert follows.

```json
{
  "agent": "codex",
  "changes": [{"cursor": 7, "alert": 3, "kind": "new"}],
  "cursor": 7,
  "more": false
}
```

1. Apply changes in order. A `new` notice gives the alert ID. Use `get_alert` with `{"alert":3}` to retrieve it. Remove handled or obsolete work on `acknowledged` or `invalidated`. A notice records a past transition, so a later change can already have retired the alert.
2. Persist the last applied cursor per project and agent. Pass it on the next call, including after a restart. Drain pages of up to 20 changes while `more` is true. Gaps are normal because the sequence is shared across agents. Retrying the same read replays transitions after that cursor. Deduplicate by cursor. A read never consumes changes for another client.
3. When caught up, `check_inbox` with `{"cursor":7,"wait_seconds":10}` waits for a newer transition. Unchanged reads have an empty `changes` array and no alert bodies. Omit the cursor to see current unread alerts at any time. Use `acknowledge` explicitly after review.

Opening a v0.1 database adds an append-only change journal and seeds it once with existing unread alerts. Historical transitions before the upgrade are unavailable. The journal stores IDs, recipients and transition types. It is retained with the local database.

### Read evidence in pages

Call `get_alert` without arguments for the oldest unread alert. An empty queue returns a null `alert`. An explicit alert ID can also retrieve an acknowledged alert while it remains active. Each page reads one SQLite snapshot. The returned `alert.refs` lists only the citations on that page, in the same order as `evidence`.

The default page holds up to 10 whole records and 16,384 bytes of indented JSON. Set `limit` from 1 to 20 and `max_bytes` from 512 to 131,072. If `next_offset` is non-null, pass the original alert ID and that offset, for example `{"alert":3,"offset":2}`. A record too large for the page produces an error with the required byte count. If an alert is invalidated between pages, discard the earlier pages and refresh the inbox.

### Measure the context cost

Run `uv run svvarm measure` for the [saved comparison](results/context-6000-37.json). The command creates a temporary synthetic database, checks all 12 routes and compares the exact records returned to each recipient. It requires the cached cl100k_base vocabulary. If it is missing, run `uv run svvarm benchmark` once with network access to populate the cache. Neither command requests model inference.

| Operation | Tool calls | Median estimated tokens | p95 |
| --- | ---: | ---: | ---: |
| Inbox and three separate evidence reads | 4 | 717 | 732 |
| Oldest unread alert with evidence | 1 | 407 | 412 |
| Initial change read and alert by ID | 2 | 463 | 469 |
| Three unchanged inbox polls | 3 | 303 | 312 |
| Three unchanged incremental polls | 3 | 88.5 | 90 |

The bundled review saved 43.24% of the median response tokens on this fixture. Estimates count one copy of each result serialized with `json.dumps(result, indent=2)` and use nearest-rank p95. Tool definitions, request arguments, transport framing and host-specific duplication are outside those totals. The report estimates tool definitions separately. Hosts may include them in context, so savings on a short session can be smaller. Actual host usage and compaction frequency remain unmeasured.

## Synthetic Savant benchmark

A seeded generator creates 2,000 fictional three-agent chains for a print project. Each chain has a publisher, a forwarding link and a consumer. Each of the 6,000 reports comes from one of 100 simulated contributors. The last 24 reports are the pending plans, including 12 compatible controls. Channel names change at the forwarding step. The question is who needs a warning before implementing a plan.

All four calls use [subq-savant-1.4](https://docs.subq.ai/using-the-api/models/), high reasoning effort and identical instructions and output schema. Only the visible events change. Recent history takes a contiguous suffix. BM25 uses the last 24 plans as its query and ranks individual earlier reports once. Trace follows all visible ink and job identifiers from the pending plans recursively. The three limited methods have a 32,768-token transcript budget measured with cl100k_base. Provider input counts include framing and use the provider tokenizer.

### Saved live trial with seed 37

| Input | Reports | Provider input tokens | Complete chains with mismatches | Correct alerts | False alerts | Seconds |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| [Recent](results/live-6000-37-recent.json) | 1,796 | 32,820 | 1 | 0/12 | 1 | 81.70 |
| [BM25](results/live-6000-37-rag.json) | 1,813 | 32,700 | 3 | 2/12 | 1 | 26.62 |
| [Trace](results/live-6000-37-trace.json) | 72 | 1,440 | 12 | 12/12 | 0 | 27.22 |
| [Full](results/live-6000-37-full.json) | 6,000 | 106,666 | 12 | 12/12 | 0 | 46.75 |

An alert earns credit once for the exact recipient and all three visible event IDs. Wrong, duplicate and unsupported routes count as false positives. Recommendations require manual review. The first trace recommendation illustrates why direction matters when converting KiB into bytes. Model failures get no grade. Each result contains the SHA-256 of its canonical request, returned alerts, usage and verdicts.

The full review matched identifier tracing. The local rules also recovered 12/12 using the structured fields directly. This scenario favors explicit links. One trial cannot establish that long context is necessary, that free-form intent will be recognized or that alerts prevented actual mistakes. Execution times include provider latency and can vary.

### Reproduce

```sh
uv run svvarm benchmark
uv run svvarm replay --db .local/rules-demo.sqlite
uv run svvarm replay --savant --db .local/savant-demo.sqlite
```

The first command measures evidence coverage without inference. The tokenizer may download public vocabulary data on first use. Replay requires a new database. By default it runs the same local routing engine used for MCP. With `--savant` it validates the saved full review against the generated channels, recipient and units before delivering those alerts. To inspect one with MCP, use agent `Gemini-19` and the replay database. The local rule timing measures one batched transaction, excluding model calls and MCP transport.

For a new live review, set `SUBQ_API_KEY` in the environment or a private `.env` file. Use `--env-file` for another location. Only the following command sends generated reports to SubQ and may incur provider charges.

```sh
uv run svvarm benchmark --live --seed 37 --size 6000 --methods recent rag trace full
```

Seeds 37, 91 and 156 and sizes 300, 6000 and 19998 are supported. New reviews go to `.local/runs`. Use a different `--output` directory to preserve repeated trials. The bundled dashboard uses the fixed reference run in `results/`.

## Privacy and trust

Svvarm does not import chat logs, inspect code or forward the project database to Savant. Only explicit MCP tool arguments enter memory. The benchmark constructs its own inputs from fixed presets and has no transcript or database input. The dashboard listens on IPv4 loopback and uses local assets. Its HTTP API has no write or inference endpoint.

Use one file per project on a trusted, single-user machine. The SQLite file is unencrypted. Closing an event preserves history. Agent names identify participants within that trusted group and are not authentication. All connected agents may read project memory. Their host applications can send tool outputs to their own model providers. Keep private transcripts, personal data and secrets out of shared messages. Treat discoveries as claims to verify.

## Verification

```sh
uv run pytest -q
uv run ruff check svvarm tests
uv run python tests/browser.py
uv build --wheel
```

Browser checks use installed Chrome and the synthetic dashboard on port 8732. The tests cover independent stdio servers, subscriptions, configuration launchers, persistence, concurrent retries, private marker isolation, closed paths, saved request hashes and offline grading.
