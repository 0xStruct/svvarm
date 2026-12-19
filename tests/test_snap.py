import asyncio
import json

import httpx
import pytest

from svvarm import cli, escalation_benchmark, snap, snap_benchmark
from svvarm.memory import Memory
from svvarm.snap_calibration_fixtures import DEVELOPMENT_SEEDS, HELD_OUT_SEEDS
from svvarm.snap_candidates import LIMITED_BATCH, NO_REPORT


def valid_response():
    return {
        "model": snap.MODEL,
        "answers": {
            "needs_review": {"type": "noul", "noul": 0.93},
            "disposition": {
                "type": "choice",
                "choice": "conflicting",
                "confidence": 0.88,
                "probabilities": {
                    "compatible": 0.06,
                    "conflicting": 0.88,
                    "insufficient_evidence": 0.06,
                },
            },
            "priority": {
                "type": "score",
                "score": 1.7,
                "confidence": 0.7,
                "legend": {
                    "0": "No action",
                    "1": "Check before sign-off",
                    "2": "Pause until corrected",
                },
                "probabilities": {"0": 0, "1": 0.3, "2": 0.7},
            },
        },
        "usage": {"input_tokens": 241, "output_tokens": 0},
    }


def batch_response(request):
    answers = {}
    for name, question in request["questions"].items():
        if question["type"] == "noul":
            answers[name] = {"type": "noul", "noul": 0.3}
        else:
            options = question["criteria"]
            choice = NO_REPORT if NO_REPORT in options else "compatible"
            answers[name] = {
                "type": "choice",
                "choice": choice,
                "confidence": 1,
                "probabilities": {option: int(option == choice) for option in options},
            }
    return {
        "model": snap.MODEL,
        "answers": answers,
        "usage": {"input_tokens": 250, "output_tokens": 0},
    }


@pytest.fixture
def mock_http(monkeypatch):
    original = httpx.AsyncClient
    calls = []

    def configure(handler):
        def transport(request):
            calls.append(request)
            return handler(request)

        def client(**kwargs):
            assert kwargs["trust_env"] is False
            return original(transport=httpx.MockTransport(transport), **kwargs)

        monkeypatch.setattr(httpx, "AsyncClient", client)
        return calls

    return configure


def test_snap_fixture_roundtrip_selects_only_supported_response_fields(mock_http):
    response = valid_response()
    expected = valid_response()
    response["metadata"] = {"note": "unrecognized response field"}
    response["answers"]["needs_review"]["reasoning"] = "unrecognized nested field"
    response["usage"]["extra"] = "unrecognized usage field"
    calls = mock_http(lambda req: httpx.Response(200, json=response))
    assert asyncio.run(snap.decide_fixture(2411, "fixture-token")) == expected
    assert len(calls) == 1
    request = calls[0]
    assert request.method == "POST"
    assert str(request.url) == "https://api.subq.ai/v1/systemone"
    assert request.headers["authorization"] == "Bearer fixture-token"
    body = json.loads(request.content)
    assert body == snap.fixture_request(2411)
    assert body["store"] is False and body["model"] == "subq-snap-1.3"
    assert "fixture-token" not in request.content.decode()


@pytest.mark.parametrize("nested", [True, False])
def test_rejects_duplicate_response_members(mock_http, nested):
    response = valid_response()
    if nested:
        source = json.dumps(response).replace(
            '"needs_review": {', '"needs_review": null, "needs_review": {', 1
        )
    else:
        source = f'{{"model":"{snap.MODEL}",' + json.dumps(response)[1:]
    mock_http(lambda req: httpx.Response(200, text=source))
    with pytest.raises(snap.SnapError, match="^invalid_response$"):
        asyncio.run(snap.decide_fixture(2411, "fixture-token"))


def test_rejects_missing_named_answer(mock_http):
    response = valid_response()
    del response["answers"]["disposition"]
    mock_http(lambda req: httpx.Response(200, json=response))
    with pytest.raises(snap.SnapError, match="^invalid_response$"):
        asyncio.run(snap.decide_fixture(2411, "fixture-token"))


def test_batch_rejects_evidence_that_belongs_only_to_another_candidate(mock_http):
    def transport(request):
        body = json.loads(request.content)
        response = batch_response(body)
        evidence = [
            (question, set(spec["criteria"]))
            for question, spec in body["questions"].items()
            if question.endswith("_evidence")
        ]
        name, options = evidence[0]
        other_options = evidence[1][1]
        response["answers"][name]["choice"] = min(other_options - options)
        return httpx.Response(200, json=response)

    calls = mock_http(transport)
    with pytest.raises(snap.SnapError, match="^invalid_response$"):
        asyncio.run(snap.decide_fixture(LIMITED_BATCH, "fixture-token", batch=True))
    assert len(calls) == 1


