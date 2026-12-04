"""Pledge -> notice -> cure window -> settle, on real recorded postings."""

import json

import pytest

from tests.direct.conftest import AIRBNB, ANTHROPIC, DAY, GEN, REDDIT, STRIPE, edited_posting, fixture_body, hexaddr, mock_model, mock_posting
from tests.direct.helpers import ANTHROPIC_QUOTE, CURE_FEE, HOLD, PAYOUT, REDDIT_QUOTE, deploy, notice, owed, pledge, warp

STRIPE_FIXED = [{"min_cents": 15000000, "max_cents": 19000000, "currency_type": "USD", "title": "Base salary"}]


def test_create_pledge_validation(direct_vm, direct_deploy, direct_alice):
    c = deploy(direct_deploy)
    direct_vm.sender = direct_alice
    direct_vm.value = 10 * GEN
    for args, msg in [
        (("Bad Board!", "X", "united states", 150, PAYOUT, CURE_FEE), "BAD_BOARD"),
        (("stripe", "", "united states", 150, PAYOUT, CURE_FEE), "BAD_COMPANY"),
        (("stripe", "Stripe", "", 150, PAYOUT, CURE_FEE), "BAD_LOCATIONS"),
        (("stripe", "Stripe", "united states", 99, PAYOUT, CURE_FEE), "BAD_RATIO"),
        (("stripe", "Stripe", "united states", 401, PAYOUT, CURE_FEE), "BAD_RATIO"),
        (("stripe", "Stripe", "united states", 150, 0, 0), "ZERO_PAYOUT"),
        (("stripe", "Stripe", "united states", 150, PAYOUT, PAYOUT + 1), "CURE_FEE_ABOVE_PAYOUT"),
    ]:
        with direct_vm.expect_revert(msg):
            c.create_pledge(*args)
    direct_vm.value = HOLD - 1
    with direct_vm.expect_revert("BOND_BELOW_ONE_NOTICE"):
        c.create_pledge("stripe", "Stripe", "united states", 150, PAYOUT, CURE_FEE)


def test_structured_range_is_not_a_violation(direct_vm, direct_deploy, direct_alice, direct_bob):
    c = deploy(direct_deploy)
    pid = pledge(c, direct_vm, direct_alice, "airbnb")
    mock_posting(direct_vm, *AIRBNB)
    with direct_vm.expect_revert("NOT_A_VIOLATION DISCLOSED"):
        notice(c, direct_vm, direct_bob, pid, AIRBNB[1])


def test_range_in_text_is_not_a_violation(direct_vm, direct_deploy, direct_alice, direct_bob):
    c = deploy(direct_deploy)
    pid = pledge(c, direct_vm, direct_alice, "reddit")
    mock_posting(direct_vm, *REDDIT)
    mock_model(direct_vm, True, REDDIT_QUOTE)
    with direct_vm.expect_revert("NOT_A_VIOLATION DISCLOSED"):
        notice(c, direct_vm, direct_bob, pid, REDDIT[1])


def test_fixed_stipend_counts_as_disclosed(direct_vm, direct_deploy, direct_alice, direct_bob):
    c = deploy(direct_deploy)
    pid = pledge(c, direct_vm, direct_alice, "anthropic")
    mock_posting(direct_vm, *ANTHROPIC)
    mock_model(direct_vm, True, ANTHROPIC_QUOTE)
    with direct_vm.expect_revert("NOT_A_VIOLATION DISCLOSED"):
        notice(c, direct_vm, direct_bob, pid, ANTHROPIC[1])


def test_range_wider_than_pledged_is_a_violation(direct_vm, direct_deploy, direct_alice, direct_bob):
    c = deploy(direct_deploy)
    pid = pledge(c, direct_vm, direct_alice, "reddit", ratio=120)   # 322k / 248.6k = 1.30
    mock_posting(direct_vm, *REDDIT)
    mock_model(direct_vm, True, REDDIT_QUOTE)
    nid = notice(c, direct_vm, direct_bob, pid, REDDIT[1])
    n = c.get_notice(nid)
    assert n["status"] == "OPEN" and n["filed_outcome"] == "TOO_WIDE" and n["filed_quote"] == REDDIT_QUOTE
    assert n["final_quote"] == ""


