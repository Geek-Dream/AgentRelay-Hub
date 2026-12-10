---
name: agent-fusion
description: "让助手分担耗时的调查、批量阅读、测试和独立实现。能委派给本地助手时先检查状态；忙时明确提示，不要悄悄改用网页模型。没有可用模型、功能关闭或主任务已接管时就跳过。默认只读，修改代码必须明确开启。"
---

# AgentFusion

AgentFusion 是 AgentRelay 的持久子模型副手（默认开启，未指定 Provider 时按 `API → 本地` 自动选择；网页模型默认关闭，仅 Beta 开启后作只读最后辅助）。它拥有独立上下文和工具循环，适合分担高输出量或可隔离工作；主 Agent 仍负责规划、审查与最终验收。

- **互斥与优先级**：Fusion 永不启动另一个 Fusion 或 Commander；Commander 优先级最高，启动时会抢占并关闭运行中的 Fusion。
- **共享并发与熔断**：所有会话共享 Provider 并发限额（默认网页 1、本地 1、API 10），满载排队超时返回 `FUSION_PROVIDER_BUSY`，**严禁**借此悄悄换用网页模型；超时、失败或繁忙会打开当前会话熔断，主 Agent 应直接本地继续并说明原因，仅显式 `retry` 才恢复。
- **不复用主模型服务**：不要把正在驱动当前 Agent 的主模型或同一本地推理服务重复配置为 Fusion Provider。

## 何时委派 vs 何时本地做

- **优先委派**（`delegable=true` 时）：数百行测试/构建/静态检查日志分析、跨多文件批量阅读与搜索、独立复现与代码复核、边界清晰的自包含实现或测试修复。
- **直接本地做**：一两行问答、极小定点修改、需求未澄清、涉及密钥/Cookie/写冲突，或返回 `FUSION_PROVIDER_NOT_CONFIGURED` / `FUSION_DISABLED` / `COMMANDER_ACTIVE` / `WEB_ASSIST_BETA_DISABLED`（均静默跳过，不阻塞主任务）。

## 调用方式

### 1. 首选：原生工具（MCP / Pi）
- 已接 AgentRelay MCP（Codex / Claude Code / Antigravity / Kimi 等）：调用 `agentrelay_fusion_status` 与 `agentrelay_fusion_delegate`（写清 `task` 做什么/查哪里、`context` 已知约束与文件、`workspace`、`session_id`）。
- Pi 宿主：优先调用原生 `agent_fusion_delegate` 工具。

### 2. 兜底：本地 CLI

macOS / Linux：

```bash
CODEX_ROOT="${CODEX_HOME:-$HOME/.codex}"
PYTHON="$CODEX_ROOT/agentrelay-env/bin/python"
FUSION="$CODEX_ROOT/skills/agent-fusion/scripts/agent_fusion.py"
"$PYTHON" "$FUSION" status --json
"$PYTHON" "$FUSION" delegate "具体任务与期望产出" --workspace "/path/to/project" --session-id "main-session" --context "已知计划、约束与文件"
```

Windows PowerShell：

```powershell
$CODEX_ROOT = if ($env:CODEX_HOME) { $env:CODEX_HOME } else { Join-Path $env:USERPROFILE ".codex" }
$PYTHON = Join-Path $CODEX_ROOT "agentrelay-env\Scripts\python.exe"
$FUSION = Join-Path $CODEX_ROOT "skills\agent-fusion\scripts\agent_fusion.py"
& $PYTHON $FUSION status --json
& $PYTHON $FUSION delegate "具体任务与期望产出" --workspace "C:\path\to\project" --session-id "main-session" --context "已知计划、约束与文件"
```

## 模式、脱敏与复核

- **`readonly`（默认）**：仅允许 `read_file`、`list_files`、`grep`，禁止写文件、跑命令或越出 workspace。
- **`coding`（仅 API / 本地模型）**：额外允许 `write_file` 与 `run_command`，必须经用户明确确认后运行 `mode coding --confirm-coding` 开启；网页模型不支持 `coding`。
- **网页脱敏**：开启 Beta 网页后，发出前自动替换密钥、Token、密码、私钥、邮箱、手机号；遇到无法安全脱敏的不完整私钥直接中止发送。
- **管理命令**：`on` | `off` | `mode readonly` | `mode coding --confirm-coding` | `provider api:<id>|local:<id>|none` | `reset --workspace <路径> --session-id <id>`。
- **交付复核**：读取 `AGENT_FUSION_RESULT` 的 `answer`、`tools_used`、`steps` 与 `handoff_path`；主 Agent 必须独立审查改动与验证结果，无真实成功结果不得宣称“已复核”。诊断日志位于 `$CODEX_ROOT/agent_relay_tracker/logs/fusion-trace.jsonl`。
