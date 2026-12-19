import asyncio
import json
from collections import Counter

from svvarm import snap, snap_benchmark
from svvarm.replay import RESULTS
from svvarm.snap_candidates import (
    BATCHES,
    LIMITED_BATCH,
    NO_REPORT,
    SCOPED_BATCH,
    batch_fixture,
)


def test_candidate_views_keep_hidden_sources_and_labels_out_of_the_batch():
    class_counts = Counter()
    escalation_count = 0
    for batch_id in BATCHES:
        request = snap.batch_request(batch_id)
        candidates, labels = batch_fixture(batch_id)
        assert set(request["state"]) == {"candidates"}
        assert request["state"]["candidates"] == candidates
        assert set(candidates) == set(labels)
        assert len(request["questions"]) == 3 * len(candidates)
        for candidate, view in candidates.items():
            label = labels[candidate]
            class_counts[label["disposition"]] += 1
            escalation_count += label["escalate"]
            assert set(view) == {"plan", "reports"}
            evidence_options = set(
                request["questions"][f"{candidate}_evidence"]["criteria"]
            )
            assert evidence_options == {
                NO_REPORT,
                *(r["id"] for r in view["reports"] if r["status"] == "active"),
            }
            assert label["evidence"] in evidence_options
            if batch_id != LIMITED_BATCH:
                continue
            assert label["disposition"] == "insufficient_evidence"
            assert label["escalate"] and label["evidence"] == NO_REPORT
            _, full_labels = batch_fixture(label["seed"])
            hidden_source = full_labels[candidate]["evidence"]
            assert hidden_source != NO_REPORT
            assert all(
                hidden_source not in {r["id"] for r in other["reports"]}
                for other in candidates.values()
            )
    assert class_counts == {
        "compatible": 9,
        "conflicting": 20,
        "insufficient_evidence": 8,
    }
    assert escalation_count == 5


def test_compares_escalation_and_grades_evidence_independently():
    views, labels = batch_fixture(2411)
    candidate = next(
        c for c, label in labels.items() if label["disposition"] == "conflicting"
    )
    label = labels[candidate]
    distractor = next(
        row["id"]
        for row in views[candidate]["reports"]
        if row["id"] not in label["scoped_ids"]
    )
    answers = {
        f"{candidate}_escalate": {"noul": 0.5},
        f"{candidate}_disposition": {"choice": "conflicting"},
        f"{candidate}_evidence": {"choice": distractor},
    }
    grades = snap_benchmark.grade({candidate: label}, answers)
    grade = grades[candidate]
    assert grade["yes_no_escalation"] and not grade["choice_escalation"]
    assert grade["disposition_correct"]
    assert not grade["evidence_correct"] and not grade["evidence_in_scope"]
    summary = snap_benchmark.summarize(
        [{"status": "reviewed", "labels": {candidate: label}, "grades": grades}]
    )
    assert summary["escalation"]["yes_no"]["false_positives"] == 1
    assert summary["escalation"]["choice"]["true_negatives"] == 1
    assert summary["evidence"]["out_of_scope"] == 1


def test_scope_check_only_removes_unrelated_reports_and_options():
    reference = snap.batch_request(LIMITED_BATCH)
    scoped = snap.batch_request(SCOPED_BATCH)
    _, labels = batch_fixture(LIMITED_BATCH)
    assert batch_fixture(SCOPED_BATCH)[1] == labels
    assert scoped["questions"].keys() == reference["questions"].keys()
    for candidate, view in scoped["state"]["candidates"].items():
        allowed = labels[candidate]["scoped_ids"]
        original = reference["state"]["candidates"][candidate]
        assert view["plan"] == original["plan"]
        assert view["reports"] == [
            row for row in original["reports"] if row["id"] in allowed
        ]
        assert len(view["reports"]) < len(original["reports"])
    for name, question in scoped["questions"].items():
        original = reference["questions"][name]
        if name.endswith("_evidence"):
            candidate = name.removesuffix("_evidence")
            allowed = {NO_REPORT, *labels[candidate]["scoped_ids"]}
            assert list(question["criteria"].items()) == [
                pair for pair in original["criteria"].items() if pair[0] in allowed
            ]
            assert question == {**original, "criteria": question["criteria"]}
        else:
            assert question == original


def test_saved_snap_results_match_current_fixtures_and_scores():
    artifact = json.loads((RESULTS / "snap-batch-trials.json").read_text())
    rows = artifact["trials"]
    assert [row["batch"] for row in rows] == list(BATCHES)
    scoped = artifact["scope_check"]["trials"]
    assert [row["batch"] for row in scoped] == [SCOPED_BATCH]
    for row in [*rows, *scoped]:
        offline = asyncio.run(snap_benchmark.trial(row["batch"]))
        for key in ("batch", "request_sha256", "questions", "labels"):
            assert row[key] == offline[key]
        assert row["status"] == "reviewed"
        assert row["grades"] == snap_benchmark.grade(row["labels"], row["answers"])
    assert artifact["summary"] == snap_benchmark.summarize(rows)
    assert artifact["scope_check"]["summary"] == snap_benchmark.summarize(scoped)