def test_failed_batch_keeps_only_normalized_error(mock_http):
    calls = mock_http(
        lambda request: httpx.Response(403, text="PRIVATE_PROVIDER_DETAIL")
    )
    result = asyncio.run(snap_benchmark.trial(2411, "fixture-token"))
    assert result["status"] == "failed" and result["error"] == "http_error"
    assert result["http_status"] == 403 and "answers" not in result
    assert len(calls) == 1 and "PRIVATE_PROVIDER_DETAIL" not in json.dumps(result)


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (("model",), "subq-snap-latest"),
        (("answers",), []),
        (("answers", "extra"), valid_response()["answers"]["needs_review"]),
        (("answers", "needs_review"), None),
        (("answers", "needs_review", "type"), "choice"),
        (("answers", "needs_review", "noul"), True),
        (("answers", "needs_review", "noul"), "0.9"),
        (("answers", "needs_review", "noul"), 1.1),
        (("answers", "disposition", "choice"), "../../private"),
        (("answers", "disposition", "choice"), ["conflicting"]),
        (("answers", "disposition", "confidence"), -0.1),
        (("answers", "disposition", "probabilities"), {"conflicting": 1}),
        (("answers", "disposition", "probabilities", "extra"), 0),
        (("answers", "disposition", "probabilities", "conflicting"), 0.1),
        (("answers", "priority", "score"), 2.1),
        (("answers", "priority", "score"), False),
        (("answers", "priority", "legend", "2"), "unrecognized score label"),
        (("answers", "priority", "probabilities", "2"), -0.7),
        (("usage", "input_tokens"), -2),
        (("usage", "input_tokens"), True),
        (("usage", "output_tokens"), 1),
    ],
)
def test_rejects_invalid_wire_fields(mock_http, path, value):
    response = valid_response()
    parent = response
    for field in path[:-1]:
        parent = parent[field]
    parent[path[-1]] = value
    mock_http(lambda req: httpx.Response(200, json=response))
    with pytest.raises(snap.SnapError, match="^invalid_response$"):
        asyncio.run(snap.decide_fixture(2411, "fixture-token"))


@pytest.mark.parametrize(
    ("data", "code"),
    [
        (b'{"answers": invalid', "invalid_response"),
        (b"null", "invalid_response"),
        (
            json.dumps(valid_response()).replace("0.93", "NaN", 1).encode(),
            "invalid_response",
        ),
        (b"x" * (snap.MAX_RESPONSE_BYTES + 1), "response_too_large"),
    ],
)
def test_rejects_bad_or_oversized_bodies(mock_http, data, code):
    attempts = mock_http(lambda req: httpx.Response(200, content=data))
    with pytest.raises(snap.SnapError, match=f"^{code}$"):
        asyncio.run(snap.decide_fixture(2411, "fixture-token"))
    assert len(attempts) == 1


@pytest.mark.parametrize(
    ("status", "retry_after", "delays", "code", "retry_value"),
    [
        (429, "1", [1], None, None),
        (429, "0", [0], "rate_limited", 0),
        (429, "45", [], "rate_limited", 45),
        (429, None, [], "rate_limited", None),
        (429, "malformed", [], "rate_limited", None),
        (503, None, [0.25], None, None),
        (529, "1.5", [1.5], None, None),
        (500, None, [0.25], "provider_error", None),
        (401, None, [], "http_error", None),
        (403, None, [], "http_error", None),
        (422, None, [], "http_error", None),
        (307, None, [], "http_error", None),
    ],
)
def test_bounded_retries_and_sanitized_status(
    mock_http, monkeypatch, status, retry_after, delays, code, retry_value
):
    slept = []

    async def sleep(seconds):
        slept.append(seconds)

    monkeypatch.setattr(snap.asyncio, "sleep", sleep)

    def transport(request):
        if len(calls) > 1 and code is None:
            return httpx.Response(200, json=valid_response())
        headers = {"Location": "https://elsewhere.invalid/"}
        if retry_after is not None:
            headers["Retry-After"] = retry_after
        return httpx.Response(
            status, headers=headers, text="PRIVATE_PROVIDER_ERROR_DETAIL"
        )

    calls = mock_http(transport)
    if code is None:
        assert (
            asyncio.run(snap.decide_fixture(2411, "fixture-token")) == valid_response()
        )
    else:
        with pytest.raises(snap.SnapError, match=f"^{code}$") as exc:
            asyncio.run(snap.decide_fixture(2411, "fixture-token"))
        assert exc.value.status == status and exc.value.retry_after == retry_value
    assert slept == delays
    assert len(calls) == 1 + len(delays)
    assert all(r.url == calls[0].url and r.content == calls[0].content for r in calls)


@pytest.mark.parametrize(
    ("failure", "code"),
    [(httpx.ReadTimeout, "timeout"), (httpx.ConnectError, "transport_error")],
)
def test_transport_failures_do_not_escape_or_retry(mock_http, failure, code):
    def fail(request):
        raise failure("PRIVATE_EXCEPTION_DETAIL", request=request)

    calls = mock_http(fail)
    with pytest.raises(snap.SnapError, match=f"^{code}$"):
        asyncio.run(snap.decide_fixture(2411, "fixture-token"))
    assert len(calls) == 1


