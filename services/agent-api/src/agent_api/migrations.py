"""旧工作台的原地升级。只在启动时运行，不依赖模型或会话状态。"""

from sqlalchemy import Connection, inspect, select, text, update

from agent_api.models import AgentConfig

# 旧库可能只完成了部分升级。逐表补缺，不能从另一张表推断升级进度。
_ADDITIONS = {
    "messages": {
        "reasoning": "TEXT", "attachments": "JSON", "skill_names": "JSON", "feedback": "JSON",
    },
    "chat_sessions": {
        "permission_grants": "JSON",
        "permission_mode": "VARCHAR(16) DEFAULT 'assist'",
    },
    "scheduled_tasks": {
        "second": "INTEGER DEFAULT 0",
        "weekdays": "JSON",
        "once_on": "VARCHAR(10)",
    },
}

# 固定每次发布时增加的工具名，不能让后续新增工具改变旧版本的升级行为。
_TOOL_UPGRADES = {
    "file_tools_seeded": ("ls", "read_file", "write_file", "str_replace", "glob", "grep"),
    "read_skill_seeded": ("read_skill",),
    "create_skill_seeded": ("create_skill",),
    "harness_tools_seeded": ("glob", "grep", "web_fetch", "exec_command", "process"),
}


def _upgrade_config(conn: Connection) -> None:
    stored = conn.scalar(select(AgentConfig.data).where(AgentConfig.id == 1))
    if stored is None:
        return
    data = dict(stored)
    if "stream_idle_s" not in data and data.get("run_timeout_s") == 120:
        data["run_timeout_s"] = 900

    # 早期 Harness 只保存最后一个标记。此时空列表也是用户明确的选择。
    if not data.get("harness_tools_seeded") and "enabled_tools" in data:
        enabled = list(data["enabled_tools"])
        for flag, names in _TOOL_UPGRADES.items():
            if not data.get(flag):
                enabled.extend(names)
        data["enabled_tools"] = list(dict.fromkeys(enabled))
    data.update(dict.fromkeys(_TOOL_UPGRADES, True))
    if data != stored:
        conn.execute(update(AgentConfig).where(AgentConfig.id == 1).values(data=data))


def upgrade(conn: Connection) -> None:
    inspector = inspect(conn)
    columns = {t: {c["name"] for c in inspector.get_columns(t)} for t in _ADDITIONS}
    for table, additions in _ADDITIONS.items():
        for name, definition in additions.items():
            if name not in columns[table]:
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {definition}"))

    if "notify_wechat" in columns["scheduled_tasks"]:
        if conn.dialect.name == "sqlite" and conn.dialect.server_version_info < (3, 35):
            raise RuntimeError("升级旧定时任务需要 SQLite 3.35 或更高版本，请先更新运行环境。")
        # 旧列为 NOT NULL 且没有数据库默认值，直接移除 ORM 映射会导致新建任务失败。
        # 保留旧值供核查，归档表重名时让整次升级回滚，绝不覆盖已有归档。
        if conn.scalar(text("SELECT 1 FROM scheduled_tasks LIMIT 1")):
            conn.execute(text(
                "CREATE TABLE valet_legacy_wechat AS "
                "SELECT id, notify_wechat FROM scheduled_tasks"
            ))
        conn.execute(text("ALTER TABLE scheduled_tasks DROP COLUMN notify_wechat"))

    _upgrade_config(conn)
