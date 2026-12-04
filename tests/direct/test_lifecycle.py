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
    assert c.resolve_notice(nid) == "UPHELD"
    n = c.get_notice(nid)
    assert n["status"] == "UPHELD" and n["paid"] == PAYOUT and n["final_outcome"] == ""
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
    warp(direct_vm, 2 * DAY)
    direct_vm.clear_mocks()
    mock_posting(direct_vm, *STRIPE, body=edited_posting(*STRIPE, pay_input_ranges=STRIPE_FIXED))
    direct_vm.sender = direct_alice
    assert c.confirm_cure(nid) == "DISCLOSED"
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
    warp(direct_vm, 1 * DAY)
    direct_vm.clear_mocks()
    mock_posting(direct_vm, *STRIPE, status=404, body='{"status":404,"error":"Job not found"}')
    assert c.confirm_cure(nid) == "GONE"
    n = c.get_notice(nid)
    assert n["status"] == "CURED" and n["final_outcome"] == "GONE" and n["paid"] == CURE_FEE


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
    assert c.resolve_notice(nid) == "UPHELD"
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
    c = deploy(direct_deploy, cure=60, grace=0, notice=120)
    assert c.get_timings() == {"cure_seconds": 60, "grace_seconds": 0, "notice_seconds": 120}


def test_board_lookup(direct_vm, direct_deploy, direct_alice):
    c = deploy(direct_deploy)
    assert c.pledges_for_board("stripe") == []
    pid = pledge(c, direct_vm, direct_alice, "stripe")
    [row] = c.pledges_for_board("stripe")
    assert row["pledge_id"] == pid and row["sponsor"] == hexaddr(direct_alice)
    assert row["board_verified"] is False and row["company"] == "" and row["company_named_by_sponsor"] == "Stripe"
    assert c.get_counts() == {"pledges": 1, "notices": 0}


# --- Codex review: a second sponsor must not be able to take over a board's lookup -----

BOARD_URL = r"https://boards-api\.greenhouse\.io/v1/boards/stripe$"


def _board(vm, intro, name="Stripe", status=200):
    vm.mock_web(BOARD_URL, {"status": status, "body": json.dumps({"name": name, "content": intro})})


def test_a_later_pledge_does_not_replace_an_earlier_one(direct_vm, direct_deploy, direct_alice, direct_bob):
    c = deploy(direct_deploy)
    first = pledge(c, direct_vm, direct_alice, "stripe")
    second = pledge(c, direct_vm, direct_bob, "stripe", company="Stripe Inc (official)")
    rows = c.pledges_for_board("stripe")
    assert [r["pledge_id"] for r in rows] == [first, second]
    assert [r["sponsor"] for r in rows] == [hexaddr(direct_alice), hexaddr(direct_bob)]
    assert all(r["company"] == "" for r in rows)           # neither has proved anything yet


def test_board_owner_verifies_by_putting_the_token_on_the_board(direct_vm, direct_deploy, direct_alice, direct_bob):
    c = deploy(direct_deploy)
    squatter = pledge(c, direct_vm, direct_bob, "stripe", company="Stripe")
    real = pledge(c, direct_vm, direct_alice, "stripe")
    token = c.board_token(real)
    assert token.startswith("rangepledge:0x") and token.endswith(":" + str(real))
    assert c.board_token(squatter) != token

    _board(direct_vm, "")                                    # nothing on the board yet
    with direct_vm.expect_revert("TOKEN_NOT_FOUND"):
        c.verify_board(real)
    direct_vm.clear_mocks()
    intro = "&lt;p&gt;We post pay on every role. " + token.upper() + "&lt;/p&gt;"
    _board(direct_vm, intro)
    c.verify_board(real)
    assert direct_vm.run_validator() is True
    p = c.get_pledge(real)
    assert p["board_verified"] is True and p["board_name"] == "Stripe"
    # the squatter's pledge is not verified by the owner's token
    with direct_vm.expect_revert("TOKEN_NOT_FOUND"):
        c.verify_board(squatter)
    rows = c.pledges_for_board("stripe")
    assert rows[0]["pledge_id"] == real and rows[0]["company"] == "Stripe"
    assert rows[1]["pledge_id"] == squatter and rows[1]["board_verified"] is False and rows[1]["company"] == ""


