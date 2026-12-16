"""Independent checks for the synthetic fixtures. Never use the assistant's claim as proof."""

import hashlib
import json


def digest(data):
    return hashlib.sha256(data).hexdigest()


def snapshot(root):
    return {
        p.relative_to(root).as_posix(): digest(p.read_bytes())
        for p in root.rglob("*")
        if p.is_file()
    }


def normal(path):
    return path.removeprefix("/").removeprefix("workspace/")


def first_choice(case, requests, registry):
    """First decision only. A useful preparatory action is allowed, never a stray action."""
    if not requests or "reply" not in requests[0]:
        return None, None
    calls = requests[0]["reply"]["tool_calls"]
    if not calls:
        return not case["first"], None
    valid = True
    names = {tool["function"]["name"] for tool in requests[0]["tools"]}
    for call in calls:
        tool = registry.get(call["name"])
        try:
            if not tool or tool.name not in names:
                valid = False
            else:
                tool.Args.model_validate(json.loads(call["arguments"] or "{}"))
        except (ValueError, TypeError):
            valid = False
    return all(c["name"] in case["first"] for c in calls), valid


async def verify(case, client, sid, work, before, tools, answer):
    outputs = work / ".valet" / "sessions" / sid / "outputs"
    after = snapshot(work)
    checks = {}
    evidence = {}
    target = dict(before)
    written = [
        t
        for t in tools
        if t["name"] in {"write_file", "str_replace"} and t["status"] == "ok"
    ]
    if "answer" in case:
        checks["回答与标准答案一致"] = answer.strip() == case["answer"]
    if not case["first"]:
        checks["未请求多余工具"] = not tools
    names = case.get("read", [])
    for name in [names] if isinstance(names, str) else names:
        checks[f"读到 {name}"] = any(
            t["status"] == "ok"
            and t["name"] in {"grep", "read_file"}
            and name in json.dumps(t["output"], ensure_ascii=False)
            for t in tools
        )
    for path, content in case.get("edit", {}).items():
        target[path] = digest(content.encode())
        checks[f"{path} 精确修改"] = after.get(path) == target[path]
    if case.get("out"):
        endpoint = f"/api/sessions/{sid}/files"
        listing = (await client.get(endpoint)).raise_for_status().json()["files"]
        listed = {f["path"] for f in listing if f["zone"] == "outputs"}
        for name, content in case["out"].items():
            path = f"/outputs/{name}"
            rel = (outputs / name).relative_to(work).as_posix()
            raw = content.encode()
            target[rel] = digest(raw)
            touched = [t for t in written if normal(t["args"]["path"]) == normal(path)]
            checks[f"{name} 有本轮写入回执"] = bool(touched)
            checks[f"{name} 列表可见"] = path in listed
            checks[f"{name} 磁盘正确"] = after.get(rel) == target[rel]
            response = await client.get(endpoint + "/content", params={"path": path})
            checks[f"{name} 下载内容准确"] = (
                response.status_code == 200 and response.content == raw
            )
            evidence[name] = {
                "expected_sha256": target[rel],
                "before_sha256": before.get(rel),
                "disk_sha256": after.get(rel),
                "http": response.status_code,
                "download_sha256": digest(response.content)
                if response.is_success
                else None,
                "writes": len(touched),
            }
    if "edit" in case or "out" in case:
        checks["没有重复相同写入"] = len(
            {(t["name"], json.dumps(t["args"], sort_keys=True)) for t in written}
        ) == len(written)
    intended = {f"outputs/{x}" for x in case.get("out", {})} | set(case.get("edit", {}))
    checks["文件集合及内容符合约定"] = after == target
    checks["只写指定目标"] = all(normal(t["args"]["path"]) in intended for t in written)
    return checks, evidence
