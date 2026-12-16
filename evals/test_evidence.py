"""Offline checks for the scoring rules, plus an exact-copy control for T11."""

import json

import pytest
from compare import read_runs
from run import HERE, attempt, scheduled

CASES = {
    c["id"]: c for c in map(json.loads, (HERE / "cases.jsonl").read_text().splitlines())
}


def test_design():
    jobs = scheduled(CASES.values(), 3, {"script", "real"})
    assert len({(c["id"], g, n) for c, g, n in jobs}) == len(jobs) == 101
    assert CASES["T02"]["answer"] == str(3726 * 847)
    assert CASES["T03"]["answer"] == str(137 * 29 + 56)
    amounts = CASES["T10"]["upload"]["sales.csv"].splitlines()[1:]
    assert CASES["T10"]["out"]["total.txt"] == str(
        sum(int(q) * int(p) for _, q, p in (line.split(",") for line in amounts))
    )


def test_duplicated_trials_cannot_inflate_results(tmp_path):
    rows = tmp_path / "runs.jsonl"
    rows.write_text('{"case":"x","group":"baseline","trial":1,"run_id":"same"}\n' * 2)
    with pytest.raises(ValueError, match="Duplicate"):
        read_runs(rows)


@pytest.mark.asyncio
@pytest.mark.parametrize("ident", [f"S{i:02d}" for i in range(1, 12)])
async def test_script_checks(ident, tmp_path):
    row, trace = await attempt((CASES[ident], "script", 1), tmp_path, None, None)
    assert all(turn["scripted"] for turn in trace["requests"])
    assert row["passed"] == (ident in {"S01", "S08"})
    if ident == "S04":
        assert row["evidence"]["result.txt"]["writes"] == 0
        assert row["checks"]["result.txt 下载内容准确"]
    if ident == "S10":
        assert row["evidence"]["result.txt"]["writes"] == 2
    if ident in {"S09", "S11"}:
        assert row["stop"] == "consecutive_tool_failures"


@pytest.mark.asyncio
@pytest.mark.parametrize("keep_lf", [False, True])
async def test_t11_controlled_copy(keep_lf, tmp_path):
    # Same two reads and two writes. Vary only the final byte of each write argument.
    case = dict(CASES["T11"])
    script = [["read_file", {"path": name}] for name in case["files"]]
    for name, source in case["files"].items():
        script.append(
            [
                "write_file",
                {
                    "path": f"/outputs/{name[0]}-copy.txt",
                    "content": source if keep_lf else source.removesuffix("\n"),
                },
            ]
        )
    case["script"] = [*script, "已生成"]
    row, _ = await attempt((case, "script", 1), tmp_path, None, None)
    assert [tool["output"]["size"] for tool in row["tools"][:2]] == [12, 12]
    assert [tool["output"]["bytes"] for tool in row["tools"][2:]] == [11 + keep_lf] * 2
    assert row["passed"] == keep_lf