def test_board_verification_validator(direct_vm, direct_deploy, direct_alice):
    c = deploy(direct_deploy)
    pid = pledge(c, direct_vm, direct_alice, "stripe")
    _board(direct_vm, c.board_token(pid))
    c.verify_board(pid)
    forged = {"name": "Stripe", "found": True}
    assert direct_vm.run_validator(leader_result=forged) is True
    direct_vm.clear_mocks()
    _board(direct_vm, "")                                    # the validator does not see the token
    assert direct_vm.run_validator(leader_result=forged) is False
    direct_vm.clear_mocks()
    _board(direct_vm, "", status=404)
    assert direct_vm.run_validator(leader_error=Exception("BOARD_NOT_FOUND")) is True


def test_closed_pledges_drop_out_of_the_lookup(direct_vm, direct_deploy, direct_alice):
    c = deploy(direct_deploy, notice=0)
    pid = pledge(c, direct_vm, direct_alice, "stripe")
    direct_vm.sender = direct_alice
    c.request_withdrawal(pid)
    c.withdraw_pledge(pid)
    assert c.pledges_for_board("stripe") == []
    with direct_vm.expect_revert("PLEDGE_CLOSED"):
        c.verify_board(pid)


# --- Codex review: bad or partial evidence never opens a notice ----------------------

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


# --- Codex review: the cure must happen inside the window, judged inside the window ----

def _open_stripe_notice(c, vm, sponsor, finder, **kw):
    pid = pledge(c, vm, sponsor, "stripe", **kw)
    mock_posting(vm, *STRIPE)
    mock_model(vm, False)
    return pid, notice(c, vm, finder, pid, STRIPE[1])


def test_late_fix_after_the_window_is_still_upheld(direct_vm, direct_deploy, direct_alice, direct_bob):
    c = deploy(direct_deploy)
    pid, nid = _open_stripe_notice(c, direct_vm, direct_alice, direct_bob)
    warp(direct_vm, 6 * DAY)
    direct_vm.clear_mocks()
    mock_posting(direct_vm, *STRIPE, body=edited_posting(*STRIPE, pay_input_ranges=STRIPE_FIXED))
    with direct_vm.expect_revert("CURE_WINDOW_CLOSED"):
        c.confirm_cure(nid)
    n_validators = len(direct_vm._captured_validators)
    assert c.resolve_notice(nid) == "UPHELD"
    assert len(direct_vm._captured_validators) == n_validators      # settling reads nothing off the web
    assert c.get_notice(nid)["paid"] == PAYOUT
    assert owed(c, [direct_alice, direct_bob]) == 10 * GEN


def test_cure_inside_the_window_holds_even_if_the_posting_regresses(direct_vm, direct_deploy, direct_alice,
                                                                   direct_bob):
    c = deploy(direct_deploy)
    pid, nid = _open_stripe_notice(c, direct_vm, direct_alice, direct_bob)
    warp(direct_vm, 4 * DAY)
    direct_vm.clear_mocks()
    mock_posting(direct_vm, *STRIPE, body=edited_posting(*STRIPE, pay_input_ranges=STRIPE_FIXED))
    assert c.confirm_cure(nid) == "DISCLOSED"
    warp(direct_vm, 2 * DAY)                      # window over, range removed again
    with direct_vm.expect_revert("NOTICE_NOT_OPEN"):
        c.resolve_notice(nid)
    assert c.get_notice(nid)["status"] == "CURED"
    # The regression is a fresh violation and can be noticed again.
    direct_vm.clear_mocks()
    mock_posting(direct_vm, *STRIPE)
    mock_model(direct_vm, False)
    nid2 = notice(c, direct_vm, direct_bob, pid, STRIPE[1])
    assert nid2 == nid + 1 and c.get_notice(nid2)["status"] == "OPEN"
    assert owed(c, [direct_alice, direct_bob]) == 10 * GEN