def test_missing_pay_still_missing_after_cure_window_pays_finder(direct_vm, direct_deploy, direct_alice, direct_bob):
    c = deploy(direct_deploy)
    pid = pledge(c, direct_vm, direct_alice, "stripe")
    mock_posting(direct_vm, *STRIPE)
    mock_model(direct_vm, False, rationale="no pay figure anywhere in the posting")
    nid = notice(c, direct_vm, direct_bob, pid, STRIPE[1])
    p = c.get_pledge(pid)
    assert p["reserved"] == HOLD and p["balance"] == 10 * GEN - HOLD and p["open_notices"] == 1
    n = c.get_notice(nid)
    assert n["filed_outcome"] == "MISSING" and n["filed_title"] == "Account Executive, AI Sales"

    with direct_vm.expect_revert("CURE_WINDOW_OPEN"):
        c.resolve_notice(nid)
    warp(direct_vm, 5 * DAY)
    assert c.resolve_notice(nid) == "MISSING"
    n = c.get_notice(nid)
    assert n["status"] == "UPHELD" and n["paid"] == PAYOUT
    p = c.get_pledge(pid)
    assert p["reserved"] == 0 and p["balance"] == 10 * GEN - PAYOUT and p["upheld"] == 1
    assert c.get_credits(hexaddr(direct_bob)) == PAYOUT
    assert owed(c, [direct_alice, direct_bob]) == 10 * GEN
    # One notice per posting: a settled violation is not paid twice.
    with direct_vm.expect_revert("ALREADY_NOTICED"):
        notice(c, direct_vm, direct_bob, pid, STRIPE[1])


def test_employer_adds_range_within_window_and_finder_gets_cure_fee(direct_vm, direct_deploy, direct_alice, direct_bob):
    c = deploy(direct_deploy)
    pid = pledge(c, direct_vm, direct_alice, "stripe")
    mock_posting(direct_vm, *STRIPE)
    mock_model(direct_vm, False)
    nid = notice(c, direct_vm, direct_bob, pid, STRIPE[1])
    warp(direct_vm, 5 * DAY)
    direct_vm.clear_mocks()
    mock_posting(direct_vm, *STRIPE, body=edited_posting(*STRIPE, pay_input_ranges=STRIPE_FIXED))
    assert c.resolve_notice(nid) == "DISCLOSED"
    n = c.get_notice(nid)
    assert n["status"] == "CURED" and n["paid"] == CURE_FEE
    assert n["final_digest"] != n["filed_digest"]
    assert c.get_pledge(pid)["balance"] == 10 * GEN - CURE_FEE
    assert owed(c, [direct_alice, direct_bob]) == 10 * GEN


def test_posting_taken_down_counts_as_cured(direct_vm, direct_deploy, direct_alice, direct_bob):
    c = deploy(direct_deploy)
    pid = pledge(c, direct_vm, direct_alice, "stripe")
    mock_posting(direct_vm, *STRIPE)
    mock_model(direct_vm, False)
    nid = notice(c, direct_vm, direct_bob, pid, STRIPE[1])
    warp(direct_vm, 5 * DAY)
    direct_vm.clear_mocks()
    mock_posting(direct_vm, *STRIPE, status=404, body='{"status":404,"error":"Job not found"}')
    assert c.resolve_notice(nid) == "GONE"
    assert c.get_notice(nid)["status"] == "CURED"


def test_unknown_posting_cannot_be_noticed(direct_vm, direct_deploy, direct_alice, direct_bob):
    c = deploy(direct_deploy)
    pid = pledge(c, direct_vm, direct_alice, "stripe")
    mock_posting(direct_vm, "stripe", 1, status=404, body='{"status":404,"error":"Job not found"}')
    with direct_vm.expect_revert("NOT_A_VIOLATION GONE"):
        notice(c, direct_vm, direct_bob, pid, 1)
    with direct_vm.expect_revert("BAD_JOB_ID"):
        notice(c, direct_vm, direct_bob, pid, 0)


def test_posting_outside_pledged_locations(direct_vm, direct_deploy, direct_alice, direct_bob):
    c = deploy(direct_deploy)
    pid = pledge(c, direct_vm, direct_alice, "stripe", locations="new york|colorado")
    mock_posting(direct_vm, *STRIPE)
    with direct_vm.expect_revert("NOT_A_VIOLATION OUT_OF_SCOPE"):
        notice(c, direct_vm, direct_bob, pid, STRIPE[1])


