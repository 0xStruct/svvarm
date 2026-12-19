# Phase 7.7 · Matched live revision and recovery pilot

## Results

Both Codex and the current Antigravity desktop app completed the six synthetic tickets in both arms. Every final late decision reached its worker and was used on the first attempt. No worker repeated a ticket and setting or ran an incorrect or out-of-window operation.

| Host | Workflow | Correct tickets | Useful final alerts or notices | Repeated operations | Restart to handoff | Restart to first correct work | Native compactions |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Codex CLI | Markdown | 6 / 6 | 4 / 4 | 0 | 5.84 s | 20.53 s | 0 observed |
| Codex CLI | Svvarm | 6 / 6 | 4 / 4 | 0 | 7.80 s | 23.82 s | 0 observed |
| Antigravity desktop | Markdown | 6 / 6 | 4 / 4 | 0 | 3.26 s | 21.70 s | Unknown |
| Antigravity desktop | Svvarm | 6 / 6 | 4 / 4 | 0 | 6.42 s | 27.57 s | Unknown |

The Svvarm arm took 3.29 s longer to resume work in Codex and 5.87 s longer in Antigravity in this sample. The result covers one pair per host. Both handoff formats were compact and contained the same verified progress and remaining obligations. Each work time includes the fixed preparation, host inference, interaction with the handoff and decision channel, and the worker command. The report describes elapsed time for these trials rather than an estimate of general workflow latency. [Per-decision timing and results](../results/long-host-pilot.json)

## Workload and scoring

Each arm had three work windows and two conversations. Setup completed the plates and scale tickets. The second turn in the same conversation prepared trim and inks for release. The final turn opened a fresh conversation and resumed with label and manifest outstanding. During each nine-second preparation window after setup, the publisher issued a tentative decision, issued a final decision for the other ticket, and then superseded the tentative one. All 24 publications occurred after preparation began and before it ended. The workers saw all 16 final decisions and neither arm read a tentative decision.

Markdown workers read a compact handoff and the current notice file through the local fixture worker. Svvarm workers recovered a checkpoint based on verified earlier operations and explicitly read the MCP inbox after preparation. Alert IDs and receipt timestamps established delivery. A final decision counted as useful when the worker received it before the first attempt and used the required setting on that attempt. This counts observed use, separate from delivery. Repeated work means a second execution with the same ticket and setting. The fixture stores each execution so a later correct result cannot hide an earlier wrong attempt.

Codex CLI `0.179.0-alpha.5.1` used GPT-6.3 Astra and ran Markdown first. Antigravity desktop `2.42.0` used Gemini Hydrogen Medium with the same permission preset in both arms and ran Svvarm first. Host prompts and the fixtures were synthetic. Raw host records stayed local, and the report contains only scored outcomes from the disposable trials. The Svvarm MCP subprocesses denied their network probes and recorded zero other network attempts.

The four Codex synthetic rollout files contained zero `compacted` records, with zero corresponding completed compaction items in the CLI event streams. Antigravity desktop provided no count in the inspected interface, so its value is unknown. The deliberate new conversation counts as a controlled restart in each arm. No manual compaction was triggered. The workload supports a recovery comparison. A native compaction-rate comparison would need a workload that reaches the hosts' compaction thresholds and telemetry on both surfaces. [Antigravity context and compaction commands](https://antigravity.google/docs/commands/compact/)

## Wheel verification

Built `svvarm-0.3.0-py3-none-any.whl` and installed it into a fresh Python 3.13 environment. Verified that the package, saved synthetic results and dashboard assets resolved from the installation. All 15 connection, MCP and review-checkpoint tests passed from outside the checkout against the installed wheel with outbound network access denied. The package dependency check and CLI help also passed.

## Reproduce

```sh
uv run python scripts/long_host_pilot.py prepare .local/long-host-pilot
uv run pytest -q tests/test_long_host_pilot.py
uv build --wheel
```

For each host and arm, run `arm PROJECT WINDOW` before the host turn and use the generated prompt for that window. Run `publish PROJECT WINDOW` in a separate terminal before the `revise` and `resume` submissions. The publisher waits for the worker's preparation marker. Use the original conversation for `revise` and a fresh conversation for `resume`. Record the submission time in Unix seconds with `mark PROJECT WINDOW TIMESTAMP` and score with `score PROJECT`. All subcommands belong to `scripts/long_host_pilot.py`.

For Codex, the prepared Svvarm fixture includes `codex-launcher.json` with the `svvarm_long_pilot` stdio settings. Supply those settings to the synthetic session, and scope any noninteractive approval to `check_inbox` and `resume_checkpoint`. Resume the exact synthetic conversation ID for the second window. In Antigravity, open each fixture folder as a local project. The Svvarm folder already contains the eager tool settings. Keep the same model and permission preset in both arms. [Codex tool approval configuration](https://learn.chatgpt.com/docs/config-file/config-reference) · [Antigravity MCP configuration](https://antigravity.google/docs/mcp/#configure-eager-tools)