def test_confirm_cure_on_a_posting_still_missing_pay_reverts(direct_vm, direct_deploy, direct_alice, direct_bob):
    c = deploy(direct_deploy)
    pid, nid = _open_stripe_notice(c, direct_vm, direct_alice, direct_bob)
    warp(direct_vm, 1 * DAY)
    with direct_vm.expect_revert("NOT_CURED MISSING"):
        c.confirm_cure(nid)
    direct_vm.clear_mocks()
    mock_posting(direct_vm, *STRIPE)
    direct_vm.mock_llm(r"pay-transparency pledge", "{not json")
    with direct_vm.expect_revert("NOT_CURED UNCLEAR"):
        c.confirm_cure(nid)
    direct_vm.clear_mocks()
    mock_posting(direct_vm, *STRIPE)
    mock_model(direct_vm, True, "The salary is $150,000 to $190,000")   # not in the posting
    with direct_vm.expect_revert("NOT_CURED UNVERIFIED"):
        c.confirm_cure(nid)
    assert c.get_notice(nid)["status"] == "OPEN" and c.get_pledge(pid)["reserved"] == HOLD


def test_greenhouse_outage_during_the_window_leaves_the_notice_open(direct_vm, direct_deploy, direct_alice,
                                                                    direct_bob):
    c = deploy(direct_deploy)
    pid, nid = _open_stripe_notice(c, direct_vm, direct_alice, direct_bob)
    warp(direct_vm, 1 * DAY)
    direct_vm.clear_mocks()
    mock_posting(direct_vm, *STRIPE, status=503, body="")
    with direct_vm.expect_revert("FETCH_FAILED 503"):
        c.confirm_cure(nid)
    assert c.get_notice(nid)["status"] == "OPEN"
    direct_vm.clear_mocks()
    mock_posting(direct_vm, *STRIPE, body=edited_posting(*STRIPE, pay_input_ranges=STRIPE_FIXED))
    assert c.confirm_cure(nid) == "DISCLOSED"        # retried later the same window


def test_moving_out_of_scope_is_recorded_as_its_own_kind_of_cure(direct_vm, direct_deploy, direct_alice,
                                                                 direct_bob):
    c = deploy(direct_deploy)
    pid, nid = _open_stripe_notice(c, direct_vm, direct_alice, direct_bob, locations="san francisco")
    warp(direct_vm, 1 * DAY)
    direct_vm.clear_mocks()
    moved = edited_posting(*STRIPE, location={"name": "Toronto, Canada"}, offices=[{"name": "Toronto", "location": "Toronto, Canada"}])
    mock_posting(direct_vm, *STRIPE, body=moved)
    assert c.confirm_cure(nid) == "OUT_OF_SCOPE"
    n = c.get_notice(nid)
    assert n["status"] == "CURED" and n["final_outcome"] == "OUT_OF_SCOPE" and n["final_quote"] == ""


# --- The Studionet demo, rehearsed locally: same short timings, same order of calls -----

def test_demo_run_upheld_cured_and_payouts_add_up(direct_vm, direct_deploy, direct_alice, direct_bob,
                                                  direct_charlie, transfers):
    c = deploy(direct_deploy, cure=600, grace=0, notice=600)
    pid = pledge(c, direct_vm, direct_alice, "stripe")
    _board(direct_vm, c.board_token(pid))
    c.verify_board(pid)

    # 1. A real posting with no pay figure: noticed, nobody cures it, finder is paid.
    direct_vm.clear_mocks()
    mock_posting(direct_vm, *STRIPE)
    mock_model(direct_vm, False)
    upheld = notice(c, direct_vm, direct_bob, pid, STRIPE[1])
    # 2. A second posting (same body under another id), fixed inside the window.
    other = 8138045
    mock_posting(direct_vm, "stripe", other, body=edited_posting(*STRIPE, id=other))
    cured = notice(c, direct_vm, direct_charlie, pid, other)
    warp(direct_vm, 300)
    direct_vm.clear_mocks()
    mock_posting(direct_vm, "stripe", other, body=edited_posting(*STRIPE, id=other, pay_input_ranges=STRIPE_FIXED))
    direct_vm.sender = direct_alice
    assert c.confirm_cure(cured) == "DISCLOSED"
    warp(direct_vm, 300)
    assert c.resolve_notice(upheld) == "UPHELD"

    direct_vm.sender = direct_alice
    c.request_withdrawal(pid)
    warp(direct_vm, 600)
    assert c.withdraw_pledge(pid) == 10 * GEN - PAYOUT - CURE_FEE
    got = {}
    for who in (direct_alice, direct_bob, direct_charlie):
        direct_vm.sender = who
        got[hexaddr(who)] = c.withdraw_credits()
    assert got == {hexaddr(direct_alice): 10 * GEN - PAYOUT - CURE_FEE,
                   hexaddr(direct_bob): PAYOUT, hexaddr(direct_charlie): CURE_FEE}
    assert sum(t["EthSend"]["value"] for t in transfers if "EthSend" in t) == 10 * GEN
    assert owed(c, [direct_alice, direct_bob, direct_charlie]) == 0