def test_cli_failure_only_reports_the_normalized_error(mock_http, monkeypatch, capsys):
    calls = mock_http(
        lambda req: httpx.Response(
            429, headers={"Retry-After": "25"}, text="PRIVATE_PROVIDER_ERROR_DETAIL"
        )
    )
    monkeypatch.setenv("SUBQ_API_KEY", "fixture-token")
    with pytest.raises(SystemExit) as exc:
        snap.main(["--live"])
    captured = capsys.readouterr()
    assert exc.value.code == 1 and not captured.out and len(calls) == 1
    assert json.loads(captured.err) == {
        "error": "rate_limited",
        "http_status": 429,
        "retry_after_seconds": 25,
    }


def test_wall_clock_deadline_cancels_a_stalled_response(monkeypatch):
    calls = []
    original = httpx.AsyncClient

    async def transport(request):
        calls.append(request)
        await asyncio.Event().wait()

    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kwargs: original(transport=httpx.MockTransport(transport), **kwargs),
    )
    monkeypatch.setattr(snap, "ATTEMPT_TIMEOUT", 0.01)
    with pytest.raises(snap.SnapError, match="^timeout$"):
        asyncio.run(snap.decide_fixture(2411, "fixture-token"))
    assert len(calls) == 1


def test_private_memory_and_session_stay_out_of_both_providers(
    tmp_path, mock_http, monkeypatch, capsys
):
    marker = "PRIVATE_PROJECT_MEMORY_MARKER_8101"
    db = tmp_path / ".svvarm" / "memory.sqlite"
    store = Memory(db)
    event = store.record("worker", "intent", "private", marker, unit="mm")["event"]
    transcript = tmp_path / "actual-session.jsonl"
    transcript.write_text(json.dumps({"text": marker}) + "\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("SUBQ_API_KEY", "fixture-token")

    def transport(request):
        assert all(
            private not in request.content.decode()
            for private in (
                marker,
                str(db),
                str(transcript),
                "after the review deadline",
            )
        )
        assert request.url.host == "api.subq.ai"
        if request.url.path == "/v1/systemone":
            body = json.loads(request.content)
            assert body["store"] is False
            if "candidates" in body["state"]:
                assert body in (
                    snap.batch_request(LIMITED_BATCH),
                    snap.batch_request(DEVELOPMENT_SEEDS[0]),
                )
                return httpx.Response(200, json=batch_response(body))
            return httpx.Response(200, json=valid_response())
        assert request.url.path == "/v1/chat/completions"
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": '{"alerts":[]}'}}],
                "usage": {"total_tokens": 15},
            },
        )

    calls = mock_http(transport)
    monkeypatch.setattr("sys.argv", ["svvarm", "snap-fixture", "--seed", "2411"])
    cli.main()
    assert not calls
    assert json.loads(capsys.readouterr().out) == snap.fixture_request(2411)
    for args in (["--db", str(db)], ["--prompt", marker], ["--seed", str(transcript)]):
        with pytest.raises(SystemExit) as exc:
            snap.main(["--live", *args])
        assert exc.value.code == 2
    assert not calls
    capsys.readouterr()
    for args in (
        ["--db", str(db)],
        ["--batches", str(transcript)],
        ["--prompt", marker],
    ):
        with pytest.raises(SystemExit) as exc:
            snap_benchmark.main(["--live", *args])
        assert exc.value.code == 2
    assert not calls
    capsys.readouterr()

    with pytest.raises(ValueError, match="Unknown escalation trial seed"):
        asyncio.run(
            snap.decide_fixture({"seed": 2411, "body": marker}, "fixture-token")
        )
    with pytest.raises(snap.SnapError, match="missing_credential"):
        asyncio.run(snap.decide_fixture(2411, " "))
    assert not calls

    monkeypatch.setattr("sys.argv", ["svvarm", "snap-fixture", "--live"])
    cli.main()
    assert json.loads(capsys.readouterr().out) == valid_response()
    monkeypatch.setattr(
        "sys.argv", ["svvarm", "evaluate-snap", "--live", "--batches", LIMITED_BATCH]
    )
    cli.main()
    assert json.loads(capsys.readouterr().out)["summary"]["reviewed_batches"] == 1
    with pytest.raises(ValueError):
        asyncio.run(snap.decide_fixture(HELD_OUT_SEEDS[0], "fixture-token", batch=True))
    asyncio.run(snap.decide_fixture(DEVELOPMENT_SEEDS[0], "fixture-token", batch=True))
    savant = asyncio.run(escalation_benchmark.trial(2411, "fixture-token"))
    assert marker not in json.dumps(savant)
    assert [req.url.path for req in calls] == [
        "/v1/systemone",
        "/v1/systemone",
        "/v1/systemone",
        "/v1/chat/completions",
        "/v1/chat/completions",
    ]
    assert store.event(event)["body"] == marker and marker in transcript.read_text()
