# Phase 8.5 · Snap stays benchmark-only

**Decision.** Keep Snap in the explicit synthetic benchmark commands. Svvarm’s MCP coordination, inboxes, and local review continue to use the local evidence workflow. Hosted Snap and Savant requests use generated fixtures, and actual session data and project memory stay local.

At the same 20-candidate Savant budget, the Snap gate recovered 18 of 32 supported alerts and the rule gate recovered 11. Both produced zero false alerts on the held-out split. The Snap arm used 41,032 provider-reported tokens across both APIs and took 35.855 seconds end to end. The rule arm used 6,877 Savant tokens and took 17.232 seconds. Billed cost remains unmeasured. The coverage gain warrants keeping the benchmark available, and the current evidence leaves the cost-or-latency criterion for rollout unmet. [Held-out comparison](snap-held-out.md)

Revisit the decision after a fresh held-out comparison against the rule gate preserves supported routes at the agreed false-alert rate and demonstrates lower combined provider cost or end-to-end latency. Freeze the policy and budgets on development fixtures before evaluating a new held-out cohort.

## Request budgets

These limits apply to `evaluate-held-out --live`. The runner checks the frozen policy digest and all eight reserved fixture digests before sending requests. [Frozen policy](../results/snap-frozen-policy.json)

| Budget | Limit |
| --- | --- |
| Fixture scope | Eight reserved synthetic projects, ten candidates per project. Snap receives only scoped views and sends them with `store: false`. |
| Snap decisions | One logical batch of 30 questions per project and option order. The command runs the standard and reversed option orders, for 16 logical Snap batches across both. |
| Escalation | A yes/no score of at least 0.95 on a locally eligible candidate. Each gated arm can select at most 25% of the full cohort, or 20 of 80 candidates. Savant receives only the selected full histories in each gated arm. The always-full comparison reviews all 80. |
| Shadow warnings | The separate 0.95 threshold requires an in-scope active evidence ID. Calibration allowed at most four false shadow warnings in 80 candidates. Shadow warnings are scored separately from the workflow’s supported routes. |
| Snap transport | Eight seconds per attempt and a 64 KiB response cap. Eligible HTTP 429 and 5xx responses can receive one retry with a delay of at most three seconds. The two option orders allow at most 32 Snap HTTP attempts in total. |
| Savant transport | One batch per project with selected histories, a 100-second timeout, and a requested `max_tokens` of 12,000 per batch. The runner makes one attempt per batch. The saved comparison used 27 Savant batches across all review arms, including the option-order repeat. |
| Concurrency | Up to four project requests in flight per arm. Within each Snap-gated arm, Snap triage completes before Savant review starts. |

## Local fallback and data boundary

- If a Snap batch fails validation or the provider request fails, that project keeps its local dispositions and its candidates become ineligible for Savant in that arm. The candidates still count toward the full-cohort budget. Successful projects can continue through the frozen gate.
- If a Savant batch fails, that project keeps its local dispositions. The local contract trace preserves warnings and clears supported by scoped evidence and abstains where the evidence is incomplete. A provider batch failure is recorded as a normalized error. The command saves the comparison, then exits with status 1.
- The live command builds inputs from the reserved fixture IDs. Snap gets scoped synthetic views and Savant gets synthetic report histories. The transport tests place a private-shaped SQLite event and session file alongside the run and verify that outbound payloads exclude both paths and the private marker. [Fallback and isolation tests](../tests/test_held_out_benchmark.py) · [Fixture client](snap-fixture.md)

## Reproduce

Replay the committed comparison and run failure and privacy tests offline from the repository root. This requires no provider credential.

```sh
uv run pytest -q tests/test_held_out_benchmark.py tests/test_snap.py tests/test_snap_calibration.py
```

For a new live run on the same reserved fixtures, set `SUBQ_API_KEY` in the environment or pass a private credential file via `--env-file`. Choose a new local output path. The command runs all four arms and repeats the Snap arm with reversed choice options. Compare its timings, tokens, outcomes and normalized failures with the saved artifact. [Saved synthetic results](../results/snap-held-out-trials.json)

```sh
uv run svvarm evaluate-held-out --live --output .local/snap-held-out-rerun.json
```
