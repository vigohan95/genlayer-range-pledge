"""Record real Greenhouse job-board responses used by the tests.

Run from the repo root: python scripts/record_fixtures.py
Each fixture is the raw JSON body the contract would fetch, saved as-is.
"""

import json
import pathlib
import urllib.request

OUT = pathlib.Path(__file__).resolve().parent.parent / "tests" / "fixtures"

# (board, job id, why it is in the test set)
POSTINGS = [
    ("airbnb", 8385577, "structured pay range in the API (pay_input_ranges)"),
    ("reddit", 8433854, "range only in the posting text"),
    ("stripe", 8138044, "US posting whose API copy carries no pay figure"),
    ("anthropic", 5183044008, "fixed weekly stipend, not a range"),
]


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    index = []
    for board, job_id, why in POSTINGS:
        url = f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs/{job_id}?pay_transparency=true"
        with urllib.request.urlopen(url, timeout=30) as r:
            body = r.read()
        name = f"gh_{board}_{job_id}.json"
        (OUT / name).write_bytes(body)
        index.append({"board": board, "job_id": job_id, "file": name, "url": url, "why": why})
        print(name, len(body))
    (OUT / "index.json").write_text(json.dumps(index, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
