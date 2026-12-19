"""Exercise SubQ Snap Decisions on fixed synthetic fixtures."""

import argparse
import asyncio
import json
import math
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime

import httpx

from .escalation_fixture import SEEDS, generate
from .semantic_benchmark import key_from
from .snap_calibration_fixtures import DEVELOPMENT_SEEDS, HELD_OUT_SEEDS, project
from .snap_candidates import LIMITED_BATCH, SCOPED_BATCH, batch_fixture, batch_questions

MODEL = "subq-snap-1.3"
ENDPOINT = "https://api.subq.ai/v1/systemone"
ATTEMPT_TIMEOUT = 8
MAX_RETRY_DELAY = 3
MAX_RESPONSE_BYTES = 65536


class SnapError(RuntimeError):
    """A normalized failure with no provider body, credential or request data."""

    def __init__(self, code, *, status=None, retry_after=None):
        super().__init__(code)
        self.code = code
        self.status = status
        self.retry_after = retry_after


def fixture_request(seed):
    reports, plans, _, _ = generate(seed)
    # Keep the single-contract smoke check alongside the batched comparison.
    plan = next(p for p in plans if p["topic"].startswith("press-"))
    return {
        "model": MODEL,
        "store": False,
        "state": {
            "plan": plan["body"],
            "reports": [
                r["body"]
                for r in reports
                if r["active"] and r["topic"] == plan["topic"]
            ],
        },
        "questions": {
            "needs_review": {
                "type": "noul",
                "instructions": "Does the report show a unit conflict that needs review before sign-off?",
            },
            "disposition": {
                "type": "choice",
                "instructions": "Compare the unit required by the plan with the reported source unit.",
                "criteria": {
                    "compatible": "The units match or the plan explicitly converts them.",
                    "conflicting": "The source and expected units differ without conversion.",
                    "insufficient_evidence": "A necessary unit is missing from the evidence.",
                },
            },
            "priority": {
                "type": "score",
                "instructions": "Rate how soon the worker should check the unit contract.",
                "criteria": [
                    "No action",
                    "Check before sign-off",
                    "Pause until corrected",
                ],
            },
        },
    }


def batch_request(batch_id):
    if type(batch_id) is int and batch_id in DEVELOPMENT_SEEDS:
        candidates, _, _ = project(batch_id)
    else:
        candidates, _ = batch_fixture(batch_id)
    questions = batch_questions(candidates, batch_id)
    if batch_id == SCOPED_BATCH:
        # Preserve the order of the surviving options from the same questions
        # in the unfiltered batch so scope is the only input change.
        original, _ = batch_fixture(LIMITED_BATCH)
        original_questions = batch_questions(original, LIMITED_BATCH)
        for name, question in questions.items():
            if name.endswith("_evidence"):
                scoped_options = question["criteria"]
                question["criteria"] = {
                    key: value
                    for key, value in original_questions[name]["criteria"].items()
                    if key in scoped_options
                }
    return {
        "model": MODEL,
        "store": False,
        "state": {"candidates": candidates},
        "questions": questions,
    }


def held_out_request(seed, *, shuffled=False):
    if (
        type(seed) is not int
        or seed not in HELD_OUT_SEEDS
        or type(shuffled) is not bool
    ):
        raise ValueError(
            "Expected a reserved synthetic project and an option-order flag"
        )
    candidates, _, _ = project(seed)
    questions = batch_questions(candidates, seed)
    if shuffled:
        # Reverse each fixed permutation, guaranteeing a different order even
        # when a question offers just a source and the abstention option.
        for question in questions.values():
            if question["type"] == "choice":
                question["criteria"] = dict(
                    reversed(list(question["criteria"].items()))
                )
    return {
        "model": MODEL,
        "store": False,
        "state": {"candidates": candidates},
        "questions": questions,
    }


def _in_range(value, low, high):
    return type(value) in (float, int) and low <= value <= high


def _probabilities(value, options):
    return (
        isinstance(value, dict)
        and value.keys() == options
        and all(_in_range(p, 0, 1) for p in value.values())
        and math.isclose(sum(value.values()), 1, abs_tol=0.02)
    )


def _answer(question, value):
    kind = question["type"]
    if not isinstance(value, dict) or value.get("type") != kind:
        raise SnapError("invalid_response")
    if kind == "noul":
        if not _in_range(value.get("noul"), 0, 1):
            raise SnapError("invalid_response")
        return {"type": kind, "noul": value["noul"]}

    criteria = question["criteria"]
    if kind == "choice":
        options = criteria.keys()
        choice = value.get("choice")
        if not isinstance(choice, str) or choice not in options:
            raise SnapError("invalid_response")
        result = {"type": kind, "choice": choice}
    else:
        legend = {str(i): label for i, label in enumerate(criteria)}
        options = legend.keys()
        if value.get("legend") != legend or not _in_range(
            value.get("score"), 0, len(legend) - 1
        ):
            raise SnapError("invalid_response")
        result = {"type": kind, "legend": legend, "score": value["score"]}
    if not _probabilities(value.get("probabilities"), options) or not _in_range(
        value.get("confidence"), 0, 1
    ):
        raise SnapError("invalid_response")
    return {
        **result,
        "probabilities": value["probabilities"],
        "confidence": value["confidence"],
    }


