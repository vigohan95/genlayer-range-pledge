"""The validator function: what an honest validator accepts and what it refuses.

Each test runs the leader once (through a contract call), then replays the
captured validator against a modified leader result or different web/LLM data,
the way a disagreeing node would see it.
"""

import copy
import json

import pytest

from tests.direct.conftest import AIRBNB, REDDIT, STRIPE, edited_posting, mock_model, mock_posting
from tests.direct.helpers import REDDIT_QUOTE, deploy, notice, pledge


@pytest.fixture
def missing(direct_vm, direct_deploy, direct_alice, direct_bob):
    """Leader judged the real Stripe posting: no pay, notice filed."""
    c = deploy(direct_deploy)
    pid = pledge(c, direct_vm, direct_alice, "stripe")
    mock_posting(direct_vm, *STRIPE)
    mock_model(direct_vm, False)
    notice(c, direct_vm, direct_bob, pid, STRIPE[1])
    return direct_vm._captured_validators[-1][0]


@pytest.fixture
def too_wide(direct_vm, direct_deploy, direct_alice, direct_bob):
    """Leader judged the real Reddit posting against a 1.2x pledge: TOO_WIDE."""
    c = deploy(direct_deploy)
    pid = pledge(c, direct_vm, direct_alice, "reddit", ratio=120)
    mock_posting(direct_vm, *REDDIT)
    mock_model(direct_vm, True, REDDIT_QUOTE)
    notice(c, direct_vm, direct_bob, pid, REDDIT[1])
    return direct_vm._captured_validators[-1][0]


def test_honest_validator_agrees(direct_vm, missing):
    assert missing["outcome"] == "MISSING" and missing["source"] == "MODEL"
    assert direct_vm.run_validator() is True


def test_honest_validator_agrees_on_a_quoted_range(direct_vm, too_wide):
    assert too_wide["low"] == 24864300 and too_wide["high"] == 32200000
    assert direct_vm.run_validator() is True


def test_validator_ignores_updated_at_churn(direct_vm, missing):
    direct_vm.clear_mocks()
    mock_posting(direct_vm, *STRIPE, body=edited_posting(*STRIPE, updated_at="2026-12-05T00:00:00-05:00"))
    mock_model(direct_vm, False)
    assert direct_vm.run_validator() is True


def test_validator_rejects_a_different_posting(direct_vm, missing):
    forged = copy.deepcopy(missing)
    forged["digest"] = "0" * 64
    assert direct_vm.run_validator(leader_result=forged) is False


def test_validator_sees_the_posting_changed(direct_vm, missing):
    direct_vm.clear_mocks()
    raw = edited_posting(*STRIPE, title="Account Executive, AI Sales (US)")
    mock_posting(direct_vm, *STRIPE, body=raw)
    mock_model(direct_vm, False)
    assert direct_vm.run_validator() is False


def test_validator_rejects_a_quote_not_in_the_posting(direct_vm, too_wide):
    forged = copy.deepcopy(too_wide)
    forged["quote"] = "The base pay range for this position is: $148,643.00 - $322,000.00 USD"
    assert direct_vm.run_validator(leader_result=forged) is False


def test_validator_rejects_numbers_that_dont_match_the_quote(direct_vm, too_wide):
    forged = copy.deepcopy(too_wide)
    forged["low"] = 30000000
    assert direct_vm.run_validator(leader_result=forged) is False


def test_validator_rejects_a_width_verdict_code_disagrees_with(direct_vm, too_wide):
    forged = copy.deepcopy(too_wide)
    forged["outcome"] = "DISCLOSED"      # 1.30x is over the pledged 1.20x
    assert direct_vm.run_validator(leader_result=forged) is False


def test_validator_with_a_different_reading_disagrees(direct_vm, missing):
    direct_vm.clear_mocks()
    mock_posting(direct_vm, *STRIPE)
    mock_model(direct_vm, True, "Account Executive, AI Sales")   # no numbers -> UNVERIFIED, not MISSING
    assert direct_vm.run_validator() is False


