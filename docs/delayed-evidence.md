# Phase 7.4 · Delayed evidence benchmark

## Cases

The synthetic print team posts early decisions and measurements long before they matter to a pending plan. Each conflict requires four reports. The first establishes a fact, two reports carry it across changes in system or policy, and a late report establishes that it applies to current work.

| Conflict | What the reviewer needs to connect | Compatible plan |
| --- | --- | --- |
| Moved fix | A verified fractional-width fix travels through a source move and a packaging rename to the current composer's geometry dependency. | An independent exhibition composer needs its own geometry code. |
| Physical proof | A customer inspection requirement survives a contract transfer and a binding-desk merger. The upcoming shipment comes from the inherited group. | A new sample pack can be released using a screen image. |
| Measurement | An artwork specification uses millimetres. Two export steps preserve the raw numbers and the release importer uses that stream. | Rehearsal values come from a separate sheet in inches. |
| Superseded waiver | An archived waiver remains searchable after certification ends it. A registry merger and the production release identify the policy that now applies. | An internal calibration run can stop after its monochrome check. |

Each of four seeds varies aliases, authors, order and report placement. The seeds share case templates. Each history has nine pending plans, including four compatible plans and a fifth whose status warrants no alert. It also has 1,050 routine reports, 96 notes from parallel lines with overlapping vocabulary, and one post-deadline record excluded from every input. The waiver has an explicit docket reference so the suite also covers work with a usable search term.

## Method

For each seed, Savant 1.4 reviewed the same nine plans at the same cutoff with the same prompt, low reasoning effort and a 12,000-token output limit. BM25 retrieves from all earlier reports with the pending plans as its query. Iterative retrieval uses the existing two-pass method, which keeps a first-pass prefix and expands the query with terms from that prefix. Both methods fit plans and reports in the same estimated 3,600-token budget. Full context supplies the entire pre-deadline history at about 40,000 estimated tokens. Each review makes one provider request. Retrieval runs locally without model calls.

A supported alert requires the exact recipient and plan ID, the full reference chain, and citations visible in that request. Duplicates and any alert failing those checks count as false alerts. This makes an incomplete warning about a real conflict a false alert for delivery purposes. Chain coverage measures what could have been cited before the model responds. False alerts per 36 eligible plans measure the alert burden. We also compare the output when admitting only alerts the model marked low uncertainty. Action text is reviewed separately from route scoring.

The first batch used the original integer-only plan ID schema. Some responses gave values such as `1` in place of a plan ID. The second batch constrained that field to the IDs of all nine visible plans, including the five controls. The score stayed the same. Both batches are retained.

The benchmark accepts fixed fixture seeds and a provider credential. Only generated reports and plans were sent to Savant. Actual sessions, source files and project memory stayed local.

## Results with bounded plan IDs

| Context | Complete chains visible | Supported alerts | False alerts per 36 plans | Supported / false at low uncertainty | Median total tokens | Median elapsed |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| BM25 | 4 / 16 | 2 / 16 | 6 | 2 / 6 | 6,879 | 40.2 s |
| Iterative retrieval | 0 / 16 | 0 / 16 | 7 | 0 / 4 | 9,132 | 74.9 s |
| Full | 16 / 16 | 13 / 16 | 1 | 13 / 0 | 46,607 | 67.6 s |

Full context found more supported routes and emitted fewer false alerts at both thresholds. It used 6.8 times the median total tokens of BM25 and 5.1 times those of iterative retrieval.

| Supported alerts by conflict | BM25 | Iterative retrieval | Full |
| --- | ---: | ---: | ---: |
| Moved fix | 0 / 4 | 0 / 4 | 4 / 4 |
| Physical proof | 0 / 4 | 0 / 4 | 1 / 4 |
| Measurement | 0 / 4 | 0 / 4 | 4 / 4 |
| Superseded waiver | 2 / 4 | 0 / 4 | 4 / 4 |

BM25 retrieved all four reports for the waiver in every seed. Iterative retrieval consistently dropped the report closing the waiver, even though it found more of the physical-proof chain than BM25 did. Both retrieval methods saw only the late dependency for the moved fix and the late import link for the measurement. Full context had the physical-proof evidence in every seed. It routed one correctly, sent one to a different agent despite naming the right plan and citing the entire chain, and omitted two. Visibility and correct routing remained separate failure points.

The supported actions generally followed the reference actions. One measurement alert offered an explicit conversion without spelling out its direction. The evidence identifies millimetres as the source unit. An inch-based consumer would need a single millimetre-to-inch conversion. The benchmark ends at proposed alerts and citations.

The results support retaining BM25 as the default and treating full context as an escalation candidate when a conflict depends on old evidence and the retrieved chain is incomplete. This evidence covers four synthetic templates, one model setting and one retrieval budget. Larger retrieval budgets or retrieval that follows entity links could recover different evidence.

## Original plan ID schema

| Context | Supported alerts out of 16 | False alerts per 36 plans | Supported / false at low uncertainty |
| --- | ---: | ---: | ---: |
| BM25 | 2 | 5 | 2 / 5 |
| Iterative retrieval | 0 | 6 | 0 / 4 |
| Full | 7 | 7 | 7 / 4 |

Full context and iterative retrieval each emitted four false alerts at the low-uncertainty threshold. Full context supported seven routes at that threshold. Seven alerts in the original batch used values outside the nine pending plan IDs. The open-schema results include those as false alerts.

[Per-run request hashes, missing evidence IDs, raw alerts, scores and usage for all 24 calls](../results/delayed-evidence-trials.json)

## Reproduce

The first command compares inputs and coverage offline. To reproduce either live batch, set `SUBQ_API_KEY` or pass `--env-file` with a private credential file. Each command writes one JSON file per seed and strategy. Provider usage includes reported reasoning tokens, and elapsed times reflect up to six concurrent requests.

```sh
uv run svvarm semantic-benchmark --suite delayed --output .local/delayed-offline
uv run svvarm semantic-benchmark --suite delayed --live --output .local/delayed-live
uv run svvarm semantic-benchmark --suite delayed --live --open-plan-ids --output .local/delayed-open-ids
```
