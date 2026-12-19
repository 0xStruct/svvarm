# Phase 8.2 · Batched Snap decisions and evidence

## Trial design

The primary trial sent 37 candidate views in nine requests to `subq-snap-1.3`. Eight requests each contained four candidate plans from one generated print project. A separate request contained five restricted archive views from different projects. It included each archive's named upstream lead and withheld the older source reports. The full versions of those five views went in other requests, so the restricted batch could not see their answers through shared request state. The fixture labels stayed in the local scorer.

Every candidate received three named questions against the same view. The yes/no question asked whether to request deeper review when the unit contract was unresolved and a concrete upstream lead was visible. The three-way choice classified the view as compatible, conflicting, or insufficient evidence. The evidence choice asked for the ID of the active report establishing the source unit, with `none` available for an incomplete chain. The baseline evidence selector followed the existing local unit-contract rules. [Snap Decisions API](https://docs.subq.ai/endpoints/decisions-api)

A complete conflict can support a local warning without deeper review. An incomplete view can justify deeper review when a named lead is available. For the exploratory comparison, a probability of at least 0.5 means yes. An insufficient-evidence choice maps to escalation on its own in one row and requires the local named-lead check in another. Phase 8.3 covers threshold calibration.

## Primary results

| Escalation method | Correct escalations out of 5 | False escalations out of 32 | Missed escalations |
| --- | ---: | ---: | ---: |
| Yes/no at 0.5 | 0 | 3 | 5 |
| Three-way choice, escalate on insufficient evidence | 0 | 3 | 5 |
| Three-way choice plus local named-lead check | 0 | 0 | 5 |

The yes/no and plain choice produced the same escalation decision on all 37 views. The choice correctly classified all 20 conflicting views and all nine compatible views, plus three of eight insufficient-evidence views. Those three had no named upstream source. The local named-lead check removed those false escalations. Both model questions treated the five restricted views with a named lead as resolved.

| Evidence selection | Exact source ID | Correct abstention | Total correct |
| --- | ---: | ---: | ---: |
| Snap choice | 29 / 29 | 4 / 8 | 33 / 37 |
| Local unit-contract rules | 24 / 29 | 8 / 8 | 32 / 37 |

Snap found all five sources recorded through archival prose. On four incomplete views, it picked an active report from an unrelated calibration. The scope check rejects those four selections. Returning one valid source ID still leaves the dependency chain, current ownership, and alert delivery to local checks. This benchmark records proposed choices and emits no alerts. The primary comparison used 16,884 reported input tokens across 111 questions. [Per-candidate answers, probabilities, request hashes, and scores](../results/snap-batch-trials.json)

## Scoped follow-up

The follow-up repeated the five restricted views after the primary result. It removed the unrelated calibration reports from the candidate views and evidence options. Candidate IDs, question wording, labels, and the relative order of surviving options stayed the same. Both questions then identified all five cases for deeper review, and evidence selection abstained on all five. This targeted rerun used 1,777 reported input tokens. It shows how scope filtering changed these five decisions. Compatible and conflicting controls were outside that follow-up batch, so its false-escalation rate remains unmeasured.

## Privacy and reproduction

Live requests accept a fixed fixture batch identifier and a credential. The client regenerates reports and questions internally, sets `store: false`, and uses the existing bounded transport and response validation. Tests reject evidence IDs from another candidate and verify that a marker in private-format memory and a session-shaped file stays out of both Snap and Savant payloads. Actual session data stays local. [Snap client boundary](snap-fixture.md)

```sh
uv run svvarm evaluate-snap --output .local/snap-batches-offline.json
uv run svvarm evaluate-snap --live --output .local/snap-batches.json
uv run svvarm evaluate-snap --batches limited-archives-scoped --live --output .local/snap-scope-check.json
uv run pytest -q tests/test_snap.py tests/test_snap_benchmark.py
```

Live runs need `SUBQ_API_KEY` or a private credential file passed with `--env-file`. The saved reference includes both trials and keeps their scores separate.
