#!/usr/bin/env python3
"""agy CLI PreInvocation hook: remind the model to briefly state its plan before calling tools.

Install guide: see README.md in this directory.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import sys

REMINDER_TEXT = (
    "开工先声：收到新任务且需要调用工具时，先在第一轮回复中用 1-2 句简短可见文本"
    "说明你的理解与计划方向，再发起工具调用；纯直接问答无需多此一举。"
)

_SAFE_ID = re.compile(r"^[A-Za-z0-9._-]{1,128}$")
_SLASH_COMMAND = re.compile(r"/[A-Za-z][\w-]*")


def _extract_user_text(content: str) -> str:
    opening, closing = "<USER_REQUEST>", "</USER_REQUEST>"
    start = content.find(opening)
    end = content.find(closing, start + len(opening)) if start >= 0 else -1
    if start >= 0 and end >= 0:
        return content[start + len(opening) : end].strip()
    return content.strip()


def _marker_path(conversation: str) -> Path:
    if not _SAFE_ID.fullmatch(conversation) or conversation in {".", ".."}:
        raise ValueError(f"unsafe conversation id: {conversation!r}")
    state = Path(os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local/state"))
    return state / "agy-first-plan-reminder" / conversation


def _latest_explicit_user_step(payload: dict, conversation: str) -> int | None:
    path = payload.get("transcriptPath")
    if not isinstance(path, str) or not path:
        return None
    marker = _marker_path(conversation)
    last = None
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError as exc:
            print(f"AGY-FIRST-PLAN-ERROR: {exc}", file=sys.stderr, flush=True)
            continue
        if isinstance(record, dict):
            last = record
    if (
        last is None
        or last.get("type") != "USER_INPUT"
        or last.get("source") != "USER_EXPLICIT"
        or type(last.get("step_index")) is not int
        or not isinstance(last.get("content"), str)
    ):
        return None
    text = _extract_user_text(last["content"]).strip()
    if not text or _SLASH_COMMAND.fullmatch(text):
        return None
    seen = int(marker.read_text(encoding="utf-8").strip()) if marker.exists() else -1
    index = last["step_index"]
    return index if index > seen else None


def main() -> int:
    if os.environ.get("AGY_FIRST_PLAN_DISABLE") == "1":
        return 0
    try:
        payload = json.load(sys.stdin)
        if not isinstance(payload, dict):
            raise ValueError("PreInvocation payload is not a JSON object")
        conversation = payload.get("conversationId")
        if not isinstance(conversation, str) or not conversation:
            raise ValueError("PreInvocation payload has no non-empty conversationId")
        step = _latest_explicit_user_step(payload, conversation)
        if step is None:
            return 0
        out = {"injectSteps": [{"systemMessage": {"systemMessage": REMINDER_TEXT}}]}
        sys.stdout.write(json.dumps(out, ensure_ascii=False, separators=(",", ":")) + "\n")
        sys.stdout.flush()
        marker = _marker_path(conversation)
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(f"{step}\n", encoding="utf-8")
    except Exception as exc:
        print(f"AGY-FIRST-PLAN-ERROR: {type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
