"""Recompute the synthetic book's demo snapshots by invoking the same graph as the API."""
import gzip
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
os.environ["AI_PROVIDER"] = "local"
from app.synthetic import ASSETS, EVIDENCE, evidence_record, scenario_context, scenario_labels, synthetic_claims
from app.workflow import analyze


def main():
    book = list(synthetic_claims())
    files = {book[i]["id"]: evidence_record(i, book[i]["id"]) for i in EVIDENCE}
    context = scenario_context(book, files)
    reports = {}
    for i, c in enumerate(book):
        key = c["id"]
        reports[key] = analyze(c, [files[key]] if key in files else [], context(c))
        if i < 4 or i % 200 == 0:
            print(key, reports[key]["score"], reports[key]["level"], flush=True)
    expected = ["Low", "Medium", "High", "Critical"]
    actual = [reports[c["id"]]["level"] for c in book[:4]]
    if actual != expected:
        raise ValueError(f"Scenario regression: expected {expected}, observed {actual}")
    destination = ASSETS / "reports.json.gz"
    tmp = destination.with_suffix(".tmp")
    with gzip.open(tmp, "wt", encoding="utf-8") as out:
        json.dump(reports, out, separators=(",", ":"), ensure_ascii=False, default=str)
    tmp.replace(destination)
    (ASSETS / "scenario_labels.json").write_text(json.dumps(scenario_labels(), indent=2) + "\n")


if __name__ == "__main__":
    main()
