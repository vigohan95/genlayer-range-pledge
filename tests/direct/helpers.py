"""Small helpers shared by the direct-mode test modules."""

import datetime as _dt

from tests.direct.conftest import CONTRACT, DAY, GEN

REDDIT_QUOTE = "The base pay range for this position is: $248,643.00 - $322,000.00 USD"
ANTHROPIC_QUOTE = "Weekly stipend of 4,615 USD / 3,440 GBP / 6,470 CAD / 4,110 EUR + benefits (these vary by country)"

PAYOUT = 2 * GEN
CURE_FEE = GEN // 2
HOLD = PAYOUT + CURE_FEE


def later(vm, seconds):
    now = _dt.datetime.fromisoformat(vm._datetime.replace("Z", "+00:00"))
    return (now + _dt.timedelta(seconds=seconds)).isoformat().replace("+00:00", "Z")


def warp(vm, seconds):
    vm.warp(later(vm, seconds))


def deploy(direct_deploy, *, cure=5 * DAY, grace=0, notice=14 * DAY, ttl=12 * DAY):
    return direct_deploy(CONTRACT, cure, grace, notice, ttl)


def pledge(c, vm, sponsor, board, *, locations="united states|san francisco|new york",
           ratio=150, bond=10 * GEN, payout=PAYOUT, cure_fee=CURE_FEE, company=None):
    vm.sender = sponsor
    vm.value = bond
    pid = c.create_pledge(board, company or board.capitalize(), locations, ratio, payout, cure_fee)
    vm.value = 0
    return pid


def notice(c, vm, finder, pid, job_id):
    vm.sender = finder
    return c.file_notice(pid, job_id)


def owed(c, people, pledges=(0,)):
    """GEN the contract still holds for someone, read back through the views."""
    total = 0
    for pid in pledges:
        p = c.get_pledge(pid)
        total += p["balance"] + p["reserved"]
    from tests.direct.conftest import hexaddr
    return total + sum(c.get_credits(hexaddr(x)) for x in people)