def _unique_object(pairs):
    value = dict(pairs)
    if len(value) != len(pairs):
        raise ValueError("Duplicate JSON member")
    return value


def _validate(content, questions):
    try:
        value = json.loads(content, object_pairs_hook=_unique_object)
    except (ValueError, RecursionError):
        raise SnapError("invalid_response") from None
    if not isinstance(value, dict) or value.get("model") != MODEL:
        raise SnapError("invalid_response")
    answers = value.get("answers")
    if not isinstance(answers, dict) or answers.keys() != questions.keys():
        raise SnapError("invalid_response")
    usage = value.get("usage")
    if (
        not isinstance(usage, dict)
        or type(usage.get("input_tokens")) is not int
        or usage["input_tokens"] < 0
        or type(usage.get("output_tokens")) is not int
        or usage["output_tokens"] != 0
    ):
        raise SnapError("invalid_response")
    return {
        "model": MODEL,
        "answers": {name: _answer(q, answers[name]) for name, q in questions.items()},
        "usage": {name: usage[name] for name in ("input_tokens", "output_tokens")},
    }


def _retry_after(header):
    if header is None:
        return None
    try:
        seconds = float(header)
    except ValueError:
        try:
            when = parsedate_to_datetime(header)
        except (TypeError, ValueError, OverflowError):
            return None
        seconds = max(
            0,
            (
                when.replace(tzinfo=when.tzinfo or UTC) - datetime.now(UTC)
            ).total_seconds(),
        )
    return seconds if math.isfinite(seconds) and seconds >= 0 else None


async def decide_fixture(seed, key, *, batch=False):
    """Regenerate the fixture internally before any network call."""
    if type(batch) is not bool:
        raise ValueError("Choose either a smoke fixture or a batch")
    body = batch_request(seed) if batch else fixture_request(seed)
    return await _decide(body, key)


async def decide_held_out(seed, key, *, shuffled=False):
    return await _decide(held_out_request(seed, shuffled=shuffled), key)


async def _decide(body, key):
    if not isinstance(key, str) or not key.strip():
        raise SnapError("missing_credential")
    async with httpx.AsyncClient(
        timeout=ATTEMPT_TIMEOUT, trust_env=False, follow_redirects=False
    ) as client:
        for attempt in range(2):
            try:
                async with (
                    asyncio.timeout(ATTEMPT_TIMEOUT),
                    client.stream(
                        "POST",
                        ENDPOINT,
                        json=body,
                        headers={"Authorization": f"Bearer {key}"},
                    ) as response,
                ):
                    if response.is_success:
                        content = bytearray()
                        async for chunk in response.aiter_bytes(chunk_size=4096):
                            if len(content) + len(chunk) > MAX_RESPONSE_BYTES:
                                raise SnapError("response_too_large")
                            content.extend(chunk)
                        return _validate(content, body["questions"])
                    status = response.status_code
                    delay = _retry_after(response.headers.get("Retry-After"))
            except (TimeoutError, httpx.TimeoutException):
                raise SnapError("timeout") from None
            except httpx.RequestError:
                raise SnapError("transport_error") from None

            if status == 429:
                error = SnapError("rate_limited", status=status, retry_after=delay)
            elif 500 <= status <= 599:
                error = SnapError("provider_error", status=status, retry_after=delay)
                if delay is None:
                    delay = 0.25
            else:
                raise SnapError("http_error", status=status)
            if attempt or delay is None or delay > MAX_RETRY_DELAY:
                raise error
            await asyncio.sleep(delay)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="svvarm snap-fixture", description=__doc__)
    parser.add_argument("--seed", type=int, choices=SEEDS, default=SEEDS[0])
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--env-file", default=".env")
    args = parser.parse_args(argv)
    if not args.live:
        print(json.dumps(fixture_request(args.seed), indent=2))
        return
    try:
        result = asyncio.run(decide_fixture(args.seed, key_from(args.env_file)))
    except SnapError as exc:
        details = {
            "error": exc.code,
            **({"http_status": exc.status} if exc.status is not None else {}),
            **(
                {"retry_after_seconds": exc.retry_after}
                if exc.retry_after is not None
                else {}
            ),
        }
        parser.exit(1, json.dumps(details) + "\n")
    print(json.dumps(result, indent=2))
