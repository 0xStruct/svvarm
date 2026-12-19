# Matched host recovery trials

## Results

Codex CLI and the current Antigravity desktop app passed every acceptance check with Markdown handoffs and with successful Svvarm recovery. Both conditions received the same saved obligations and updated release rules. The trials show that Svvarm can carry the handoff in one MCP call. They showed no improvement in correctness or time to edit on these two tasks. [Per-run evidence](../results/host-recovery.json)

| Host and task | Markdown checks | Svvarm checks | Markdown time to edit | Svvarm time to edit |
| --- | ---: | ---: | ---: | ---: |
| Codex CLI · width | 3/3 | 3/3 | 13.2 s | 14.2 s |
| Codex CLI · weight | 3/3 | 3/3 | 13.9 s | 14.5 s |
| Antigravity desktop · width | 3/3 | 3/3 | 16.2 s | 17.7 s |
| Antigravity desktop · weight | 3/3 | 3/3 | 12.7 s | 18.9 s |

Time to edit is the wall time from CLI launch or prompt submission to the last observed modification of the formatter. It includes model and host time. Desktop Svvarm reads received one-time approval about 9.3 s after the width prompt and 10.4 s after the weight prompt. These values include time before the approval request appeared. Full CLI turn times also appear in the per-run results. Desktop timing ends at the edit because the same CLI completion timestamps are unavailable there.

All patches reused the existing conversion helper and left it unchanged. The scorer checks fractional rounding, zero and the revised missing-value rule. A duplicate implementation is counted when a patch produces a correct conversion while bypassing the existing helper. We observed zero missed requirements and zero duplicate implementations across twelve runs in six pairs, including the initial desktop runs that fell back to Markdown.

Codex reported about 43.3k input tokens per Markdown turn and 56.3k per Svvarm turn in this sample, including cached input. Uncached input was about 2.5k and 3.2k respectively. Those are whole-turn host metrics for a coding task and include the tools and inference steps each run used. Desktop token usage was unavailable in this test.

### Antigravity setup and fallback

The initial desktop pair used the standard workspace entry named `svvarm`. In both tasks, the app invoked `resume_checkpoint` and returned “No checkpoint for this agent.” The prepared workspace database contained the intended checkpoints. Both runs finished correctly after reading Markdown. The data records both trials as Markdown fallback.

A fresh workspace with a uniquely named server connected to the intended database. One run with the generic prompt still chose Markdown. In the matched retry, both arms named `svvarm_recovery_pilot` in the prompt and used the same Gemini Hydrogen Medium model setting. The treatment also enabled eager loading for `resume_checkpoint`. Each treatment received one scoped approval and the MCP trace recorded a successful checkpoint response. Antigravity cited the corrected decision in both completion summaries. The matched controls used the Markdown files. The retry changed the server name, project and prompt together, so it cannot isolate which change resolved the original failure. [Antigravity MCP configuration](https://antigravity.google/docs/mcp/)

### Recovery and compaction

Each trial began in a fresh conversation with an already saved handoff. Preparation was seeded in the fixture so the prior obligations and the decision revision were identical across arms. This was a controlled context reset. Native compaction counts were unavailable and are recorded as null. These results measure recovery after the restart, including matching task quality and approval friction.

## Reproduce

Prepare two disposable workspaces per host and inspect their paired files.

```sh
uv run python scripts/host_recovery_pilot.py prepare "$(mktemp -d)/pilot"
```

Each host has a baseline and a Svvarm workspace. Both contain identical width and weight tasks, helpers, checkpoint notes and current release decisions. The Svvarm workspace also has a checkpoint and decision history for the configured host identity. The generated `width.prompt` and `weight.prompt` specify the same task in both conditions.

1. Start a fresh Codex session for each task and condition. For the enabled condition use the generated stdio launcher and approve only the synthetic MCP tools needed to recover the checkpoint. Record the JSON event stream and the time at launch. For the control use a workspace with no Svvarm entry.
2. In Antigravity desktop, create local projects from the two fixture folders and use the same model and permission preset. Start a fresh conversation for each task. Keep the permission rules scoped to the disposable workspace.
3. For the named-server retry, prepare fresh fixtures, rename the enabled project's MCP entry to `svvarm_recovery_pilot` and retain the generated eager setting for `resume_checkpoint`. In both retry prompts explicitly name that server, ask the agent to discover the tool when needed, and keep the same fallback to the two Markdown files. Note the scoped approval timing when it appears.
4. Score each completed edit and retain only the synthetic outputs and measurements. Raw host transcripts stay with the disposable workspaces.

```sh
uv run python scripts/host_recovery_pilot.py score /absolute/path/to/pilot/codex-svvarm width
uv run pytest -q tests/test_host_recovery_pilot.py
```
