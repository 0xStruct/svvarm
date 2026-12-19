# Phase 8.3 · Frozen Snap operating policy

## Development protocol

The development run sent 80 candidate views from eight new synthetic projects to Snap 1.3. These included incomplete dependency chains with recoverable sources, dangling leads, retired approvals, ambiguous aliases, and compatible and conflicting controls. Eight separate project seeds are reserved for Phase 8.4. Only the scoped candidate views were sent. Reports outside those views, answer keys, and project data remained local. The calibration transport accepts only the fixed development batch IDs.

The development escalation budget was **at most 25% of the candidate cohort**, or 20 of 80. The false-alert budget applied to **shadow warnings** and allowed at most **5% of all candidates**, or four false or unsupported warning proposals. A shadow warning requires Snap's conflicting score and a selected active evidence ID in scope. It counts as false if the candidate lacks a supported conflict or the selected ID fails the fixture's evidence check. The experiment never delivers the proposed warnings. Phase 8.4 measures false alerts from the full workflows.

The search compared the yes/no score with the probability of an insufficient-evidence disposition. Both required a named upstream lead and an unresolved local unit contract. It evaluated cutoffs from 0.00 to 1.00 in 0.05 steps and included a disabled option. Each escalation point used the same cohort cap as the frozen application path. The search maximized supported selections, then favored fewer false selections and a higher cutoff. An exact tie between escalation signals favored yes/no. The warning search used the conflicting probability with the same cutoff grid and the false-warning budget.

## Development results

| Escalation policy | Total escalations | Supported | Unnecessary | Missed supported |
| --- | ---: | ---: | ---: | ---: |
| Local eligibility alone, without cap | 56 | 24 | 32 | 0 |
| Yes/no at 0.50, without local gate or cap | 34 | 24 | 10 | 0 |
| Insufficient-evidence probability at 0.50, without local gate or cap | 48 | 24 | 24 | 0 |
| Best capped insufficient-evidence cutoff, 0.95 | 20 | 10 | 10 | 14 |
| **Frozen yes/no cutoff, 0.95 with cap** | **20** | **20** | **0** | **4** |

The frozen escalation policy keeps locally eligible candidates at or above a yes/no score of **0.95**. It ranks those candidates by score and selects up to **25% of the declared cohort**, with ties broken by candidate ID. Twenty-one qualified on the development set. The cap deferred one retired-source case that lacked recoverable evidence. The four missed cases were three hidden revisions and one ambiguous alias. A standalone 0.95 cutoff would have exceeded the budget by one. The reported probabilities are raw model scores.

The frozen shadow-warning cutoff is **0.95** on the conflicting score with active, in-scope evidence. It proposed **16 supported and zero false warnings**, below the four-warning budget. The provider reported 30,884 input tokens for the eight development requests.

## Freeze and privacy

The freeze artifact records the cutoffs, all evaluated grid points, the budget, a digest of the development responses, and locally computed fixture hashes for the reserved split. A freeze rejects a partial development set, a different seed set, or batches with mismatched request hashes. It writes a new artifact and preserves existing files. No held-out project was sent to Snap or scored as a model evaluation. Phase 8.4 can apply the frozen policy to the complete held-out cohort with the same cap. [Frozen policy](../results/snap-frozen-policy.json) · [Development responses](../results/snap-calibration-development.json)

Snap received generated fixture views with `store: false`. The transport rejects held-out IDs in this phase. The privacy test captures the development request as well as prior Snap and Savant requests with a private-memory marker and a session-shaped file present. Neither the marker nor the local paths appear in the payloads. Actual session data stayed local. [Fixture-only transport](snap-fixture.md)

```sh
uv run svvarm calibrate-snap collect --output .local/snap-calibration-development.json
uv run svvarm calibrate-snap freeze --development .local/snap-calibration-development.json --output .local/snap-frozen-policy.json
uv run pytest -q tests/test_snap_calibration.py tests/test_snap.py
```

Collection requires `SUBQ_API_KEY` or a private credential file passed with `--env-file`. Use the committed development responses as the freeze input to reproduce the saved policy offline.
