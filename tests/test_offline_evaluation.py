import json

import pytest

from daily_cricket_facts import agent
from evaluation.__main__ import evaluate


@pytest.fixture(scope="module")
def evaluation_report():
    return evaluate()


def test_replay_is_repeatable_and_never_loads_provider_settings(monkeypatch, evaluation_report):
    def unexpected(*args, **kwargs):
        pytest.fail("The offline harness attempted to load live provider settings")

    monkeypatch.setattr(agent, "provider_settings", unexpected)
    assert json.dumps(evaluate()) == json.dumps(evaluation_report)
    for result in evaluation_report["summary"].values():
        assert result["usage"]["live_tavily_requests"] == result["usage"]["live_nebius_calls"] == 0
        assert result["usage"]["total_estimated_usd"] == 0.0


def test_evaluation_separates_answer_truth_from_evidence_and_coverage(evaluation_report):
    cases = {row["case"]: row["modes"] for row in evaluation_report["cases"]}
    for name in (
        "wrong-stage", "incomplete-secondary", "bowling-mismatch", "neighboring-citation", "bad-citation-range",
        "unitless-sale", "unitless-reserve", "auction-ledger-missing-entry",
    ):
        assert len(cases[name]["raw_parsing"]["false_approvals"]) == 1, name
        assert not cases[name]["full_verifier"]["false_approvals"], name

    wrong_stage = cases["wrong-stage"]["raw_parsing"]
    assert wrong_stage["answers"]["tp"] == 1
    assert wrong_stage["facts"]["tp"] == 0
    assert wrong_stage["facts"]["fp"] == 1
    assert wrong_stage["false_complete"] is True
    assert cases["incomplete-card"]["full_verifier"]["facts"]["recall"] == 1.0
    assert cases["incomplete-card"]["full_verifier"]["coverage"] == "partial"

    assert cases["2024-final-sixes"]["local_only"]["facts"]["tp"] == 7
    assert cases["2012-final-wickets"]["full_verifier"]["facts"]["tp"] == 8
    assert cases["auction-ledger-complete"]["full_verifier"]["coverage"] == "complete"
    assert sum(result["false_complete"] for result in evaluation_report["summary"].values()) == 5


def test_evaluation_detects_duplicate_answers_and_keeps_competing_aliases_open(evaluation_report):
    cases = {row["case"]: row["modes"] for row in evaluation_report["cases"]}
    resolved = cases["alias-resolution"]["full_verifier"]
    assert resolved["alias_merges"] == 1
    assert resolved["incorrect_alias_merges"] == resolved["duplicate_alias_answers"] == 0
    assert {"Jon Mason", "John Mason"} <= set(resolved["answer_spellings"])

    competing = cases["alias-competition"]["full_verifier"]
    assert {"A Clarke", "Alec Clarke", "Alex Clarke"} <= set(competing["answer_spellings"])
    assert competing["duplicate_alias_answers"] == 1
    assert competing["coverage"] == "partial"
    assert competing["gap_reasons"] == {"ambiguous_alias_candidates": 2}
    assert evaluation_report["summary"]["raw_parsing"]["duplicate_alias_answers"] == 3
