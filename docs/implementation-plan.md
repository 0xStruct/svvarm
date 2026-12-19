# Svvarm implementation plan

The v0.1 baseline is commit `0742679`. The next release should help an agent recover the right evidence with fewer repeated tokens, even after a restart. A separate experiment will test whether Savant can find dependencies that the agents never declared.

## Implementation model

Use **GPT-6.3 Astra in Codex with high reasoning** as the default implementer. I would keep one model responsible for changes that span SQLite, MCP delivery and evaluation. Use **GPT-6.2 Sol with medium reasoning** for scoped tasks with clear expected outputs, such as fixtures, UI components and documentation. The phase recommendations below are engineering choices, not results of a model comparison.

Use **Savant 1.4** as the long-context reviewer being evaluated on synthetic material. Keep the benchmark answer key and scoring logic outside its prompts. Keep actual sessions, local memory and project evidence on the machine. Never submit those inputs to the hosted reviewer.

## Starting evidence

- In the [saved full review](../results/live-6000-37-full.json), Savant identified 12 of 12 mismatches using 106,666 input tokens. [Following channel identifiers](../results/live-6000-37-trace.json) matched it with 1,440 input tokens. Local rules also found all 12 with structured fields. Retain this fixture as a regression test.
- In a local replay across the 12 recipients, the median estimated cost of an inbox read plus three event reads was 717 tokens. Combining the alert and three records in one serialized object measured 400. These are content estimates using cl100k_base, excluding host overhead.
- The v0.1 server repeats unread alerts on each tool response. There are no measured results yet for native compaction frequency, recovery quality or mistakes prevented.

The targets below are proposed acceptance criteria. Record actual measurements alongside them.

## Phase 1 — Measure and reduce repeated context

**Model** · GPT-6.3 Astra, high. **Complete.** Implemented in [server.py](../svvarm/server.py), [memory.py](../svvarm/memory.py) and [the MCP tests](../tests/test_mcp.py).

- [x] **1.1** Add a repeatable offline measurement command for the 12 seed-37 recipients. Measure inbox reads, three evidence lookups, default briefing and repeated calls. Record tokenizer, serialization, tool count, median and p95. Separate payload estimates from host-reported token counts.
- [x] **1.2** Add a bundled alert read that verifies the recipient and returns the alert with ordered evidence in one database snapshot. Support a size limit and explicit continuation for long evidence.
- [x] **1.3** Add opt-in incremental delivery. Track a per-agent change cursor covering new, acknowledged and invalidated alerts. Keep delivery separate from acknowledgement. A retry with the same cursor must be safe. Preserve existing clients during rollout.
- [x] **1.4** Test restart, duplicate delivery, concurrent updates and an alert closing during pagination. Keep the existing resource subscription and polling paths working.

**Exit check** · All 12 correct alerts still reach their recipients with complete citations. Target at least 30% lower median payload for the same evidence. An unchanged incremental read repeats no alert bodies.

