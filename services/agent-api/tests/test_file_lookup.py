"""T11 文件查找与访问边界：受限项目查找、目录枚举、会话隔离与拒绝用例。"""

import base64
import uuid

import httpx
import pytest
from conftest import new_session

from agent_api import file_lookup


@pytest.fixture
def root(tmp_path):
    path = tmp_path / "workspaces"
    path.mkdir(parents=True, exist_ok=True)
    return path


def put(root, relative, text=""):
    target = root / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    return target


async def upload(client, session_id, name, content):
    payload = base64.b64encode(content.encode()).decode()
    resp = await client.post(
        f"/api/sessions/{session_id}/messages",
        json={
            "content": "查看附件",
            "attachments": [
                {"name": name, "media_type": "text/plain", "data_base64": payload}
            ],
        },
    )
    assert resp.status_code == 200, resp.text
    return resp


async def test_search_before_first_send_lists_project_without_creating_session(
    client, root, fake_llm
):
    put(root, "review.md", "# 评审")
    put(root, "docs/review-guide.md", "指南")
    put(root, "review-assets/cover.txt", "封面")
    put(root, ".env", "SECRET=1")
    put(root, ".git/config", "[core]")
    put(root, "node_modules/pkg/review.js", "依赖")
    put(root, "private.key", "密钥")
    put(root, ".valet/sessions/other/uploads/review-secret.md", "其他会话")
    (root / "linked-review.md").symlink_to(root / "review.md")

    sessions_dir = root / ".valet" / "sessions"
    existing_dirs = sorted(path.name for path in sessions_dir.iterdir())
    sessions_before = (await client.get("/api/sessions")).json()
    runs_before = (await client.get("/api/runs")).json()["total"]

    resp = await client.get("/api/files/search", params={"q": "review"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["intent"] == "files"
    assert data["zones"] == ["workspace"]
    assert data["session_id"] is None
    assert data["truncated"] is False

    paths = {item["path"] for item in data["items"]}
    assert {
        "/workspace/review.md",
        "/workspace/docs/review-guide.md",
        "/workspace/review-assets",
    } <= paths
    assert "/workspace/review-assets/cover.txt" in paths
    for item in data["items"]:
        assert item["zone"] == "workspace"
        assert item["session_id"] is None
    directory = next(item for item in data["items"] if item["path"] == "/workspace/review-assets")
    assert directory["kind"] == "dir" and directory["size"] == 0
    joined = " ".join(paths)
    for hidden in (".env", ".git", "node_modules", "private.key", "linked-review", ".valet"):
        assert hidden not in joined

    by_path = (await client.get("/api/files/search", params={"q": "docs/review"})).json()
    assert [item["path"] for item in by_path["items"]] == ["/workspace/docs/review-guide.md"]

    secret = (await client.get("/api/files/search", params={"q": "secret"})).json()
    assert secret["items"] == []
    assert secret["total"] == 0

    # 首发前只读查找：不建会话、不写运行、不请求模型、不在磁盘上创建会话目录。
    assert (await client.get("/api/sessions")).json() == sessions_before
    assert (await client.get("/api/runs")).json()["total"] == runs_before
    assert fake_llm.requests == []
    assert sorted(path.name for path in sessions_dir.iterdir()) == existing_dirs


async def test_search_distinguishes_same_name_and_scopes_session_files(client, root):
    put(root, "report.md", "项目报告")
    sid = await new_session(client)
    await upload(client, sid, "report.md", "上传报告")
    put(root, f".valet/sessions/{sid}/outputs/report.md", "生成报告")
    put(root, f".valet/sessions/{sid}/uploads/ghost-report.md", "未收件")
    other = await new_session(client)
    await upload(client, other, "only-b.md", "B 的上传")
    put(root, f".valet/sessions/{other}/outputs/only-b-out.md", "B 的产物")
    put(root, f".valet/sessions/{other}/outputs/report.md", "B 的报告")

    resp = await client.get("/api/files/search", params={"q": "report", "session_id": sid})
    assert resp.status_code == 200
    data = resp.json()
    assert data["zones"] == ["workspace", "uploads", "outputs"]
    rows = [(item["zone"], item["path"], item["session_id"]) for item in data["items"]]
    assert rows == [
        ("workspace", "/workspace/report.md", None),
        ("uploads", "/uploads/report.md", sid),
        ("outputs", "/outputs/report.md", sid),
    ]
    assert not any("ghost" in item["path"] or "only-b" in item["path"] for item in data["items"])

    ghost = (await client.get("/api/files/search", params={"q": "ghost", "session_id": sid}))
    assert ghost.json()["items"] == []
    other_only = (
        await client.get("/api/files/search", params={"q": "only-b", "session_id": sid})
    ).json()
    assert other_only["items"] == []
    pre_session = (await client.get("/api/files/search", params={"q": "only-b"})).json()
    assert pre_session["items"] == []
    visible = (
        await client.get("/api/files/search", params={"q": "only-b", "session_id": other})
    ).json()
    assert [item["path"] for item in visible["items"]] == [
        "/uploads/only-b.md",
        "/outputs/only-b-out.md",
    ]

    # 同名文件按规范化路径指向各自内容。
    async def body(session, path):
        got = await client.get(f"/api/sessions/{session}/files/content", params={"path": path})
        assert got.status_code == 200, path
        return got.content.decode()

    assert await body(sid, "/workspace/report.md") == "项目报告"
    assert await body(sid, "/uploads/report.md") == "上传报告"
    assert await body(sid, "/outputs/report.md") == "生成报告"
    assert await body(other, "/outputs/report.md") == "B 的报告"


async def test_workspace_paths_never_collide_with_session_zone_aliases(client, root):
    # 项目本身也可以有 uploads/ 和 outputs/；它们不能与会话别名共用一个路径。
    put(root, "uploads/same.txt", "PROJECT UPLOAD")
    put(root, "outputs/same.txt", "PROJECT OUTPUT")
    sid = await new_session(client)
    await upload(client, sid, "same.txt", "SESSION UPLOAD")
    put(root, f".valet/sessions/{sid}/outputs/same.txt", "SESSION OUTPUT")

    data = (
        await client.get("/api/files/search", params={"q": "same.txt", "session_id": sid})
    ).json()
    rows = [(item["zone"], item["path"]) for item in data["items"]]
    assert rows == [
        ("workspace", "/workspace/outputs/same.txt"),
        ("workspace", "/workspace/uploads/same.txt"),
        ("uploads", "/uploads/same.txt"),
        ("outputs", "/outputs/same.txt"),
    ]
    assert len({path for _, path in rows}) == 4

    expected = {
        "/workspace/uploads/same.txt": "PROJECT UPLOAD",
        "/workspace/outputs/same.txt": "PROJECT OUTPUT",
        "/uploads/same.txt": "SESSION UPLOAD",
        "/outputs/same.txt": "SESSION OUTPUT",
    }
    for path, content in expected.items():
        response = await client.get(
            f"/api/sessions/{sid}/files/content", params={"path": path}
        )
        assert response.status_code == 200, path
        assert response.content.decode() == content

    for zone in ("uploads", "outputs"):
        project = (
            await client.get(
                "/api/files/browse",
                params={"path": f"/workspace/{zone}", "session_id": sid},
            )
        ).json()
        assert project["zone"] == "workspace"
        assert project["path"] == f"/workspace/{zone}"
        assert [entry["path"] for entry in project["entries"]] == [
            f"/workspace/{zone}/same.txt"
        ]

        session = (
            await client.get(
                "/api/files/browse", params={"path": f"/{zone}", "session_id": sid}
            )
        ).json()
        assert session["zone"] == zone
        assert session["path"] == f"/{zone}"
        assert [entry["path"] for entry in session["entries"]] == [f"/{zone}/same.txt"]

    pre_session = (await client.get("/api/files/search", params={"q": "same.txt"})).json()
    assert [item["path"] for item in pre_session["items"]] == [
        "/workspace/outputs/same.txt",
        "/workspace/uploads/same.txt",
    ]
    project_before_send = (
        await client.get("/api/files/browse", params={"path": "/workspace/uploads"})
    ).json()
    assert project_before_send["zone"] == "workspace"
    assert [entry["path"] for entry in project_before_send["entries"]] == [
        "/workspace/uploads/same.txt"
    ]


async def test_search_and_browse_reject_unknown_session_without_creating(client, root):
    put(root, "note.md", "x")
    before = (await client.get("/api/sessions")).json()
    missing = str(uuid.uuid4())
    for path, params in (
        ("/api/files/search", {"q": "note", "session_id": missing}),
        ("/api/files/browse", {"path": "/", "session_id": missing}),
        ("/api/files/browse", {"path": "/uploads", "session_id": missing}),
    ):
        resp = await client.get(path, params=params)
        assert resp.status_code == 404, (path, params)
        assert resp.json()["detail"] == "会话不存在"
    assert (await client.get("/api/sessions")).json() == before


async def test_url_like_query_returns_intent_without_network(client, root, monkeypatch, fake_llm):
    put(root, "example.com.md", "本地文件")
    async def forbidden(*args, **kwargs):
        raise AssertionError("输入网址后不应发起网络访问")

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", forbidden)
    url = "https://example.com/example.com.md"
    resp = await client.get("/api/files/search", params={"q": url})
    assert resp.status_code == 200
    data = resp.json()
    assert data["intent"] == "url"
    assert data["query"] == url
    assert data["items"] == []
    assert data["total"] == 0
    assert data["scanned"] == 0
    assert data["truncated"] is False
    assert fake_llm.requests == []


async def test_browse_lists_project_directories_and_hides_restricted(client, root):
    put(root, "README.md", "说明")
    put(root, "docs/guide.md", "指南")
    put(root, "docs/deep/note.md", "深入")
    put(root, ".env", "SECRET=1")
    put(root, "node_modules/pkg/a.js", "依赖")
    put(root, ".valet/sessions/other/uploads/private.md", "其他会话")
    (root / "linked.md").symlink_to(root / "README.md")

    resp = await client.get("/api/files/browse")
    assert resp.status_code == 200
    data = resp.json()
    assert data["path"] == "/workspace"
    assert data["zone"] == "workspace"
    assert data["session_id"] is None
    names = [entry["name"] for entry in data["entries"]]
    assert names[0] == "docs"
    assert "README.md" in names
    for hidden in (".env", ".valet", "node_modules", "linked.md"):
        assert hidden not in names
    docs = next(entry for entry in data["entries"] if entry["name"] == "docs")
    assert docs == {
        "name": "docs",
        "path": "/workspace/docs",
        "zone": "workspace",
        "kind": "dir",
        "size": 0,
        "session_id": None,
    }
    nested = (await client.get("/api/files/browse", params={"path": "/docs"})).json()
    assert [entry["name"] for entry in nested["entries"]] == ["deep", "guide.md"]
    assert nested["entries"][1]["path"] == "/workspace/docs/guide.md"
    alias = (await client.get("/api/files/browse", params={"path": "/workspace/docs"})).json()
    assert alias["path"] == "/workspace/docs"
    slash = (await client.get("/api/files/browse", params={"path": "/workspace"})).json()
    assert slash["path"] == "/workspace"


async def test_browse_session_zones_show_only_accepted_uploads(client, root):
    sid = await new_session(client)
    await upload(client, sid, "note.txt", "你好")
    put(root, f".valet/sessions/{sid}/uploads/ghost.txt", "未收件")
    put(root, f".valet/sessions/{sid}/outputs/out.md", "产物")
    other = await new_session(client)
    put(root, f".valet/sessions/{other}/outputs/b.md", "其他会话")

    uploads = (
        await client.get("/api/files/browse", params={"path": "/uploads", "session_id": sid})
    ).json()
    assert uploads["path"] == "/uploads"
    assert uploads["zone"] == "uploads"
    assert uploads["session_id"] == sid
    assert [entry["path"] for entry in uploads["entries"]] == ["/uploads/note.txt"]
    assert uploads["entries"][0]["session_id"] == sid
    assert uploads["entries"][0]["kind"] == "file"

    outputs = (
        await client.get("/api/files/browse", params={"path": "/outputs", "session_id": sid})
    ).json()
    assert outputs["path"] == "/outputs"
    assert outputs["zone"] == "outputs"
    assert [entry["path"] for entry in outputs["entries"]] == ["/outputs/out.md"]


async def test_browse_rejects_traversal_secrets_and_other_sessions(client, root):
    sid = await new_session(client)
    other = await new_session(client)
    put(root, "README.md", "说明")
    put(root, ".env", "SECRET=1")
    put(root, ".valet/sessions/" + other + "/outputs/leak.md", "泄露")
    put(root, ".valet/sessions/" + sid + "/uploads/ghost.txt", "未收件")

    async def status(**params):
        resp = await client.get("/api/files/browse", params=params)
        return resp.status_code, resp.json()

    assert (await status(path="/uploads"))[0] == 403
    assert (await status(path="/outputs"))[0] == 403
    for path in (
        "/../etc",
        "/docs/../../etc",
        "/uploads/../../etc/passwd",
        "/etc/passwd",
        "/.env",
        "/workspace/.env",
        "/.valet",
        "/workspace/.valet",
        f"/workspace/.valet/sessions/{other}/outputs",
        f"/.valet/sessions/{other}/outputs",
    ):
        code, payload = await status(path=path, session_id=sid)
        assert code == 403, (path, code, payload)
        assert payload["detail"] == "该路径不可访问"
    missing = await status(path="/missing-dir")
    assert missing[0] == 404 and missing[1]["detail"] == "目录不存在"
    not_dir = await status(path="/README.md")
    assert not_dir[0] == 400 and not_dir[1]["detail"] == "不是目录"
    ghost = await status(path="/uploads/ghost.txt", session_id=sid)
    assert ghost[0] == 403


async def test_content_respects_zone_and_internal_boundaries(client, root):
    sid = await new_session(client)
    await upload(client, sid, "mine.txt", "我的附件")
    other = await new_session(client)
    await upload(client, other, "theirs.txt", "别人的附件")
    put(root, f".valet/sessions/{sid}/outputs/out.txt", "我的产物")
    put(root, f".valet/sessions/{other}/outputs/out.txt", "别人的产物")
    put(root, f".valet/sessions/{sid}/uploads/ghost.txt", "未收件")
    put(root, ".env", "SECRET=1")
    put(root, "project.md", "项目文件")

    async def content(session, path):
        return await client.get(f"/api/sessions/{session}/files/content", params={"path": path})

    assert (await content(sid, "/uploads/mine.txt")).content.decode() == "我的附件"
    assert (await content(sid, "/uploads/theirs.txt")).status_code == 404
    assert (await content(sid, "/uploads/ghost.txt")).status_code == 404
    assert (await content(sid, "/outputs/out.txt")).content.decode() == "我的产物"
    assert (await content(other, "/outputs/out.txt")).content.decode() == "别人的产物"
    assert (await content(sid, "/project.md")).content.decode() == "项目文件"
    for path in (
        f"/workspace/.valet/sessions/{other}/uploads/theirs.txt",
        f"/workspace/.valet/sessions/{other}/outputs/out.txt",
        f".valet/sessions/{other}/outputs/out.txt",
        "/workspace/.env",
        "/.env",
        "/etc/passwd",
        "/uploads/%2e%2e/%2e%2e/etc/passwd",
    ):
        assert (await content(sid, path)).status_code == 404, path

    listed = (await client.get(f"/api/sessions/{sid}/files")).json()["files"]
    paths = [item["path"] for item in listed]
    assert "/uploads/mine.txt" in paths
    assert "/uploads/ghost.txt" not in paths
    assert not any("theirs" in path or ".valet" in path for path in paths)


async def test_search_ranks_case_insensitively_and_limits(client, root):
    put(root, "guide.md", "一")
    put(root, "sub/guide.md", "二")
    put(root, "guide.md.bak", "三")
    put(root, "my-guide.md", "四")
    put(root, "notes.md", "五")
    resp = await client.get("/api/files/search", params={"q": "GUIDE.MD"})
    assert resp.status_code == 200
    data = resp.json()
    assert [item["path"] for item in data["items"]] == [
        "/workspace/guide.md",
        "/workspace/sub/guide.md",
        "/workspace/guide.md.bak",
        "/workspace/my-guide.md",
    ]
    assert data["total"] == 4
    assert data["truncated"] is False

    limited = (await client.get("/api/files/search", params={"q": "guide", "limit": 2})).json()
    assert len(limited["items"]) == 2
    assert limited["total"] >= 4
    assert limited["truncated"] is True
    assert all(
        "guide" in item["name"].casefold() or "guide" in item["path"]
        for item in limited["items"]
    )

    for params in (
        {"q": "   "},
        {"q": "x" * 201},
        {"q": "guide", "limit": 0},
        {"q": "guide", "limit": 101},
    ):
        assert (await client.get("/api/files/search", params=params)).status_code == 422


async def test_search_stops_at_scan_budget(client, root, monkeypatch):
    for index in range(5):
        put(root, f"item-{index}.txt", "内容")
    monkeypatch.setattr(file_lookup, "MAX_SCAN_ENTRIES", 2)
    data = (await client.get("/api/files/search", params={"q": "item"})).json()
    assert data["scanned"] == 2
    assert data["truncated"] is True
    assert len(data["items"]) == 2
