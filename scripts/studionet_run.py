"""Run RangePledge on Studionet against real Greenhouse postings, step by step.

    python scripts/studionet_run.py STATE.json STEP

Keys for three throwaway Studionet accounts are made on the first run and kept in
STATE.json together with every tx hash, so keep that file outside the repo. Steps:
deploy, pledge, notice, cure_try, disclosed_try, resolve, exit, withdraw, credits.
"""

import json
import sys
import time
from pathlib import Path

from eth_account import Account
from genlayer_py import create_client
from genlayer_py.chains import studionet
from genlayer_py.types import TransactionStatus

ROOT = Path(__file__).resolve().parent.parent
GEN = 10**18
BOARD, COMPANY = "stripe", "Stripe (demo pledge, not by Stripe)"
LOCATIONS = "united states|san francisco|new york"
NO_PAY_JOB = 8138044          # Stripe, Account Executive, AI Sales: no pay figure in the API copy
RANGE_BOARD, RANGE_JOB = "reddit", 8433854   # range only in the text, 1.30x
CURE, GRACE, EXIT = 300, 0, 300


def load(path):
    p = Path(path).resolve()
    if ROOT in p.parents:
        sys.exit("keep STATE.json outside the repo, it holds private keys")
    if p.exists():
        return json.loads(p.read_text())
    st = {"keys": {n: Account.create().key.hex() for n in ("sponsor", "finder", "range_sponsor")}, "tx": {}}
    p.write_text(json.dumps(st, indent=2))
    return st


def save(path, st):
    Path(path).write_text(json.dumps(st, indent=2))


def client(st, who):
    return create_client(chain=studionet, account=Account.from_key(st["keys"][who]))


def fees(c):
    # The default estimate is sized for a tiny call and comes back InsufficientFees for these.
    # Studio test GEN is free, so overpay the execution budget.
    f = c.estimate_transaction_fees({"executionBudgetPerRound": 10**16,
                                     "leaderTimeunitsAllocation": 600,
                                     "validatorTimeunitsAllocation": 600})
    f["feeValue"] = f["fee_value"] = GEN // 10
    return f


def fund(c, addr, gen):
    return c.provider.make_request(method="sim_fundAccount", params=[addr, gen * GEN])


def wait(c, h):
    r = c.wait_for_transaction_receipt(transaction_hash=h, status=TransactionStatus.FINALIZED,
                                       interval=5000, retries=120, full_transaction=True)
    lr = r.get("consensus_data", {}).get("leader_receipt") or [{}]
    lr = lr[0] if isinstance(lr, list) else lr
    return {"hash": h, "status": r.get("status_name"), "result": r.get("result_name"),
            "execution": lr.get("execution_result"), "returned": str(lr.get("result"))[:300]}


def write(st, path, who, name, fn, args=None, value=0):
    c = client(st, who)
    h = c.write_contract(address=st["contract"], function_name=fn, args=args or [], value=value,
                         fees=fees(c))
    out = wait(c, h)
    st["tx"][name] = out
    save(path, st)
    print(name, json.dumps(out, indent=2, default=str))
    return out


def read(st, fn, args=None):
    return client(st, "sponsor").read_contract(address=st["contract"], function_name=fn, args=args or [])


def main(path, step):
    st = load(path)
    addr = {n: Account.from_key(k).address for n, k in st["keys"].items()}
    if step == "deploy":
        c = client(st, "sponsor")
        for n in addr:
            fund(c, addr[n], 20)   # Studio faucet, test GEN only
        code = (ROOT / "contracts" / "range_pledge.py").read_text(encoding="utf-8")
        h = c.deploy_contract(code=code, args=[CURE, GRACE, EXIT], fees=fees(c))
        r = c.wait_for_transaction_receipt(transaction_hash=h, status=TransactionStatus.FINALIZED,
                                           interval=5000, retries=120, full_transaction=True)
        data = r.get("data") or {}
        st["contract"] = data.get("contract_address") or r.get("to_address") or r.get("recipient")
        if not st["contract"]:
            print(json.dumps({k: str(v)[:200] for k, v in r.items()}, indent=2))
        st["tx"]["deploy"] = {"hash": h, "status": r.get("status_name")}
        save(path, st)
        print(st["contract"], st["tx"]["deploy"])
    elif step == "pledge":
        write(st, path, "sponsor", "create_pledge", "create_pledge",
              [BOARD, COMPANY, LOCATIONS, 150, 2 * GEN, GEN // 2], value=10 * GEN)
        write(st, path, "range_sponsor", "create_pledge_reddit", "create_pledge",
              [RANGE_BOARD, "Reddit (demo pledge, not by Reddit)", LOCATIONS, 150, 2 * GEN, GEN // 2], value=5 * GEN)
        print(json.dumps(read(st, "get_pledge", [0]), indent=2, default=str))
    elif step == "notice":
        write(st, path, "finder", "file_notice", "file_notice", [0, NO_PAY_JOB])
        print(json.dumps(read(st, "get_notice", [0]), indent=2, default=str))
    elif step == "cure_try":       # posting still shows no pay: must revert NOT_CURED
        write(st, path, "sponsor", "confirm_cure_no_change", "confirm_cure", [0])
    elif step == "disclosed_try":  # posting with a range: notice must revert, read by real models
        write(st, path, "finder", "file_notice_reddit", "file_notice", [1, RANGE_JOB])
    elif step == "resolve":
        write(st, path, "finder", "resolve_notice", "resolve_notice", [0])
        print(json.dumps(read(st, "get_notice", [0]), indent=2, default=str))
    elif step == "exit":
        write(st, path, "sponsor", "request_withdrawal", "request_withdrawal", [0])
    elif step == "withdraw":
        write(st, path, "sponsor", "withdraw_pledge", "withdraw_pledge", [0])
    elif step == "credits":
        for who in ("sponsor", "finder"):
            out = write(st, path, who, "withdraw_credits_" + who, "withdraw_credits")
            out["credits_after"] = read(st, "get_credits", [addr[who]])
        print(json.dumps(read(st, "get_pledge", [0]), indent=2, default=str))
        print(json.dumps(read(st, "get_counts"), indent=2, default=str))
    elif step == "show":
        print(json.dumps({"contract": st.get("contract"), "addresses": addr, "tx": st["tx"]}, indent=2))
    else:
        sys.exit("unknown step " + step)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
