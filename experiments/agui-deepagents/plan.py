"""Turn a model reply into an editable plan, or decide the task can run directly."""

import re

from fastapi import HTTPException

PLAN_LIMIT = 6
STEP_LIMIT = 200


DIRECT = {"direct", "直接"}


def parse_plan(raw: str, question: str) -> list[str]:
    text = (raw or "").strip()
    if not text or text.lower() in DIRECT:
        return []
    # A short one-line reply is an answer, not a plan.
    if len(question.strip()) <= 16 and "\n" not in text:
        return []
    steps = []
    for line in text.splitlines():
        line = re.sub(r"^\s*(?:[-*•]+|\d+[.)、])\s*", "", line).strip()
        if not line or line.lower() in DIRECT or line in {"计划", "执行计划"}:
            continue
        steps.append(line[:STEP_LIMIT])
        if len(steps) >= PLAN_LIMIT:
            break
    return steps


def accepted_plan(raw) -> list[str]:
    if raw is None:
        return []
    if (
        not isinstance(raw, list)
        or len(raw) > PLAN_LIMIT
        or not all(isinstance(step, str) and len(step.strip()) <= STEP_LIMIT for step in raw)
    ):
        raise HTTPException(422, "计划无效")
    return [step.strip() for step in raw if step.strip()]
