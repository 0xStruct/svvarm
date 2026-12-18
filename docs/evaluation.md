# Svvarm phases 3–6 evaluation

The committed trials use synthetic print projects. Model requests contained generated fixtures. Each phase can be exercised with the packaged CLI and the results below retain per-run records.

## Restart recovery

Two independent MCP clients shared a temporary SQLite file. Codex saved a formatter intent with two obligations and a failed attempt. After it disconnected, Claude replaced a decision. A new Codex process recovered both obligations, found the current decision and got a next step in one call.

| Metric | Observed |
| --- | ---: |
| Focused briefing size | 557 UTF-8 bytes |
| Missed obligations | 0 of 2 |
| Irrelevant inclusions | 0 |
| Recovery calls | 1 |

The stdio test client did not expose the cached tokenizer directory to the subprocess, so Svvarm used a conservative byte budget. The same interface uses cl100k_base where the public vocabulary is already cached. This is a client restart test. [Recovery result](../results/recovery-handoff.json) · [MCP integration test](../tests/test_mcp.py).

## Context comparison

Four seeded conflict types cover a renamed component, interacting retries, offline requirement drift and a revoked approval. Four compatible plans and one incomplete plan appear among the nine candidates in each seed. The reports vary in order, contributor, component names and surrounding activity. Seeds 203, 419 and 731 were held out from development seed 37. Each strategy starts from the same pre-deadline history, including all nine plans. One record after the decision point checks for accidental future context.

| Strategy | Correct routes | False alerts | Precision | Valid citation IDs | Median total tokens | Median elapsed |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Recent | 0 / 12 | 12 | 0% | 0.0% | 10,091 | 58.6 s |
| BM25 | 12 / 12 | 2 | 85.7% | 100.0% | 7,877 | 45.2 s |
| Identifier tracing | 0 / 12 | 12 | 0% | 66.7% | 3,301 | 27.4 s |
| Iterative retrieval | 3 / 12 | 12 | 20.0% | 73.3% | 9,105 | 55.4 s |
| Hierarchical summaries | 7 / 12 | 9 | 43.8% | 75.0% | 8,613 | 46.0 s |
| Full | 12 / 12 | 2 | 85.7% | 100.0% | 44,385 | 51.4 s |

False alerts per eligible agent are the false-alert counts divided by 27. A correct route requires the affected agent, intent and an accepted set of citations from that request. Each run records evidence coverage separately from answer accuracy. The aliases deliberately lack an explicit identifier mapping in the plans. The original identifier-rich fixture remains a positive control for tracing. Hierarchical summaries are extractive. Iterative retrieval reranks with query expansion. Retrieval and summarization steps are local and have zero provider tokens. Each strategy sends one request to Savant 1.4 per seed with the same instructions. Limited views have a 3,600 estimated transcript-token budget. Full views contain about 40,000 transcript tokens. Latency includes retrieval and the provider call while up to six requests are in flight.

BM25 tied full context across all four families and used 82% fewer median total tokens. The milestone runner defaults to BM25 on this fixture. These trials show no family where full context improves route recall at a comparable false-alert rate. The short-window and identifier-only runs sometimes cited IDs absent from their requests. An initial batch capped at 2,300 output tokens mostly returned incomplete or unparseable outputs. Those attempts are retained in the raw results. The table uses the paired 12,000-output-token runs across all strategies. [Per-run inputs by hash, output, usage, failures and scores](../results/semantic-trials.json).

I inspected accepted actions independently from route scoring. Most correctly suggested reusing the moved fix, testing without a network, using the original submission key or running the colour suite. Some accepted routes still contained weak advice. In seed 203 the full-context retry response proposed treating a lost acknowledgement as acceptance. The record establishes that submission *can* have succeeded. A safe action is to verify delivery or retry idempotently with the same original key. In seed 419 a proof warning called for the asset to be unavailable, while the requirement calls for local asset availability with networking disabled. An evidence-valid route is insufficient to verify the proposed change.

## Milestone intervention

The saved BM25 run made two asynchronous synthetic reviews and spent 13,919 combined provider tokens. One local unit warning was available while reviews were outstanding. The reviewer proposed nine actions. Citation and eligibility checks admitted four and dropped five. Reports include delivery timestamps, recipients, evidence and provenance. Tests force timeout, HTTP failure, concurrent retirement and duplicate results. The dashboard displays whether an alert is seen and records feedback or resolution separately through MCP. [Live run and delivered alerts](../results/intervention-trial.json) · [Intervention tests](../tests/test_experiments.py).

## Controlled-reset coding task

Each seed sets a different updated requirement for missing widths. A verified converter handles decimal width conversion. After a controlled reset the same Savant 1.4 worker gets one 1,800 estimated content-token budget and one response. It selects bounded patch fields for helper reuse, precision and missing widths. The fixture applies those fields and exercises the formatter end to end. The prior worker plan is part of the seeded scenario. This is a controlled patch-selection experiment, with three paired trials per arm. Native compaction counts are unavailable on this host and recorded as null.

| Workflow | Passing end-to-end checks | Forgotten requirements | Duplicate implementations | Median worker input | Median combined tokens | Median time to resume |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Independent | 6 / 9 | 3 | 0 | 174 | 1,259 | 29.1 s |
| Shared Markdown excerpt | 6 / 9 | 3 | 0 | 918 | 3,457 | 43.5 s |
| Retrieval | 9 / 9 | 0 | 0 | 514 | 1,655 | 23.7 s |
| Local Svvarm | 9 / 9 | 0 | 0 | 344 | 857 | 22.0 s |
| Svvarm with synthetic Savant review | 8 / 9 | 1 | 1 | 276 | 10,020 | 52.9 s |

All workers changed at least one element of the initial plan. The synthetic coordinator delivered two alerts and withheld one with missing citations. One alerted worker still selected a duplicate implementation. A passing check absent in the independent arm is tracked separately in each paired run. This measures an observed difference on the fixture. The measurements apply to this fixture and its paired runs. Combined tokens include coordinator and worker reasoning usage. Timings reflect a small number of requests under concurrent execution. [Per-run patch fields, checks, alert delivery and provider usage](../results/handoff-trials.json).

## Reproduce

Run the offline commands with the public tokenizer cached. To populate a missing cache, run `uv run svvarm benchmark` once.

```sh
uv run pytest -q tests/test_mcp.py tests/test_recovery.py tests/test_experiments.py
uv run svvarm semantic-benchmark --output .local/semantic-offline
uv run svvarm simulate --db .local/offline-milestones.sqlite
```

Run the three synthetic live commands with `SUBQ_API_KEY` or point `--env-file` at a private file. The simulator requires a fresh database path.

```sh
uv run svvarm semantic-benchmark --live --output .local/semantic-live
uv run svvarm simulate --live --db .local/live-milestones.sqlite
uv run svvarm evaluate-handoffs --output .local/paired-handoffs
```

To inspect routed alerts, open the synthetic database through `uv run svvarm dashboard --db .local/live-milestones.sqlite --port 8734`. The CLI keeps synthetic trial results in local files. The report above summarizes the committed reference runs.
