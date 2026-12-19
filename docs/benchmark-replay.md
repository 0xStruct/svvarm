# Synthetic replay benchmark

A seeded generator creates 2,000 fictional three-agent chains for a print project. Each chain has a publisher, a forwarding link and a consumer. Each of the 6,000 reports comes from one of 100 simulated contributors. The last 24 reports are the pending plans, including 12 compatible controls. Channel names change at the forwarding step. The question is who needs a warning before implementing a plan.

All four calls use [subq-savant-1.4](https://docs.subq.ai/using-the-api/models/), high reasoning effort and identical instructions and output schema. Only the visible events change. Recent history takes a contiguous suffix. BM25 uses the last 24 plans as its query and ranks individual earlier reports once. Trace follows all visible ink and job identifiers from the pending plans recursively. The three limited methods have a 32,768-token transcript budget measured with cl100k_base. Provider input counts include framing and use the provider tokenizer.

## Saved live trial with seed 37

| Input | Reports | Provider input tokens | Complete chains with mismatches | Correct alerts | False alerts | Seconds |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| [Recent](../results/live-6000-37-recent.json) | 1,796 | 32,820 | 1 | 0/12 | 1 | 81.70 |
| [BM25](../results/live-6000-37-rag.json) | 1,813 | 32,700 | 3 | 2/12 | 1 | 26.62 |
| [Trace](../results/live-6000-37-trace.json) | 72 | 1,440 | 12 | 12/12 | 0 | 27.22 |
| [Full](../results/live-6000-37-full.json) | 6,000 | 106,666 | 12 | 12/12 | 0 | 46.75 |

An alert earns credit once for the exact recipient and all three visible event IDs. Wrong, duplicate and unsupported routes count as false positives. Recommendations require manual review. The first trace recommendation illustrates why direction matters when converting KiB into bytes. Model failures get no grade. Each result contains the SHA-256 of its canonical request, returned alerts, usage and verdicts.

The full review matched identifier tracing. The local rules also recovered 12/12 using the structured fields directly. This scenario favors explicit links. One trial cannot establish that long context is necessary, that free-form intent will be recognized or that alerts prevented actual mistakes. Execution times include provider latency and can vary.

## Reproduce

```sh
uv run svvarm benchmark
uv run svvarm replay --db .local/rules-demo.sqlite
uv run svvarm replay --savant --db .local/savant-demo.sqlite
```

The first command measures evidence coverage without inference. The tokenizer may download public vocabulary data on first use. Replay requires a new database. By default it runs the same local routing engine used for MCP. With `--savant` it validates the saved full review against the generated channels, recipient and units before delivering those alerts. To inspect one with MCP, use agent `Gemini-19` and the replay database. The local rule timing measures one batched transaction, excluding model calls and MCP transport.

For a new live review, set `SUBQ_API_KEY` in the environment or a private `.env` file. Use `--env-file` for another location. The `--live` command sends generated reports to SubQ and may incur provider charges.

```sh
uv run svvarm benchmark --live --seed 37 --size 6000 --methods recent rag trace full
```

Seeds 37, 91 and 156 and sizes 300, 6000 and 19998 are supported. New reviews go to `.local/runs`. Use a different `--output` directory to preserve repeated trials. The bundled dashboard uses the fixed reference run in `results/`.

Phase 7.4 uses four-report chains whose early evidence becomes relevant late in a synthetic project. Run `uv run svvarm semantic-benchmark --suite delayed` to compare evidence coverage offline. [Live comparison and reproduction commands](delayed-evidence.md)

For an active intent with a declared unit, run `uv run svvarm review-intent --db .svvarm/memory.sqlite --agent codex` to check the most recent owned plan locally. Supply `--intent` to select a specific plan. The result shows the BM25 findings, the linked source or missing evidence, and a local disposition. Use `uv run svvarm evaluate-escalation` for the separate synthetic comparison. [Local follow-up and selective Savant trial](selective-escalation.md)

To check from Codex or the current Antigravity app, use `svvarm init --review-checkpoint` for new configs or `svvarm config --review-checkpoint` for existing workspaces. The review launcher exposes `review_checkpoint`, which returns only a status and an intent ID. Read the underlying evidence locally with `review-intent`. [Setup and host results](review-checkpoint.md)

Run `uv run svvarm snap-fixture` to inspect a generated SubQ Snap Decisions request offline. The explicit `--live` option sends the generated fixture only. [Snap client and verification](snap-fixture.md)

Run `uv run svvarm evaluate-snap` to prepare the batch benchmark offline. The benchmark compares yes/no escalation, three-way classification, and evidence ID selection on the same synthetic candidate views. [Batch results and reproduction commands](snap-batch.md)

`svvarm calibrate-snap` collects decisions on fixed synthetic development projects and freezes an operating policy from saved results. [Frozen thresholds, budgets and reserved split](snap-calibration.md)

`svvarm evaluate-held-out --live --output .local/snap-held-out.json` compares four review workflows on the reserved synthetic projects using that frozen policy. [Held-out results, option-order check and failure tests](snap-held-out.md)