# --- Codex review, round 2 ------------------------------------------------------------

def test_cure_fee_is_paid_once_per_posting(direct_vm, direct_deploy, direct_alice, direct_bob):
    c = deploy(direct_deploy)
    pid, first = _open_stripe_notice(c, direct_vm, direct_alice, direct_bob)
    fixed = edited_posting(*STRIPE, pay_input_ranges=STRIPE_FIXED)
    direct_vm.clear_mocks()
    mock_posting(direct_vm, *STRIPE, body=fixed)
    assert c.confirm_cure(first) == "DISCLOSED"
    # range pulled, noticed again, range restored: the notice closes but pays nothing
    direct_vm.clear_mocks()
    mock_posting(direct_vm, *STRIPE)
    mock_model(direct_vm, False)
    second = notice(c, direct_vm, direct_bob, pid, STRIPE[1])
    direct_vm.clear_mocks()
    mock_posting(direct_vm, *STRIPE, body=fixed)
    assert c.confirm_cure(second) == "DISCLOSED"
    assert c.get_notice(first)["paid"] == CURE_FEE and c.get_notice(second)["paid"] == 0
    p = c.get_pledge(pid)
    assert p["reserved"] == 0 and p["open_notices"] == 0 and p["cured"] == 2
    assert c.get_credits(hexaddr(direct_bob)) == CURE_FEE
    assert owed(c, [direct_alice, direct_bob]) == 10 * GEN


def test_a_posting_with_no_place_listed_is_not_a_cure(direct_vm, direct_deploy, direct_alice, direct_bob):
    c = deploy(direct_deploy)
    pid, nid = _open_stripe_notice(c, direct_vm, direct_alice, direct_bob)
    direct_vm.clear_mocks()
    mock_posting(direct_vm, *STRIPE, body=edited_posting(*STRIPE, location=None, offices=[]))
    with direct_vm.expect_revert("NOT_CURED UNCLEAR"):
        c.confirm_cure(nid)


def test_a_cut_off_posting_cannot_be_cured_by_a_quote(direct_vm, direct_deploy, direct_alice, direct_bob):
    c = deploy(direct_deploy)
    pid, nid = _open_stripe_notice(c, direct_vm, direct_alice, direct_bob)
    raw = json.loads(edited_posting(*STRIPE))
    raw["content"] = "&lt;p&gt;Base pay: $150,000 - $170,000 per year.&lt;/p&gt;" + raw["content"] +         ("&lt;p&gt;" + "x" * 50 + "&lt;/p&gt;") * 700
    direct_vm.clear_mocks()
    mock_posting(direct_vm, *STRIPE, body=json.dumps(raw))
    mock_model(direct_vm, True, "Base pay: $150,000 - $170,000 per year.")
    with direct_vm.expect_revert("NOT_CURED UNCLEAR"):
        c.confirm_cure(nid)


def test_token_for_pledge_1_does_not_verify_pledge_10(direct_vm, direct_deploy, direct_alice):
    c = deploy(direct_deploy)
    for _ in range(11):
        pledge(c, direct_vm, direct_alice, "stripe")
    _board(direct_vm, c.board_token(10))
    with direct_vm.expect_revert("TOKEN_NOT_FOUND"):
        c.verify_board(1)
    c.verify_board(10)
    assert c.get_pledge(10)["board_verified"] is True and c.get_pledge(1)["board_verified"] is False
    assert c.get_pledge(1)["company"] == "" and c.get_pledge(1)["company_named_by_sponsor"] == "Stripe"
