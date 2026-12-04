"""Shared fixtures for direct-mode tests (in-memory GenVM, mocked web + LLM)."""

import atexit
import json
import os
import pathlib
import sys

import pytest

FIXTURES = pathlib.Path(__file__).resolve().parent.parent / "fixtures"
CONTRACT = "contracts/range_pledge.py"
GEN = 10**18


# --- Windows shim -----------------------------------------------------------
# gltest's direct loader unlinks the temp file it just dup2'ed onto stdin.
# POSIX allows that; Windows raises WinError 32. On Windows only, defer that
# unlink to interpreter exit. No effect on Linux/macOS or CI.
if sys.platform == "win32":
    import gltest.direct.loader as _loader

    _pending = []
    _real_unlink = os.unlink
    _orig_inject = _loader._inject_message_to_fd0

    def _lenient_unlink(path, *a, **k):
        try:
            _real_unlink(path, *a, **k)
        except PermissionError:
            _pending.append(path)

    def _inject_windows_safe(vm):
        os.unlink = _lenient_unlink
        try:
            return _orig_inject(vm)
        finally:
            os.unlink = _real_unlink

    def _cleanup():
        for p in _pending:
            try:
                _real_unlink(p)
            except OSError:
                pass

    atexit.register(_cleanup)
    _loader._inject_message_to_fd0 = _inject_windows_safe
# -----------------------------------------------------------------------------


def load_fixture(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


DAY = 24 * 3600
API = r"https://boards-api\.greenhouse\.io/v1/boards/"

# Real postings recorded 2026-12-04 by scripts/record_fixtures.py.
AIRBNB = ("airbnb", 8385577)        # USD range in pay_input_ranges
REDDIT = ("reddit", 8433854)        # range only in the text
STRIPE = ("stripe", 8138044)        # no pay figure in the API copy
ANTHROPIC = ("anthropic", 5183044008)  # fixed weekly stipend


def fixture_body(board, job_id):
    return (FIXTURES / f"gh_{board}_{job_id}.json").read_text(encoding="utf-8")


def mock_posting(vm, board, job_id, *, body=None, status=200):
    vm.mock_web(API + board + r"/jobs/" + str(job_id) + r"\?pay_transparency=true$",
                {"status": status, "body": body if body is not None else fixture_body(board, job_id)})


def edited_posting(board, job_id, **changes):
    """A recorded posting with some fields replaced (used for 'employer fixed it' and edge cases)."""
    raw = json.loads(fixture_body(board, job_id))
    raw.update(changes)
    return json.dumps(raw)


def mock_model(vm, disclosed, quote="", rationale="test"):
    vm.mock_llm(r"pay-transparency pledge",
                json.dumps({"disclosed": disclosed, "quote": quote, "rationale": rationale}))


def hexaddr(a):
    if hasattr(a, "as_hex"):
        return a.as_hex
    from genlayer.py.types import Address
    return Address(a).as_hex


@pytest.fixture
def module():
    def _get():
        for name, mod in sys.modules.items():
            if name.startswith("_contract_range_pledge"):
                return mod
        raise RuntimeError("contract module not loaded; call direct_deploy first")
    return _get


@pytest.fixture
def transfers(direct_vm):
    sent = []

    def hook(vm, request):
        sent.append(request)
        return {"ok": None}

    direct_vm._gl_call_hook = hook
    return sent
