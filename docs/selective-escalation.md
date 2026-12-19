# Phase 7.5 · Local follow-up and selective review

## Local review

`svvarm review-intent` opens one SQLite snapshot for an owned, active intent. It ranks active reports by BM25, checks the top 24 for a unit contract, then follows up to eight declared upstream links against the complete scoped local snapshot. The source and each link become citations. A superseded source is excluded. If sources disagree, links branch, or there is a cycle, the review marks the contract for local inspection. The command returns a result and creates no alerts.

An active intent that consumes a declared unit is eligible for deeper review when a current link points upstream and no structured source establishes the unit. A missing source records the unresolved topic and the links already found. The live experiment passes this signal to a separate fixture-only runner. A real project gets a local review disposition from the same signal. This implementation covers structured unit contracts. Broader semantic conflicts remain a separate task.

The synthetic provider entry point accepts a fixed seed and regenerates the project in memory. It takes no project database, transcript, record text or export path as a source. It sends at most one full-history request per selected project, with a 60,000 estimated request-plus-output token cap and a 150-second timeout. Provider failure leaves the local findings available. The benchmark checks returned plan ownership, current citation IDs, action length, uncertainty and duplicate alerts against the synthetic snapshot. Reference answers are used separately to grade whether the complete evidence supports each alert.

## Matched trial

Eight synthetic print projects provided 32 active plans and 20 labeled conflicts. Each project included a directly evidenced mismatch, a mismatch across structured links and a compatible plan with a withdrawn earlier unit. The fourth plan exercised the archive. Three projects had archival conflicts with a live link to untyped history, one had a similarly linked but compatible case, one had a conflict whose links existed only in prose, and three had incomplete information. Future reports were excluded. Every hosted call used Savant 1.4, the same prompt, low reasoning effort and an output schema bounded to the pending plans under review. The selective workflow retained the local results and sent only its eligible plans with the full report history. The always-full reference submitted every project's history and all its plans to Savant and used the model's results.

| Workflow | Supported alerts out of 20 | False alerts per 32 plans | Savant calls | Total provider tokens | Median time per hosted call |
| --- | ---: | ---: | ---: | ---: | ---: |
| Local BM25 | 16 | 0 | 0 | 0 | — |
| BM25 plus local follow-up | 16 | 0 | 0 | 0 | — |
| Local follow-up plus selective Savant | 19 | 0 | 4 | 69,072 | 15.5 s |
| Savant full context on every project | 15 | 0 | 8 | 141,800 | 28.0 s |

Selective review escalated four of 32 plans across four of eight projects and used 51.3% fewer provider tokens than always-full review. Savant found all three selected archival conflicts and abstained on the compatible case. The one missed conflict had no declared link. The always-full run found that case, but omitted five of the structured conflicts that the local rule found. These results combine a deterministic local baseline and different hosted workloads. They measure the two workflows on this fixture, with per-call times observed under up to four concurrent jobs.

BM25 returned enough evidence for every structured conflict in the matched trial, so follow-up alone added no routes there. A separate local regression placed more than 24 competing reports ahead of a real chain. The follow-up recovered the missing link and current source, then withheld the warning when the source was retired. That test also covers cycle detection. The archived prose-only case in the live trial shows the remaining cost of requiring an explicit link before making a hosted request.

## Privacy and verification

A regression test put a unique marker in a local SQLite project, its active intent and a dangling link. It ran the local CLI with a provider credential present and captured the HTTP transport during the synthetic comparison. The local command made zero provider requests. The synthetic requests and result excluded the marker and database path. The benchmark CLI rejected a project database argument. The test also confirms that the local row still exists. Existing MCP clients may pass their tool output to their own models. The new project review runs through the local CLI.

## Reproduce

```sh
uv run svvarm review-intent --db .svvarm/memory.sqlite --agent codex --intent 42
uv run svvarm evaluate-escalation --output .local/escalation-offline
uv run svvarm evaluate-escalation --live --output .local/escalation-live
uv run pytest -q tests/test_escalation.py
```

Replace the database, agent and intent with the local values. The live command needs `SUBQ_API_KEY` or a private credential file supplied with `--env-file`. The saved result has the selected plans, request hashes, raw responses, scores and reported usage for each seed. [Per-project trial data](../results/escalation-trials.json)
