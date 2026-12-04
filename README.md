# RangePledge

A sponsor, ideally the employer itself, bonds GEN behind "every job on this board shows its pay". If a covered posting goes up without a pay range, whoever spots it files a notice. The employer gets a cure window. Fixed in time, the finder gets a small fee. Still missing, the finder is paid from the bond.

A GenLayer Intelligent Contract (Python, GenVM). Validators read the posting straight from the public Greenhouse job-board API and agree on one thing: does this posting state the pay for this role.

```
sponsor ── create_pledge(board, company, locations, max_ratio, payout, cure_fee) + GEN ──► ACTIVE
board owner ─ put board_token(pledge) in the Greenhouse board intro, call verify_board ──► verified
finder ─── file_notice(pledge, job_id) ──► validators fetch the posting now
              ├─ range within the pledged width / gone / not a covered place → reverts
              ├─ can't tell (bad model output, cut-off text, foreign currency) → reverts, try again
              └─ no pay, or a range wider than pledged → notice OPEN, payout + cure fee reserved
anyone ─── confirm_cure(notice)  inside the cure window (default 5 days) ──► fetch again
              ├─ range added       → CURED, final_outcome DISCLOSED; finder gets the cure fee
              ├─ posting removed   → CURED, final_outcome GONE
              ├─ no longer lists a covered place → CURED, final_outcome OUT_OF_SCOPE
              └─ anything else     → reverts; can be retried until the window closes
anyone ─── resolve_notice(notice) after the window, no cure confirmed ──► UPHELD, finder gets the payout
sponsor ── request_withdrawal → 14-day exit notice → withdraw_pledge (blocked while notices are open)
everyone ─ withdraw_credits()  (pull payments)
```

A cure counts when the network sees it inside the window. Fixing the posting a day late doesn't turn an UPHELD into a CURED, and pulling the range again after a confirmed cure doesn't undo it; it just makes the posting noticeable again as a new violation. Per pledge and posting, the payout is made at most once and the cure fee at most once; a second cure still closes its notice, it just pays nothing, so pulling and restoring a range can't drain the bond into cure fees.

## Why

Colorado, New York City, California, Washington and others ask job postings to carry a good-faith pay range, and postings still go up without one. Washington's SSB 5408 (in force July 27, 2025) added a notice-and-cure step for postings made before July 27, 2027 by employers with 15 or more staff: anyone can send written notice, and if the employer fixes the posting within five business days of receiving it, no penalty or damages can be awarded for that posting. RangePledge borrows that shape as a voluntary promise with money on it. The window here is 120 hours from the on-chain notice, and the width cap, finder fee and takedown rule are the sponsor's own terms, not the statute's. It is not legal advice and says nothing about whether any posting breaks any law.

What makes this a GenLayer job: "does this text state the pay for this role" is a reading question. Postings bury ranges in the last paragraph, quote a weekly stipend, list compute budgets in dollars, or say "competitive". Code can't settle that; one oracle shouldn't.

## What code decides, what the model decides

Code, reproduced exactly by every node:
- the posting comes from `boards-api.greenhouse.io/v1/boards/<board>/jobs/<id>?pay_transparency=true`; 404 means gone
- a digest over the fields that matter (title, location, offices, first_published, structured ranges, text). `updated_at` is left out, Greenhouse bumps it for internal edits
- location scope: the pledge's location keywords against the posting's location and office records
- Greenhouse's own `pay_input_ranges`: a USD range there decides the case without any model
- an empty or cut-off posting body (over 30,000 characters), a posting with no place listed at all, or a broken structured range (zero, reversed, not a number) can't be judged, so it reverts instead of reading as "no pay" or "moved away"
- grace period: postings published before the pledge can't be noticed for the first 14 days
- reading the figures out of a quoted sentence, in integer cents: closed ranges (`$90k–120k`, `90,000–120,000 USD`), fixed amounts, one-sided figures (`up to $150,000`, `$120k+`, counted as too wide), non-USD dollars (`CA$`, `A$`, or a stray `CAD` anywhere in the sentence), reversed ranges and mixed pay periods (all unclear). Two ranges in one sentence are tested one by one, never folded into one min/max
- the width rule (`max_ratio_pct`, 150 = top of range at most 1.5x the bottom), all reservations and payouts

The model answers one question, as JSON: disclosed or not, and the exact sentence that states the pay. Only a well-formed `false` with no quote, about a posting we read in full, counts as "no pay". Anything malformed, contradictory or about a cut-off posting is UNCLEAR and the transaction reverts. A "yes" has to quote the posting word for word, and code reads the figures out of that quote.

A validator re-fetches and checks the leader's whole result: exactly these fields, right types and sizes, the same digest and code-decided facts, a quote that's really in the posting and gives the same verdict and figures. Then it asks its own model. Same outcome is required, and when the verdict rests on figures, its own quote has to state the same figures. Two models agreeing "there's a range" while pointing at different numbers is a disagreement.

## Who is behind a pledge

Anyone can fund a pledge on any board, so a pledge on its own is "this address promises", not "this employer promises". `pledges_for_board(board)` lists every live pledge on the board with its sponsor address; a later pledge never hides an earlier one. To show it's the employer, whoever runs the board puts `board_token(pledge_id)` in the Greenhouse board's intro text and anyone calls `verify_board`. Validators read the board, no model involved. The token has to match whole (pledge 1's token doesn't verify pledge 10). Greenhouse only lets a board's site admins edit that intro, so a verified pledge means the board's admin vouched for it at verification time; removing the token later doesn't unset the flag. Verified pledges are listed first, with the board name Greenhouse shows; unverified ones only carry the company name the sponsor typed, labelled as such.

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
pytest                                                   # 73 direct-mode tests
RANGE_PLEDGE_LIVE=1 pytest tests/direct/test_live_greenhouse.py -s   # opt-in: real Greenhouse, model mocked
```

`test_demo_run_upheld_cured_and_payouts_add_up` is the Studio run done locally: 10-minute cure window, one posting left as is (UPHELD), one fixed inside the window (CURED), exit, then every party withdraws and the transfers add up to the bond.

## Limits

- Greenhouse only. Lever and Ashby have similar public APIs; adding one means another fetch-and-normalise function.
- A cure has to be confirmed by a transaction inside the window, judged by the transaction's timestamp. If Greenhouse, the validators' models or the network are unavailable for the whole window, the employer can't confirm and the notice is upheld. That is the deal: no cure seen in time means the finder is paid. Don't leave the confirmation to the last hour.
- Moving a posting's location outside the pledge counts as a cure. It is recorded as OUT_OF_SCOPE, separate from a real fix, so anyone reading the record can tell the two apart.
- Location matching is keyword matching on Greenhouse's location and office fields. A structured range is taken as the posting's pay without checking which office it was written for.

MIT licensed.
