# RangePledge

An employer bonds GEN behind "every job we post shows its pay". If a covered posting goes up without a pay range, whoever spots it files a notice. The employer gets a cure window. Fixed in time, the finder gets a small fee. Still missing, the finder is paid from the bond.

A GenLayer Intelligent Contract (Python, GenVM). Validators read the posting straight from the public Greenhouse job-board API and agree on one thing: does this posting state the pay for this role.

```
sponsor ── create_pledge(board, company, locations, max_ratio, payout, cure_fee) + GEN ──► ACTIVE
finder ─── file_notice(pledge, job_id) ──► validators fetch the posting now
              ├─ has a range within the pledged width / gone / not a covered location → reverts
              └─ no pay, or a range wider than pledged → notice OPEN, payout + cure fee reserved
anyone ─── resolve_notice(notice)  after the cure window (default 5 days) ──► fetch again
              ├─ still MISSING / TOO_WIDE           → finder gets the payout        (UPHELD)
              ├─ range added, posting taken down,
              │  or no longer in a covered place    → finder gets the cure fee      (CURED)
              └─ model says "disclosed" but its quote
                 or numbers don't check out         → nobody is paid               (VOID)
anyone ─── expire_notice(notice)  after the TTL if Greenhouse never answered → reservation released (EXPIRED)
sponsor ── request_withdrawal → 14-day exit notice → withdraw_pledge (blocked while notices are open)
everyone ─ withdraw_credits()  (pull payments)
```

## Why

Colorado, New York City, California, Washington and others ask job postings to carry a good-faith pay range. Enforcement is slow and mostly by lawsuit, and postings still go up without one. Washington's 2025 amendment (SSB 5408, in force since July 27, 2025) added a notice-and-cure step: anyone can send written notice, and an employer that corrects the posting within five business days owes no penalty for it. RangePledge is that loop as a voluntary public promise with money on it. It is not legal advice and says nothing about whether any posting breaks any law.

What makes this a GenLayer job: "does this text state the pay for this role" is a reading question. Postings bury ranges in the last paragraph, quote a weekly stipend, list compute budgets in dollars, or say "competitive". Code can't settle that; one oracle shouldn't.

## What code decides, what the model decides

Code, reproduced exactly by every node:
- the posting comes from `boards-api.greenhouse.io/v1/boards/<board>/jobs/<id>?pay_transparency=true`; 404 means gone
- a digest over the fields that matter (title, location, offices, first_published, structured ranges, text). `updated_at` is left out, Greenhouse bumps it for internal edits
- location scope: the pledge's location keywords against the posting's location and office records
- Greenhouse's own `pay_input_ranges`: a USD range there decides the case without any model
- grace period: postings published before the pledge can't be noticed for the first 14 days
- the width rule (`max_ratio_pct`, 150 = top of range at most 1.5x the bottom), all reservations and payouts

The model answers one question, as JSON: disclosed or not, and the exact sentence that states the pay. The sentence has to appear in the posting. Code parses the dollar amounts out of it and applies the width rule. A validator re-fetches, checks the digest and the code-decided facts, checks the leader's quote and numbers, then asks its own model and must reach the same outcome.

## Real postings in the tests

Recorded 2026-12-04 with `scripts/record_fixtures.py` (raw API responses, unedited):

| posting | what it exercises |
|---|---|
| airbnb 8385577 | USD range in `pay_input_ranges`, decided by code |
| reddit 8433854 | range only in the text: "$248,643.00 - $322,000.00 USD" (1.30x) |
| stripe 8138044 | US posting whose API copy carries no pay figure |
| anthropic 5183044008 | fixed weekly stipend in USD next to a dollar compute budget |

None of these companies has a pledge here; the fixtures are just real shapes of real postings. Edited variants (range added, title changed, posting removed) are built in the tests from the recorded ones.

## Run it

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
genvm-lint check contracts/range_pledge.py
pytest                                                   # direct-mode tests
RANGE_PLEDGE_LIVE=1 pytest tests/direct/test_live_greenhouse.py -s   # opt-in: real Greenhouse, model mocked
```

## Limits

- Greenhouse only. Lever and Ashby have similar public APIs; adding one means another fetch-and-normalise function.
- The contract can't check that the sponsor actually runs the board. A pledge means most when the employer funds it and links to it from its careers page.
- Changing a posting's location to something outside the pledge counts as a cure. That's deliberate (it's no longer advertised there) but it is a way out.

MIT licensed.
