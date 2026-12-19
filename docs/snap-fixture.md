# Phase 8.1 · Snap Decisions fixture client

`snap-fixture` exercises SubQ Snap 1.3 at `POST /v1/systemone`. By default it prints the generated request offline. Live mode uses the same seed and a SubQ credential. This smoke fixture sends a synthetic pending plan and its matching source report, then asks three named questions covering the yes/no, choice, and score response types. Threshold calibration and the decision to call Savant belong to the later evaluation. [Decisions API](https://docs.subq.ai/endpoints/decisions-api) · [SubQ models](https://docs.subq.ai/using-the-api/models/)

```sh
uv run svvarm snap-fixture --seed 2411
uv run svvarm snap-fixture --seed 2411 --live
uv run pytest -q tests/test_snap.py
```

Set `SUBQ_API_KEY` or pass `--env-file` with a private credential file for live mode. The Python entry point, `svvarm.snap.decide_fixture(seed, key)`, regenerates the request from a fixed escalation fixture seed. The transport uses the pinned endpoint, disables environment proxies and redirects, and sends `store: false`. The fixture generator is the only source of state and questions. The credential authenticates the request. Svvarm's MCP and local memory paths do not invoke this client. [SubQ request storage](https://docs.subq.ai/using-the-api/data-retention/)

## Validation and failures

The client verifies the pinned model, exact set of answer names, expected answer types, returned choice option IDs, score legend and levels, and token usage. It requires bounded probability values and checks that a distribution sums to approximately one within an absolute tolerance of 0.02. Duplicate JSON keys, malformed JSON and bodies over 64 KiB are rejected. Successful output contains only validated fields. Failures report a fixed error code and, when available, the HTTP status or parsed retry delay.

A request attempt has an eight-second deadline. The client permits one retry for a rate limit with a valid `Retry-After` of at most three seconds. A longer or missing hint returns `rate_limited` to the caller. A server error uses the same delay cap and falls back to a quarter-second pause when it supplies no usable hint. Timeouts, transport errors, other HTTP failures and invalid responses end the call. [SubQ decision errors and rate limits](https://docs.subq.ai/using-the-api/rate-limits/#decisions)

## Verification

A live request for synthetic seed 2411 returned a valid `noul`, `choice`, and `score` from `subq-snap-1.3`, with 241 reported input tokens and zero output tokens. The choice was `conflicting`. This was one interoperability check.

Tests capture outbound requests for Snap and the existing synthetic Savant benchmark while a private-format SQLite project and a session-shaped file contain a marker. Both payloads omit the marker and paths. The test verifies that the local records are still present. It also checks that attempts to supply private-state arguments to the Snap CLI or replace the seed with an object are rejected before transport. Provider failure fixtures cover timeouts, redirects, authorization and request errors, rate limits, server errors, malformed responses and invalid option IDs.
