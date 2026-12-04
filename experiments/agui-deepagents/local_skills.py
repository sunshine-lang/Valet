"""SKILL.md files Deep Agents can be given for one turn.

The files live in the repository. The experiment reads them itself.
"""

import hashlib
import os
import re
from pathlib import Path

from fastapi import HTTPException

_NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


def _repo_skills(kind: str) -> Path:
    return Path(__file__).resolve().parents[2] / "skills" / kind


def builtin_root() -> Path:
    return _repo_skills("builtin")


def market_root() -> Path:
    raw = os.getenv("LAB_MARKET_SKILLS", "").strip()
    if raw:
        return Path(raw)
    return _repo_skills("market")


def user_root() -> Path | None:
    raw = os.getenv("LAB_USER_SKILLS", "").strip()
    if raw:
        return Path(raw)
    return None


def list_skills():
    """Market files are selectable. A builtin or user skill with the same name wins."""
    found = {}
    for source, root in (
        ("market", market_root()),
        ("builtin", builtin_root()),
        ("user", user_root()),
    ):
        if root is None or not root.is_dir():
            continue
        for directory in sorted(root.iterdir()):
            skill = _load(directory, source)
            if skill is not None:
                found[skill["name"]] = skill
    return sorted(found.values(), key=lambda item: (item["source"], item["name"]))


def select_skills(names):
    if (
        not isinstance(names, list)
        or len(names) > 32
        or not all(
            isinstance(name, str) and len(name) <= 64 and _NAME.fullmatch(name)
            for name in names
        )
    ):
        raise HTTPException(422, "无效的本轮技能名称")
    catalog = {item["name"]: item for item in list_skills()}
    chosen = []
    for name in dict.fromkeys(names):
        skill = catalog.get(name)
        if skill is None:
            raise HTTPException(422, f"技能不存在：{name}")
        chosen.append(
            {
                "name": name,
                "body": skill["body"],
                "sha256": hashlib.sha256(skill["body"].encode()).hexdigest(),
            }
        )
    return chosen


def _load(directory: Path, source: str):
    document = directory / "SKILL.md"
    if not directory.is_dir() or not document.is_file():
        return None
    try:
        text = document.read_text(encoding="utf-8")
    except OSError:
        return None
    if not text.startswith("---"):
        return None
    end = text.find("\n---", 3)
    if end < 0:
        return None
    meta = {}
    for line in text[3:end].splitlines():
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        meta[key.strip()] = value.strip().strip("\"'")
    name = meta.get("name", "")
    description = meta.get("description", "")
    if not _NAME.fullmatch(name) or len(name) > 64 or name != directory.name:
        return None
    if not description or len(description) > 1024:
        return None
    return {
        "name": name,
        "title": meta.get("title") or name,
        "description": description,
        "body": text[end + 4 :].strip(),
        "source": source,
        "installed": True,
    }