**Measured result** · [Seed-37 offline replay](../results/context-6000-37.json) verified 12/12 routes with identical ordered evidence. Median estimated response tokens fell from 717 to 407 (43.24%) for a complete review and from 303 to 88.5 for three unchanged polls. Incremental reads carried no unchanged alert bodies. See [usage and limitations](../README.md#measure-the-context-cost).

## Phase 2 — Make memory and intent durable

**Model** · GPT-6.3 Astra, high. **Complete.** See [structured memory and handoffs](../README.md#record-a-decision-and-explain-a-failure).

- [x] **2.1** Add versioned SQLite migrations. Test upgrades from a populated v0.1 database, a failed migration and a second run. Preserve event IDs, links, owners and acknowledgements.
- [x] **2.2** Extend intents with optional objective, affected resources, assumptions, dependencies and completion checks. Keep the existing topic and body sufficient for simple plans.
- [x] **2.3** Represent decisions, failed approaches, constraints and verified fixes with evidence, scope and a supersedes link. Retain the old record for audit. Exclude superseded claims from current advice.
- [x] **2.4** Add conflict tests for two agents touching the same resource, compatible work on the same topic, revised decisions and previously failed approaches whose assumptions have changed.

**Exit check** · In a two-client handoff, the second agent sees the current decision, why a previous fix failed and who owns the remaining work. Retiring an obsolete fact withdraws its warning.

**Verified result** · The [two-client MCP test](../tests/test_mcp.py) found the revised decision, failure reason, owner and pending check, then confirmed obsolete alerts disappeared. [Migration tests](../tests/test_migrations.py) exercised populated v0.1 and Phase 1 databases, repeat opens, rollback and retry. The [synthetic replay](../results/context-6000-37.json) retained 12/12 complete routes and a median of 407 bundled response tokens. Estimated tool definition size grew from 1,702 to 2,369 tokens under the same serialization.

## Phase 3 — Give each agent a focused briefing and recovery path

**Model** · GPT-6.3 Astra, high. Depends on Phase 2.

- [x] **3.1** Rank local evidence by active intent, explicit dependency, unresolved conflict and recency. Return the reason for each inclusion. Suppress unrelated activity and duplicated facts.
- [x] **3.2** Add a configurable briefing budget. Start with 800 estimated tokens and prioritize blockers, constraints and links to evidence. Report omitted items and support expansion by event ID.
- [x] **3.3** Add checkpoint and resume tools. Store objective, verified progress, open obligations, failed attempts and a change cursor. On resume, reconcile the checkpoint with decisions made while the agent was away.
- [x] **3.4** Exercise handoffs with two independent MCP clients. Restart one client, supersede an old decision and verify that the returning client receives the correction and a useful next step.

**Exit check** · A restarted agent recovers every required obligation in the seeded cases without replaying the transcript. Report briefing size, missed obligations, irrelevant inclusions and recovery calls. A restart is a proxy for lost context.

**First release candidate** · Ship Phases 1–3 as the local coordination upgrade if the regression checks pass. It remains usable without a provider key.

## Phase 4 — Test what large context adds

**Model** · GPT-6.3 Astra, high for design and scoring. GPT-6.2 Sol, medium for fixture variants. Can start after 1.1.

- [x] **4.1** Extend [synthetic.py](../svvarm/synthetic.py) with independent scenarios involving renamed components, interacting retry policies, gradual requirement drift and decisions revoked midway. Include compatible lookalikes and cases with insufficient evidence.
- [x] **4.2** Separate visible reports from hidden labels. Vary names and event order, remove shared ticket IDs where appropriate and reserve unseen seeds. Label affected agents, valid evidence sets, useful actions and the last point when intervention could help.
- [x] **4.3** Extend [benchmark.py](../svvarm/benchmark.py) to compare recent history, BM25, identifier tracing, iterative retrieval, hierarchical summaries and full context. Give each strategy the same visible history up to the decision point. Account for all retrieval and summarization calls.
- [x] **4.4** Run offline checks first. For live synthetic trials, pin the reviewer and prompt, record input hashes and compare paired runs across at least three seeds. Report precision, recall, false alerts per agent, evidence validity, latency and total tokens. Include failures and inspect suggested actions separately.

**Decision** · Identify which scenario families benefit from a full review at comparable false-alert rates. Keep the cheaper method wherever it ties. A tie or loss is a useful result.

## Phase 5 — Route and verify proactive interventions

**Model** · GPT-6.3 Astra, high for the router. GPT-6.2 Sol, medium for dashboard work. Depends on Phases 3 and 4.

- [x] **5.1** Route local findings immediately. In an isolated synthetic run, schedule asynchronous Savant reviews at milestones for the unresolved scenarios identified in Phase 4. Cap requests, tokens and elapsed time. Exercise timeout and offline fallback.
- [x] **5.2** Require recipient, active intent, cited event IDs, proposed action and uncertainty. Check citations against the reviewed snapshot. Recheck current ownership and event validity before delivery. Drop stale, duplicate and unsupported findings.
- [x] **5.3** Deliver urgent conflicts immediately and batch lower-priority discoveries. Let recipients mark alerts useful, irrelevant or resolved. Preserve the distinction between seeing an alert and resolving a problem.
- [x] **5.4** Extend the monitor with trigger, evidence, recipient, delivery time and outcome. Label local rules, synthetic live inference and saved replay distinctly. Test both desktop and mobile layouts.

**Exit check** · A late review cannot revive a withdrawn warning. A provider failure leaves local MCP coordination available. A private marker in a project database never appears in a provider request, log or benchmark export.

## Phase 6 — Measure compaction and task outcomes

**Model** · GPT-6.3 Astra, high for experiment design and review. GPT-6.2 Sol, medium for reports. Depends on Phase 3 for local trials and Phase 5 for the full comparison.

- [x] **6.1** Build a synthetic coding task with a known prior fix, an updated requirement and end-to-end tests. Replay equivalent workloads with independent agents, shared Markdown, retrieval, local Svvarm and synthetic Svvarm plus Savant.
- [x] **6.2** Hold the worker model, host, context budget, workload and stopping conditions fixed within each comparison. Collect worker input, coordinator tokens, tool calls, elapsed time, repeated work, completed requirements and passing tests.
- [x] **6.3** Track native compaction events only when the host exposes them. Separately inject controlled resets and measure forgotten constraints, time to resume and duplicate work. Report unavailable native counts as unknown.
- [x] **6.4** Compare paired runs and publish a reproducible report with per-run results. Distinguish an alert delivered, a plan changed and a failure actually avoided. Retest the packaged wheel and the two MCP launchers.

**Exit check** · Claim fewer compactions only if measured native counts fall at comparable task quality. Report improved recovery independently. Include combined worker and coordinator costs so a smaller worker prompt cannot hide a more expensive system.

## Results for phases 3–6

The [evaluation report](evaluation.md) contains the measured recovery, context comparison, intervention results, paired coding outcomes and reproduction commands. The local coordination upgrade is packaged and works without a provider key. Phase 4 ties are routed through BM25 in Phase 5. The Phase 6 measurements cover controlled resets. Native compactions were unavailable on the trial host.

## Phase 7 — Pilot with Codex and Antigravity

- [x] **7.1** Generate the Antigravity workspace configuration and verify both local launchers with `svvarm check`. A synthetic CLI trial confirmed that Antigravity read a Codex intent and published a decision whose alert and evidence Codex retrieved.
- [x] **7.2** Verify alert delivery during active work in Codex CLI, Antigravity CLI and the current Antigravity desktop app. The desktop app replaced the standalone IDE at the user’s request. All three hosts retrieved the revision on the next explicit check, before editing. [Trial report](active-alerts.md)
- [x] **7.3** Compare matched coding and recovery runs in Codex CLI and the current Antigravity app. Both workflows passed the checks. Desktop retries verified checkpoint recovery with a uniquely named server. Native compaction counts were unavailable. [Trial report](host-recovery.md)
- [x] **7.4** Compare full context with BM25 and iterative retrieval on synthetic conflicts whose early evidence becomes useful after later discoveries. The matched rerun found 13, 2 and 0 supported alerts out of 16, respectively. [Trial report](delayed-evidence.md)
- [x] **7.5** Follow declared unit contracts through local links and distinguish supported conflicts from missing evidence. Compare rule-gated Savant with local review and full review of every synthetic project. Exercise the provider boundary with a marker in private project memory. [Trial report](selective-escalation.md)
- [x] **7.6** Add the opt-in status-only review launcher for Codex and current Antigravity. Both hosts surfaced a warning, cleared it after revision, then reported an evidence gap after restart and recovered after a local database outage. The synthetic review subprocesses ran with provider egress disabled. [Host trial](review-checkpoint.md)
- [x] **7.7** Run matched three-window host workflows with delayed revisions, interleaved decisions and a controlled restart. Both hosts used every final decision and completed all tickets in both arms. Report resume time and native compaction coverage, and verify a fresh wheel installation. [Pilot report](long-host-pilot.md)

## Phase 8 — Evaluate SubQ Snap for synthetic review triage

Snap's Decisions API returns typed yes/no, choice and score judgments with probabilities. Evaluate it as a triage step on synthetic review candidates, with local evidence checks and Savant available for full review of selected synthetic histories. Actual sessions and project memory remain local. [SubQ Decisions API](https://docs.subq.ai/endpoints/decisions-api)

- [ ] **8.1** Add a fixture-only client for the pinned Snap model and `POST /v1/systemone`. Validate named response fields and option IDs, set `store: false`, and handle timeouts, malformed responses and rate limits. Capture requests to verify that a marker in a real-format local database stays out of both provider payloads. [Model IDs](https://docs.subq.ai/using-the-api/models/) · [Decisions request and response](https://docs.subq.ai/endpoints/decisions-api)
- [ ] **8.2** Define a batched decision for each generated candidate. Compare a yes/no escalate question and a choice among compatible, conflicting and insufficient evidence. Test whether a second choice over evidence IDs improves selection. Keep deterministic checks for current ownership, scope, evidence and deduplication.
- [ ] **8.3** Calibrate probability thresholds on development fixtures against an explicit false-alert and escalation budget. Include incomplete evidence, retired sources, plausible controls and ambiguous aliases. Freeze the thresholds before running held-out projects.
- [ ] **8.4** Compare local-only follow-up, rule-gated Savant, Snap-gated Savant and always-full Savant on matched held-out projects. Count missed supported routes, false alerts, abstentions, Savant calls, both providers' total tokens and end-to-end latency. Test the same workloads with shuffled option order and provider failures.
- [ ] **8.5** Enable Snap for synthetic trials only if it preserves supported routes at the agreed false-alert rate and reduces end-to-end cost or latency relative to the rules. Document request budgets, failure fallback and how to reproduce the result.

## Verification for each change

Run `uv run pytest -q` and `uv run ruff check svvarm tests`. For dashboard changes run `uv run python tests/browser.py` with the synthetic viewer on port 8732. Before release run `uv build --wheel` and test a fresh installation. Keep private data, secrets, generated host configs and local databases outside Git.
