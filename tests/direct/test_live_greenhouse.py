"""Opt-in: run the filing path against the live Greenhouse job-board API.

    RANGE_PLEDGE_LIVE=1 pytest tests/direct/test_live_greenhouse.py -v -s

Web requests go to boards-api.greenhouse.io for real; only the LLM is mocked,
because direct mode has no model. Postings come and go, so this checks the
pipeline (fetch -> normalise -> scope -> structured range -> digest) and that a
second node re-fetching agrees, not a fixed digest.
"""

import os

import pytest

from tests.direct.conftest import AIRBNB, mock_model
from tests.direct.helpers import deploy, notice, pledge

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(os.environ.get("RANGE_PLEDGE_LIVE") != "1", reason="set RANGE_PLEDGE_LIVE=1 to hit Greenhouse"),
]


def test_live_structured_range_and_validator_refetch(direct_vm, direct_deploy, direct_alice, direct_bob):
    from glsim.live_io import create_web_handler

    c = deploy(direct_deploy)
    pid = pledge(c, direct_vm, direct_alice, "airbnb", ratio=110)   # live range is 1.17x -> TOO_WIDE by code
    direct_vm._live_web_handler = create_web_handler(use_browser=False)
    mock_model(direct_vm, False)
    nid = notice(c, direct_vm, direct_bob, pid, AIRBNB[1])
    n = c.get_notice(nid)
    leader = direct_vm._captured_validators[-1][0]
    assert n["filed_outcome"] == "TOO_WIDE" and leader["source"] == "CODE"
    assert direct_vm.run_validator() is True
    print("\nlive digest", n["filed_digest"], n["filed_title"])