def test_old_postings_get_a_grace_period(direct_vm, direct_deploy, direct_alice, direct_bob):
    # The Stripe posting was first published 2026-09-18, before this pledge.
    c = deploy(direct_deploy, grace=14 * DAY)
    pid = pledge(c, direct_vm, direct_alice, "stripe")
    mock_posting(direct_vm, *STRIPE)
    mock_model(direct_vm, False)
    with direct_vm.expect_revert("GRACE_PERIOD"):
        notice(c, direct_vm, direct_bob, pid, STRIPE[1])
    warp(direct_vm, 14 * DAY)
    nid = notice(c, direct_vm, direct_bob, pid, STRIPE[1])
    assert c.get_notice(nid)["status"] == "OPEN"


def test_greenhouse_outage_reverts_then_notice_expires(direct_vm, direct_deploy, direct_alice, direct_bob):
    c = deploy(direct_deploy)
    pid = pledge(c, direct_vm, direct_alice, "stripe")
    mock_posting(direct_vm, *STRIPE)
    mock_model(direct_vm, False)
    nid = notice(c, direct_vm, direct_bob, pid, STRIPE[1])
    warp(direct_vm, 5 * DAY)
    direct_vm.clear_mocks()
    mock_posting(direct_vm, *STRIPE, status=503, body="")
    with direct_vm.expect_revert("FETCH_FAILED 503"):
        c.resolve_notice(nid)
    assert c.get_notice(nid)["status"] == "OPEN"
    with direct_vm.expect_revert("NOTICE_NOT_STALE"):
        c.expire_notice(nid)
    warp(direct_vm, 7 * DAY)
    direct_vm.sender = direct_alice           # anyone may expire
    c.expire_notice(nid)
    n = c.get_notice(nid)
    assert n["status"] == "EXPIRED" and n["paid"] == 0
    p = c.get_pledge(pid)
    assert p["reserved"] == 0 and p["balance"] == 10 * GEN and p["open_notices"] == 0
    # Nothing was proved, so the posting can be noticed again.
    direct_vm.clear_mocks()
    mock_posting(direct_vm, *STRIPE)
    mock_model(direct_vm, False)
    assert notice(c, direct_vm, direct_bob, pid, STRIPE[1]) == nid + 1


def test_model_claim_code_cannot_confirm_voids_the_notice(direct_vm, direct_deploy, direct_alice, direct_bob):
    c = deploy(direct_deploy)
    pid = pledge(c, direct_vm, direct_alice, "stripe")
    mock_posting(direct_vm, *STRIPE)
    mock_model(direct_vm, False)
    nid = notice(c, direct_vm, direct_bob, pid, STRIPE[1])
    warp(direct_vm, 5 * DAY)
    direct_vm.clear_mocks()
    mock_posting(direct_vm, *STRIPE)
    mock_model(direct_vm, True, "The salary is $150,000 to $190,000")   # not in the posting
    assert c.resolve_notice(nid) == "UNVERIFIED"
    n = c.get_notice(nid)
    assert n["status"] == "VOID" and n["paid"] == 0
    assert c.get_pledge(pid)["balance"] == 10 * GEN


def test_empty_pledge_takes_no_more_notices(direct_vm, direct_deploy, direct_alice, direct_bob):
    c = deploy(direct_deploy)
    pid = pledge(c, direct_vm, direct_alice, "stripe", bond=HOLD)
    mock_posting(direct_vm, *STRIPE)
    mock_model(direct_vm, False)
    notice(c, direct_vm, direct_bob, pid, STRIPE[1])
    with direct_vm.expect_revert("PLEDGE_EMPTY"):
        notice(c, direct_vm, direct_bob, pid, 8332467)
    direct_vm.sender = direct_bob
    direct_vm.value = GEN
    c.top_up(pid)
    direct_vm.value = 0
    assert c.get_pledge(pid)["balance"] == GEN


