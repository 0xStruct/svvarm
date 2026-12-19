# Phase 8.4 · Held-out Snap comparison

Snap-gated Savant recovered 18 of 32 supported alerts with a 20-candidate review budget. Rule-gated Savant recovered 11 at the same budget. Always-full Savant recovered 28. All four workflows produced zero false alerts on this split. Snap used more provider tokens and took longer than the rule gate in this run. Phase 8.5 closed with Snap benchmark-only. [Rollout decision and request budgets](snap-rollout.md)

## Method

All workflows used the same 80 candidates across eight reserved synthetic projects. The runner verified the [frozen policy](../results/snap-frozen-policy.json) and all eight saved fixture digests before inference. The policy kept the 0.95 yes/no threshold, the 25% escalation cap and the separate 0.95 shadow-warning threshold. The [development split and calibration artifact](snap-calibration.md) were unchanged.

- **Local-only** used Svvarm's contract trace on the scoped candidate view. It settled candidates with a visible typed source and identified candidates where a link was present and the source was missing.
- **Rule-gated Savant** sent the first 20 unresolved, eligible candidates in deterministic candidate-ID order. That tie-break put the 20 selections in three projects.
- **Snap-gated Savant** ranked the same eligible pool under the frozen policy. Snap received only scoped views. Savant received the full history of each selected candidate, grouped by project. The 20 Snap selections spanned all eight projects. Both gates retained the local dispositions for candidates outside their selections.
- **Always-full Savant** reviewed all 80 full candidate histories, grouped by project. Successful project responses were scored on Savant's admitted decisions. A failed project review used the local baseline.

A supported alert needed the correct conflict and citations for the exact active source and all required links. An admitted conflict lacking that support counted as a false alert. Missing or rejected decisions and explicit insufficient-evidence decisions counted as abstentions when the final workflow left the case unresolved. Admission checked the plan and recipient, unique citations, active evidence scope and the presence of links and a source for definite decisions. The synthetic fixture answers supplied the independent scoring reference.

## Results

| Workflow | Supported alerts / 32 | Missed | False alerts | Abstentions | Candidates sent to Savant | Calls Snap / Savant | Tokens Snap / Savant | Wall time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Local-only | 8 | 24 | 0 | 64 | 0 | 0 / 0 | 0 / 0 | 0.002 s |
| Rule-gated Savant | 11 | 21 | 0 | 59 | 20 | 0 / 3 | 0 / 6,877 | 17.232 s |
| Snap-gated Savant | 18 | 14 | 0 | 51 | 20 | 8 / 8 | 30,866 / 10,166 | 35.855 s |
| Always-full Savant | 28 | 4 | 0 | 31 | 80 | 0 / 8 | 0 / 27,445 | 60.462 s |
| Snap-gated Savant, reversed options | 21 | 11 | 0 | 47 | 20 | 8 / 8 | 30,866 / 10,030 | 35.026 s |

The four main workflows returned 8, 10, 11 and 21 supported clears in table order, with zero unsupported clears. Among the 24 candidates whose full history could resolve a missing source, the rule gate selected 8 and the Snap gate selected 20. That measure includes cases where full history supports clearing the conflict. Snap produced 16 supported shadow warnings with zero false shadow warnings. Shadow warnings were scored separately from routed alerts.

The standard Snap workflow used 41,032 total provider-reported tokens. It raised supported-alert recovery by seven over the rule gate, while the extra triage stage and broader project coverage took 18.623 seconds longer. Against always-full Savant, it used 13,587 more provider-reported tokens and took 24.607 seconds less, with ten fewer supported alerts. The wall times come from one run per workflow, measured end to end with at most four concurrent project requests. Provider-reported tokens describe usage. The run did not measure billed cost or latency distributions.

## Option order and failure handling

Reversing every Snap choice list preserved all 80 disposition choices, all 80 evidence choices and all 20 escalation selections. No yes/no score crossed the cutoff between runs. The reversed trial made fresh Savant calls over those same histories. Its 21 supported alerts and one rejected proposal, versus 18 and seven in the standard trial, show variation between the two sets of downstream Savant calls.

The live requests all completed. Separate transport tests injected Snap HTTP 429 with a long `Retry-After`, Savant HTTP 503 and Savant read timeouts. Each tested outage retained the local result of eight supported alerts, eight supported clears and 64 abstentions. The Snap outage triggered zero Savant requests. The error records contained normalized error codes.

Both providers received generated fixture data only. The held-out entry point accepts reserved project IDs and fixture candidate IDs, and Snap requests set `store: false`. The transport tests seeded a private-shaped SQLite event and session file, then checked that outbound requests excluded the marker and both local paths and that the local records stayed intact.

## Reproduce

```sh
uv run svvarm evaluate-held-out --live --output .local/snap-held-out-rerun.json
uv run pytest -q tests/test_held_out_benchmark.py
```

Set `SUBQ_API_KEY` in the environment or in `.env`, or supply a credential file with `--env-file`. The runner writes a new results file. The [saved synthetic run](../results/snap-held-out-trials.json) includes per-project decisions, request digests, proposal rejections, timings and token counts.