def test_validator_rejects_model_source_when_code_decides(direct_vm, direct_deploy, direct_alice, direct_bob):
    c = deploy(direct_deploy)
    pid = pledge(c, direct_vm, direct_alice, "airbnb", ratio=110)     # structured 1.17x -> TOO_WIDE by code
    mock_posting(direct_vm, *AIRBNB)
    notice(c, direct_vm, direct_bob, pid, AIRBNB[1])
    leader = direct_vm._captured_validators[-1][0]
    assert leader["source"] == "CODE" and leader["outcome"] == "TOO_WIDE"
    assert direct_vm.run_validator() is True
    forged = copy.deepcopy(leader)
    forged["outcome"] = "DISCLOSED"
    assert direct_vm.run_validator(leader_result=forged) is False
    forged = copy.deepcopy(leader)
    forged["source"] = "MODEL"
    assert direct_vm.run_validator(leader_result=forged) is False


def test_leader_error_is_agreed_only_if_we_fail_the_same_way(direct_vm, missing):
    direct_vm.clear_mocks()
    mock_posting(direct_vm, *STRIPE, status=503, body="")
    assert direct_vm.run_validator(leader_error=Exception("FETCH_FAILED 503")) is True
    direct_vm.clear_mocks()
    mock_posting(direct_vm, *STRIPE)
    mock_model(direct_vm, False)
    assert direct_vm.run_validator(leader_error=Exception("FETCH_FAILED 503")) is False


# --- Codex review: the whole result is checked, not just outcome and source ---------

@pytest.mark.parametrize("change", [
    {"rationale": "the employer is acting in bad faith"},      # free text riding along into storage
    {"low": "0"},
    {"low": True},
    {"high": -1},
    {"quote": "x" * 401},
    {"title": 7},
    {"outcome": "PAID"},
    {"source": "ORACLE"},
])
def test_validator_rejects_a_malformed_missing_result(direct_vm, missing, change):
    forged = copy.deepcopy(missing)
    forged.update(change)
    assert direct_vm.run_validator(leader_result=forged) is False


def test_validator_rejects_a_missing_verdict_that_carries_a_quote(direct_vm, missing):
    forged = copy.deepcopy(missing)
    forged["quote"] = "Account Executive, AI Sales"
    assert direct_vm.run_validator(leader_result=forged) is False
    forged = copy.deepcopy(missing)
    forged["high"] = 100
    assert direct_vm.run_validator(leader_result=forged) is False


def test_validator_rejects_a_dropped_field(direct_vm, missing):
    forged = copy.deepcopy(missing)
    del forged["first_published"]
    assert direct_vm.run_validator(leader_result=forged) is False


def test_validator_rejects_extra_fields_on_a_code_verdict(direct_vm, direct_deploy, direct_alice, direct_bob):
    c = deploy(direct_deploy)
    pid = pledge(c, direct_vm, direct_alice, "airbnb", ratio=110)
    mock_posting(direct_vm, *AIRBNB)
    notice(c, direct_vm, direct_bob, pid, AIRBNB[1])
    leader = direct_vm._captured_validators[-1][0]
    forged = copy.deepcopy(leader)
    forged["quote"] = "Pay Range $111,000 - $130,000"   # code verdicts carry no quote
    assert direct_vm.run_validator(leader_result=forged) is False


def test_validator_needs_its_own_quote_to_state_the_same_pay(direct_vm, direct_deploy, direct_alice, direct_bob):
    """Both models say TOO_WIDE, but they point at different figures: no agreement."""
    c = deploy(direct_deploy)
    pid = pledge(c, direct_vm, direct_alice, "reddit", ratio=110)
    extra = "&lt;p&gt;Hourly contractors in this team are paid $40.00 - $60.00 per hour.&lt;/p&gt;"
    raw = edited_posting(*REDDIT, content=json.loads(edited_posting(*REDDIT))["content"] + extra)
    mock_posting(direct_vm, *REDDIT, body=raw)
    mock_model(direct_vm, True, REDDIT_QUOTE)
    notice(c, direct_vm, direct_bob, pid, REDDIT[1])
    assert direct_vm.run_validator() is True
    direct_vm.clear_mocks()
    mock_posting(direct_vm, *REDDIT, body=raw)
    mock_model(direct_vm, True, "Hourly contractors in this team are paid $40.00 - $60.00 per hour.")
    assert direct_vm.run_validator() is False