def test_exit_notice_blocks_late_notices_and_pending_ones_hold_the_exit(direct_vm, direct_deploy, direct_alice,
                                                                       direct_bob, transfers):
    c = deploy(direct_deploy)
    pid = pledge(c, direct_vm, direct_alice, "stripe")
    mock_posting(direct_vm, *STRIPE)
    mock_model(direct_vm, False)
    with direct_vm.expect_revert("NOT_SPONSOR"):
        direct_vm.sender = direct_bob
        c.request_withdrawal(pid)
    direct_vm.sender = direct_alice
    c.request_withdrawal(pid)
    nid = notice(c, direct_vm, direct_bob, pid, STRIPE[1])   # still inside the notice period
    warp(direct_vm, 14 * DAY)
    with direct_vm.expect_revert("NOTICE_EXPIRED"):
        notice(c, direct_vm, direct_bob, pid, 8332467)
    direct_vm.sender = direct_alice
    with direct_vm.expect_revert("NOTICES_PENDING"):
        c.withdraw_pledge(pid)
    assert c.resolve_notice(nid) == "MISSING"
    direct_vm.sender = direct_alice
    assert c.withdraw_pledge(pid) == 10 * GEN - PAYOUT
    assert c.get_pledge(pid)["status"] == "CLOSED"
    direct_vm.sender = direct_alice
    assert c.withdraw_credits() == 10 * GEN - PAYOUT
    direct_vm.sender = direct_bob
    assert c.withdraw_credits() == PAYOUT
    assert sum(t["EthSend"]["value"] for t in transfers if "EthSend" in t) == 10 * GEN
    with direct_vm.expect_revert("NOTHING_TO_WITHDRAW"):
        c.withdraw_credits()


def test_timings(direct_vm, direct_deploy):
    c = deploy(direct_deploy, cure=60, grace=0, notice=120, ttl=300)
    assert c.get_timings() == {"cure_seconds": 60, "grace_seconds": 0, "notice_seconds": 120, "claim_ttl_seconds": 300}


def test_ttl_must_outlast_the_cure_window(direct_vm, direct_deploy):
    with direct_vm.expect_revert("BAD_TIMING"):
        deploy(direct_deploy, cure=300, ttl=300)


def test_board_lookup(direct_vm, direct_deploy, direct_alice):
    c = deploy(direct_deploy)
    assert c.pledge_for_board("stripe") == -1
    pid = pledge(c, direct_vm, direct_alice, "stripe")
    assert c.pledge_for_board("stripe") == pid
    assert c.get_counts() == {"pledges": 1, "notices": 0}


def test_malformed_model_output_cannot_open_a_notice(direct_vm, direct_deploy, direct_alice, direct_bob):
    c = deploy(direct_deploy)
    pid = pledge(c, direct_vm, direct_alice, "stripe")
    mock_posting(direct_vm, *STRIPE)
    direct_vm.mock_llm(r"pay-transparency pledge", "I think the pay is not listed")
    with direct_vm.expect_revert("NOT_A_VIOLATION UNCLEAR"):
        notice(c, direct_vm, direct_bob, pid, STRIPE[1])
    direct_vm.clear_mocks()
    mock_posting(direct_vm, *STRIPE)
    direct_vm.mock_llm(r"pay-transparency pledge", json.dumps({"quote": ""}))
    with direct_vm.expect_revert("NOT_A_VIOLATION UNCLEAR"):
        notice(c, direct_vm, direct_bob, pid, STRIPE[1])
    assert c.get_pledge(pid)["reserved"] == 0 and c.get_counts()["notices"] == 0


def test_cut_off_or_empty_posting_cannot_open_a_notice(direct_vm, direct_deploy, direct_alice, direct_bob):
    c = deploy(direct_deploy)
    pid = pledge(c, direct_vm, direct_alice, "stripe")
    raw = json.loads(fixture_body(*STRIPE))
    raw["content"] = raw["content"] + ("&lt;p&gt;" + "x" * 50 + "&lt;/p&gt;") * 700
    mock_posting(direct_vm, *STRIPE, body=json.dumps(raw))
    mock_model(direct_vm, False)
    with direct_vm.expect_revert("NOT_A_VIOLATION UNCLEAR"):
        notice(c, direct_vm, direct_bob, pid, STRIPE[1])
    direct_vm.clear_mocks()
    mock_posting(direct_vm, *STRIPE, body=edited_posting(*STRIPE, content=""))
    with direct_vm.expect_revert("NOT_A_VIOLATION UNCLEAR"):
        notice(c, direct_vm, direct_bob, pid, STRIPE[1])
