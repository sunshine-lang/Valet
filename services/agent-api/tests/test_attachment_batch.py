import asyncio
import base64
import io
import uuid
import zipfile
from pathlib import Path

import pytest

from agent_api.uploads import AttachmentError, save_attachment, staged_attachments
from agent_api.workspace import Workspace


def item(name, data=b"hello"):
    return {
        "name": name,
        "media_type": "application/octet-stream",
        "data_base64": base64.b64encode(data).decode(),
    }


def document():
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as package:
        package.writestr("word/document.xml", "<w:p><w:t>报告</w:t></w:p>")
    return item("report.docx", data.getvalue())


def test_plain_messages_do_not_need_a_workspace():
    with staged_attachments(None, [], allow_images=False) as records:
        assert records == []
    with pytest.raises(AttachmentError, match="文件目录"):
        with staged_attachments(None, [item("a.txt")], allow_images=False):
            pytest.fail("有附件却没有工作区")


def test_invalid_last_attachment_never_publishes_any_file(tmp_path, monkeypatch):
    workspace = Workspace.open(tmp_path, uuid.uuid4())
    old_open = Path.open

    def observe(path, *args, **kwargs):
        assert path.parent != workspace.uploads
        return old_open(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", observe)
    batch = [document(), item("invalid.txt", b"")]
    with pytest.raises(AttachmentError, match="空文件"):
        with staged_attachments(workspace, batch, allow_images=False):
            pytest.fail("无效批次不能进入数据库提交阶段")
    assert not any(p.is_file() for p in tmp_path.rglob("*"))
    assert not list(workspace.uploads.iterdir())


def test_upload_directory_cannot_redirect_writes(tmp_path):
    workspace = Workspace.open(tmp_path / "work", uuid.uuid4())
    other = tmp_path / "other"
    other.mkdir()
    workspace.uploads.rmdir()
    workspace.uploads.symlink_to(other, target_is_directory=True)
    with pytest.raises(AttachmentError, match="符号链接"):
        save_attachment(workspace, **item("a.txt"), allow_images=False)
    assert not list(other.iterdir())


def test_success_preserves_existing_names_and_extracts_text(tmp_path):
    workspace = Workspace.open(tmp_path, uuid.uuid4())
    prior = save_attachment(workspace, **item("report.docx", b"old"), allow_images=False)
    assert prior["path"] == "/uploads/report.docx"
    batch = [item("report-2.docx.txt"), document(), item("report.docx", b"new")]
    with staged_attachments(workspace, batch, allow_images=False) as records:
        assert [r["name"] for r in records] == [
            "report-2.docx.txt", "report-2.docx", "report-3.docx",
        ]
        assert records[1]["text_path"] == "/uploads/report-2.docx-2.txt"
        assert records[1]["kind"] == "text"
        assert workspace.read_text(records[1]["text_path"])["content"] == "报告"
    assert (workspace.uploads / "report.docx").read_bytes() == b"old"
    assert (workspace.uploads / "report-2.docx.txt").read_bytes() == b"hello"
    assert (workspace.uploads / "report-3.docx").read_bytes() == b"new"
    assert len(list(workspace.uploads.iterdir())) == 5


@pytest.mark.parametrize("error", [RuntimeError, asyncio.CancelledError])
def test_failed_commit_removes_only_its_batch_including_derived_files(tmp_path, error):
    workspace = Workspace.open(tmp_path, uuid.uuid4())
    with pytest.raises(error):
        with staged_attachments(workspace, [document(), item("a.txt")], allow_images=False):
            assert len(list(workspace.uploads.iterdir())) == 3
            other = save_attachment(workspace, **item("a.txt", b"other"), allow_images=False)
            assert other["name"] == "a-2.txt"
            raise error()
    assert [p.name for p in workspace.uploads.iterdir()] == ["a-2.txt"]
    assert (workspace.uploads / "a-2.txt").read_bytes() == b"other"


def test_failed_publication_cleans_original_and_prior_files(tmp_path, monkeypatch):
    workspace = Workspace.open(tmp_path, uuid.uuid4())
    old_open = Path.open

    def fail_text(path, *args, **kwargs):
        if path.name == "report.docx.txt":
            raise OSError("无法保存提取文本")
        return old_open(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", fail_text)
    with pytest.raises(OSError, match="提取文本"):
        with staged_attachments(workspace, [item("a.txt"), document()], allow_images=False):
            pytest.fail("派生文本未保存，不能提交")
    assert not list(workspace.uploads.iterdir())


def test_rollback_does_not_unlink_replacement(tmp_path):
    workspace = Workspace.open(tmp_path, uuid.uuid4())
    with pytest.raises(RuntimeError):
        with staged_attachments(workspace, [item("a.txt")], allow_images=False):
            replacement = tmp_path / "replacement.txt"
            replacement.write_bytes(b"other")
            replacement.replace(workspace.uploads / "a.txt")
            raise RuntimeError()
    assert (workspace.uploads / "a.txt").read_bytes() == b"other"
