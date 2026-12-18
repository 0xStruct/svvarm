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
4. Ask Codex to call `check_inbox`. Follow each event ID with `get_event`. Verify the conversion, call `acknowledge` with the alert ID and retire the finished plan through `close_event`.

The same warning fires when the discovery comes first. For an automated version using two MCP clients with no paid model calls, run `uv run pytest -q tests/test_mcp.py`.

## Coordination protocol

| Tool | What the agent does |
| --- | --- |
| `get_briefing` | Search shared memory by optional literal `query`. Page with `before` and `limit` up to 40. Use `include_closed` to see retired events. |
| `announce_intent` | Publish a plan with `topic`, `body`, optional `unit` and `evidence`. Another agent planning work on the same topic triggers a warning for both. |
| `publish_discovery` | Publish a fact with the same fields. An optional unit describes a producer. |
| `link_topics` | Declare that `upstream` feeds `topic` without conversion. Include `body` and optional `evidence`. |
| `get_event` | Read the cited `event` even after closure. |
| `check_inbox` | Return up to 20 unread alerts, optionally waiting up to 30 seconds using `wait_seconds`. |
| `acknowledge` | Mark an `alert` for the current identity handled. |
| `close_event` | Retire an owned `event` and invalidate alerts that used it. Publish a replacement to revise it. |

Every tool response includes the caller's unread inbox. Hosts supporting [MCP resource subscriptions](https://modelcontextprotocol.io/specification/2025-06-18/server/resources) can subscribe to `svvarm://local/inbox`. The server checks for changes every 250 ms while subscribed. A notification tells the host to reread the resource. Hosts decide when to surface changes. Agents without subscriptions should check at milestones. An idle model may need another turn to react.

Each MCP process has a fixed agent name. SQLite serializes writes and commits each event with its alerts. Repeating an identical active event reuses its ID. Topics are case-insensitive exact keys. Discovery routing follows unchanged links upstream, guards against cycles and cites a path. When both sides give units, matching strings suppress a warning and different strings trigger one. Use consistent case and spelling. General discoveries from peers route by topic. Monitor citations before acting. No automatic code changes, task cancellation, agent spawning or semantic matching of unrelated topics occurs.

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
