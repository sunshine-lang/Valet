"""Check a complete SPIKE-001 batch against the actual model envelopes and local receipts."""

import argparse
import json
from collections import Counter
from pathlib import Path

from compare import read_runs
from grade import digest, normal
from run import DESCRIPTIONS, FEEDBACK, HERE, LOCAL, SMALL, isolated_registry, scheduled


def audit(folder, repeat):
    cases = [json.loads(s) for s in (HERE / "cases.jsonl").read_text().splitlines()]
    by_id = {c["id"]: c for c in cases}
    rows = read_runs(folder / "runs.jsonl")
    expected = {
        (c["id"], g, n) for c, g, n in scheduled(cases, repeat, {"script", "real"})
    }
    observed = {(r["case"], r["group"], r["trial"]) for r in rows}
    assert expected == observed, (expected - observed, observed - expected)
    assert rows[0]["suite"] == digest(
        b"".join((HERE / f).read_bytes() for f in ("cases.jsonl", "run.py", "grade.py"))
    )
    registry = isolated_registry()
    counts = Counter()
    for row in rows:
        c, group = by_id[row["case"]], row["group"]
        record = json.loads((folder / (row["run_id"] + ".json")).read_text())
        assert all(record[k] == value for k, value in row.items())
        assert row["passed"] == all(row["checks"].values())
        defs = {
            s["function"]["name"]: s["function"]
            for s in registry.schemas(registry.names())
        }
        if group in DESCRIPTIONS:
            name = "write_file" if group == "write_hint" else "read_file"
            defs[name]["description"] += DESCRIPTIONS[group]
        enabled = {"pool3": SMALL, "pool8": LOCAL}.get(group, set(defs))
        reqs = record["requests"]
        assert reqs[0]["messages"][-1]["content"].startswith(row["prompt"])
        assert row["tool_count"] == len(enabled)
        assert len(reqs) == row["calls"]
        for req in reqs:
            expected_tools = [v for k, v in defs.items() if k in enabled]
            if req["tools"] or group != "script":
                assert [t["function"] for t in req["tools"]] == expected_tools
            if not req["scripted"] and "reply" in req:
                counts["provider_replies"] += 1
                assert req["reply"]["model"] == row["model"]
        if group in FEEDBACK:
            assert reqs[0]["scripted"] and not reqs[1]["scripted"]
            shown = json.loads(reqs[1]["messages"][-1]["content"])
            assert shown["message"] == FEEDBACK[group]
            if len(row["tools"]) > 1:
                retry = row["tools"][1]
                if (
                    retry["name"] == "read_file"
                    and retry["status"] == "ok"
                    and retry["args"]["offset"] == 1
                ):
                    counts["first_repair"] += 1
        if group == "named" and any(t["name"] == c["named"] for t in row["tools"]):
            counts["named_tool_used"] += 1
        for tool in row["tools"]:
            if tool["status"] == "ok":
                assert tool["name"] in LOCAL and tool["name"] in enabled
        if row["source"] == "live":
            first = reqs[0]["reply"]["tool_calls"]
            assert all(t["name"] in enabled for t in first)
            if row["passed"]:
                for name in (
                    [c["read"]] if isinstance(c.get("read"), str) else c.get("read", [])
                ):
                    content = c.get("files", {}).get(
                        name, c.get("upload", {}).get(name)
                    )
                    assert read_evidence(row["tools"], name, content), (
                        row["run_id"],
                        name,
                    )
        for name, content in c.get("out", {}).items():
            proof = row["evidence"][name]
            required = digest(content.encode())
            assert proof["expected_sha256"] == required
            if row["passed"]:
                assert proof["http"] == 200 and proof["writes"] > 0
                assert proof["disk_sha256"] == proof["download_sha256"] == required
        counts["records"] += 1
    return dict(counts)


def read_evidence(tools, name, source):
    for tool in tools:
        if tool["status"] != "ok":
            continue
        out = tool["output"]
        if (
            tool["name"] == "read_file"
            and normal(out["path"])
            in (
                name,
                "uploads/" + name,
            )
            and out["content"]
            and out["content"] in source
        ):
            return True
        if tool["name"] == "grep":
            for m in out["matches"]:
                if normal(m["path"]) == name and any(
                    x["text"] and x["text"] in source for x in m["context"]
                ):
                    return True
    return False


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--repeat", type=int, default=3)
    if not __debug__:
        raise SystemExit("Run without -O to enable evidence checks")
    args = parser.parse_args()
    print(audit(args.folder, args.repeat))
