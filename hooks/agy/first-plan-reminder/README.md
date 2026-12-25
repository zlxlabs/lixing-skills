# agy CLI「开工先声」PreInvocation Hook

解决 agy CLI 收到新任务后直接闷头调工具、不先给用户反馈的问题。

## 原理

不依赖长篇 `GEMINI.md` / system prompt（长上下文里容易衰减），而是利用 agy CLI 的 `PreInvocation` hook 做临场动态注入：

1. 每次模型调用前检查 `transcriptPath` 的最后一条记录。
2. 仅当最后一条是人工新发出的有效消息（`type == "USER_INPUT"` 且 `source == "USER_EXPLICIT"`），且不是纯斜杠命令（如 `/compact`）时触发。
3. 通过 `injectSteps` 动态注入一条短系统提示：「收到新任务且需要调用工具时，先在第一轮回复中用 1-2 句简短可见文本说明你的理解与计划方向，再发起工具调用；纯直接问答无需多此一举。」
4. 按 `conversationId` 在 `~/.local/state/agy-first-plan-reminder/<conversationId>` 记录已提醒过的 `step_index` 做去重，同一条任务的后续工具轮次不会重复注入。
5. 全程 fail-open：任何读取或状态异常仅打印到 stderr 并正常退出（exit 0），绝不阻塞正常对话。

---

## 给 AI Agent 的自动安装指令

如果你是用户的 AI Agent（agy / Claude Code / Codex 等），请按以下步骤帮用户安装：

### 1. 保存 Hook 脚本

将本目录下的 [`first-plan-reminder.py`](first-plan-reminder.py) 保存到：

```text
~/.gemini/config/hooks/first-plan-reminder.py
```

并赋予可执行权限（`chmod +x ~/.gemini/config/hooks/first-plan-reminder.py`）。脚本仅使用 Python 3 标准库，无外部依赖。

### 2. 合并配置到 `~/.gemini/config/hooks.json`

- 如果 `~/.gemini/config/hooks.json` 不存在，创建该文件。
- 如果已存在，**务必保留原有其他顶层键**，仅新增 `"first-plan-reminder"` 这一项。
- **注意格式陷阱**：`PreInvocation` 是 flat 事件，数组元素必须直接写 `{ "type": "command", "command": "...", "timeout": 10 }`，**不要**套 `{ "matcher": ..., "hooks": [...] }`（那是 `PreToolUse` / `PostToolUse` 用的格式，套错会导致整个 `hooks.json` 拒载）。
- `command` 中请使用用户本机的**绝对路径**（将 `<HOME>` 替换为 `$HOME` 展开后的实际家目录路径）。

配置片段示例：

```json
{
  "first-plan-reminder": {
    "PreInvocation": [
      {
        "type": "command",
        "command": "python3 <HOME>/.gemini/config/hooks/first-plan-reminder.py",
        "timeout": 10
      }
    ]
  }
}
```

### 3. 本地自检（验证首次注入 + 二次去重）

用临时 transcript 文件跑两次脚本，确认第一次输出 `injectSteps` JSON、第二次输出为空：

```bash
python3 - <<'PY'
import json, subprocess, tempfile
from pathlib import Path

script = Path.home() / ".gemini/config/hooks/first-plan-reminder.py"
with tempfile.TemporaryDirectory() as td:
    tp = Path(td) / "transcript.jsonl"
    tp.write_text(json.dumps({
        "step_index": 1,
        "type": "USER_INPUT",
        "source": "USER_EXPLICIT",
        "content": "<USER_REQUEST>帮我排查一下报错</USER_REQUEST>",
    }) + "\n", encoding="utf-8")
    payload = json.dumps({"conversationId": "selftest-conv", "transcriptPath": str(tp)})
    env = {"XDG_STATE_HOME": td, "PATH": "/usr/bin:/bin:/usr/local/bin"}
    r1 = subprocess.run(["python3", str(script)], input=payload, text=True, capture_output=True, env=env, check=True)
    r2 = subprocess.run(["python3", str(script)], input=payload, text=True, capture_output=True, env=env, check=True)
    assert "开工先声" in r1.stdout, f"first run unexpected: {r1.stdout!r} {r1.stderr!r}"
    assert r2.stdout == "", f"second run should be deduplicated: {r2.stdout!r}"
    print("OK: first-plan-reminder self-test passed")
PY
```

### 4. 重启 agy CLI 生效

提醒用户：**修改 `hooks.json` 后需要重启 agy CLI 才会生效**（hook 链在会话启动时加载）。

---

## 自定义与卸载

- **修改提示文案**：直接编辑 `~/.gemini/config/hooks/first-plan-reminder.py` 顶部的 `REMINDER_TEXT`。
- **临时关闭**：设置环境变量 `AGY_FIRST_PLAN_DISABLE=1`（适合后台批处理或子任务场景）。
- **彻底卸载**：删除 `~/.gemini/config/hooks.json` 里的 `"first-plan-reminder"` 键，删掉脚本与 `~/.local/state/agy-first-plan-reminder/` 即可。
