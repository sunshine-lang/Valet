"""Summarize trials, matching comparisons by exact case and repetition number."""

import argparse
import json
from collections import Counter
from pathlib import Path
from statistics import mean, median

PAIRS = {
    "named": ("T02", "T05", "T07", "T08"),
    "pool3": ("T02", "T05", "T10"),
    "pool8": ("T02", "T05", "T10"),
    "desc_use": ("T05", "T07"),
    "desc_boundary": ("T05", "T07"),
    "write_hint": ("T11",),
    "feedback_detail": ("H01",),
    "feedback_hint": ("H01",),
}


def read_runs(path):
    rows = [json.loads(s) for s in path.read_text(encoding="utf-8").splitlines() if s]
    keys = {(r["case"], r["group"], r["trial"]) for r in rows}
    if len(keys) != len(rows) or len({r["run_id"] for r in rows}) != len(rows):
        raise ValueError("Duplicate trial or run ID")
    if len({(r["revision"], r["suite"], r["model"]) for r in rows}) != 1:
        raise ValueError("Expected one revision, one model and one suite")
    return rows


def fraction(rows, key):
    values = [r[key] for r in rows if r[key] is not None]
    return [sum(values), len(values)]


def repeated_calls(row, writes_only=False):
    calls = Counter(
        (t["name"], json.dumps(t["args"], sort_keys=True))
        for t in row["tools"]
        if not writes_only
        or (t["name"] in {"write_file", "str_replace"} and t["status"] == "ok")
    )
    return sum(count - 1 for count in calls.values())


def stats(rows):
    success = sum(r["passed"] for r in rows)
    cost = (
        None
        if any(r["cost"] is None for r in rows)
        else round(sum(r["cost"] for r in rows), 6)
    )
    return {
        "trials": len(rows),
        "passed": success,
        "first_choice": fraction(rows, "selection"),
        "first_schema_valid": fraction(rows, "first_args"),
        "stops": dict(Counter(r["stop"] for r in rows)),
        "completed_but_not_accepted": sum(
            r["status"] == "completed" and not r["passed"] for r in rows
        ),
        "repeated_calls": sum(repeated_calls(r) for r in rows),
        "repeated_identical_writes": sum(repeated_calls(r, True) for r in rows),
        "tool_errors": sum(t["status"] != "ok" for r in rows for t in r["tools"]),
        "tokens": sum(r["tokens"] for r in rows),
        "mean_tokens": round(mean(r["tokens"] for r in rows), 2),
        "median_ms": median(r["ms"] for r in rows),
        "estimated_cny": cost,
        "estimated_cny_per_success": round(cost / success, 6)
        if cost is not None and success
        else None,
    }


def summary(rows):
    by_group = {
        name: [r for r in rows if r["group"] == name]
        for name in sorted({r["group"] for r in rows})
    }
    base = by_group.get("baseline", [])
    comparisons = {}
    for variant, cases in PAIRS.items():
        control = "feedback_plain" if variant.startswith("feedback_") else "baseline"

        def index(group, cases=cases):
            return {
                (r["case"], r["trial"]): r
                for r in by_group.get(group, [])
                if r["case"] in cases
            }

        a, b = index(control), index(variant)
        common = sorted(a.keys() & b.keys())
        if not common:
            continue
        comparisons[variant] = {
            "control": control,
            "paired_cases": dict(Counter(k[0] for k in common)),
            "unmatched_trials": len(a.keys() ^ b.keys()),
            "a": stats([a[k] for k in common]),
            "b": stats([b[k] for k in common]),
            "fail_to_pass": sum(not a[k]["passed"] and b[k]["passed"] for k in common),
            "pass_to_fail": sum(a[k]["passed"] and not b[k]["passed"] for k in common),
        }
    return {
        "revision": rows[0]["revision"],
        "model": rows[0]["model"],
        "suite": rows[0]["suite"],
        "groups": {k: stats(v) for k, v in by_group.items()},
        "baseline_by_case": {
            c: stats([r for r in base if r["case"] == c])
            for c in sorted({r["case"] for r in base})
        },
        "pairs": comparisons,
        "needs_review": [
            r["run_id"] for r in rows if not r["passed"] or r["selection"] is False
        ],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, metavar="RUNS.jsonl")
    print(
        json.dumps(
            summary(read_runs(parser.parse_args().input)), ensure_ascii=False, indent=2
        )
    )
