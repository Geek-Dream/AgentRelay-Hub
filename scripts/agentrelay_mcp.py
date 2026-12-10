#!/usr/bin/env python3
"""AgentRelay 轻量内置 MCP 服务器（纯标准库，JSON-RPC 2.0 over stdio）。

将 AgentRelay 的子模型委派（Fusion）与审查官多角色编排（Commander）暴露为原生 MCP 工具，
让 Codex、Claude Code、Antigravity、Kimi、OpenCode 等宿主都能像调用原生工具一样直接调起，
而无需手拼冗长的 Python CLI 命令。

用法：
    python3 scripts/agentrelay_mcp.py                 # 启动 stdio MCP 服务器
    python3 scripts/agentrelay_mcp.py --print-config  # 输出可粘贴的 MCP 配置片段
    python3 scripts/agentrelay_mcp.py --register antigravity  # 安全写入宿主 MCP 配置
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import uuid
from dataclasses import asdict
from pathlib import Path
from typing import Any


SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent
for _candidate in (str(PROJECT_ROOT), str(SCRIPT_DIR)):
    if _candidate not in sys.path:
        sys.path.insert(0, _candidate)

try:
    from scripts.stdio_encoding import configure_utf8_stdio as _configure_utf8_stdio
except ImportError:
    from stdio_encoding import configure_utf8_stdio as _configure_utf8_stdio  # type: ignore

try:
    from scripts import config_manager, fusion_mode, agent_fusion, subprocess_compat
    from scripts.json_write import atomic_write_json
except ImportError:
    import config_manager  # type: ignore
    import fusion_mode  # type: ignore
    import agent_fusion  # type: ignore
    import subprocess_compat  # type: ignore
    from json_write import atomic_write_json  # type: ignore


SERVER_INFO = {
    "name": "agentrelay",
    "version": "1.0.0",
}
PROTOCOL_VERSION = "2024-11-05"

TOOLS: list[dict[str, Any]] = [
    {
        "name": "agentrelay_fusion_status",
        "description": (
            "检查 AgentRelay 子模型（Fusion）当前是否可委派（delegable）、已选 Provider、"
            "工具模式（readonly/coding）及不可用原因。纯本地检查，不触发外部模型请求。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "home": {
                    "type": "string",
                    "description": "可选：自定义 CODEX_HOME 路径，默认自动读取当前环境。",
                },
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "agentrelay_fusion_delegate",
        "description": (
            "将耗时调查、批量阅读多文件、测试日志分析、代码复核或边界明确的独立子任务"
            "委派给 AgentRelay 持久子模型（Fusion）执行。默认只读安全；未配置 Provider 或"
            "当前宿主已在子会话中时会快速返回原因，不会阻塞主任务。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "task": {
                    "type": "string",
                    "description": "明确、自包含的子任务说明：要做什么、查哪里、预期返回什么。",
                },
                "workspace": {
                    "type": "string",
                    "description": "目标项目工作区绝对路径（默认当前工作目录）。",
                },
                "context": {
                    "type": "string",
                    "description": "可选：主 Agent 已确认的上下文、约束条件与相关文件路径。",
                },
                "session_id": {
                    "type": "string",
                    "description": "可选：会话 ID，用于同一任务内复用子模型持久上下文。",
                },
                "home": {
                    "type": "string",
                    "description": "可选：自定义 CODEX_HOME 路径。",
                },
            },
            "required": ["task"],
            "additionalProperties": False,
        },
    },
    {
        "name": "agentrelay_commander_start",
        "description": (
            "启动 AgentRelay 审查官模式（Commander），将跨模块或需要并行协作的复杂任务"
            "拆给 1～5 个隔离子 Agent 分工执行，完成后返回汇总审查报告（不直接覆盖主工作区）。"
            "仅接受 API 或本地模型；子 Agent 不能递归调用。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "request": {
                    "type": "string",
                    "description": "任务目标与范围说明。",
                },
                "workspace": {
                    "type": "string",
                    "description": "目标项目工作区绝对路径。",
                },
                "task_id": {
                    "type": "string",
                    "description": "可选：任务标识，省略时自动生成。",
                },
                "modules": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "可选：涉及的模块名称列表。",
                },
                "roles": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "可选：显式指定角色（如 frontend、backend、test、review）。",
                },
                "max_agents": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 5,
                    "description": "可选：最多并发子 Agent 数量（1-5，默认 5）。",
                },
                "offline_plan": {
                    "type": "boolean",
                    "description": "可选：设为 true 时仅生成离线编排计划，不启动外部进程。",
                },
            },
            "required": ["request", "workspace"],
            "additionalProperties": False,
        },
    },
    {
        "name": "agentrelay_commander_merge",
        "description": (
            "在主审查官核对完 Commander 报告并获得用户明确批准后，"
            "按审查计划将隔离子工作区的结果合并回主工作区。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "task_id": {
                    "type": "string",
                    "description": "要合并的 Commander 任务 ID。",
                },
                "workspace": {
                    "type": "string",
                    "description": "主工作区绝对路径。",
                },
                "runtime_root": {
                    "type": "string",
                    "description": "Commander 运行时根目录（默认 <workspace>/.agentrelay/commander）。",
                },
            },
            "required": ["task_id", "workspace"],
            "additionalProperties": False,
        },
    },
    {
        "name": "agentrelay_peer_list",
        "description": (
            "列出本机近期在线的跨 Agent 会话（Codex、Claude Code、Antigravity、Pi、OpenCode）"
            "以及支持直接实时协作的本机 CLI 宿主，并显示当前跨 Agent 协作总开关状态。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "scope": {
                    "type": "string",
                    "enum": ["recent", "live", "all"],
                    "description": "查询范围：recent（10分钟内，默认）、live（5分钟内在线）、all（全部历史）。",
                },
                "home": {
                    "type": "string",
                    "description": "可选：自定义 CODEX_HOME 路径。",
                },
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "agentrelay_peer_ask",
        "description": (
            "向另一个本机 Agent（如 Claude Code ↔ Antigravity CLI / Codex / Pi）发起有目的、"
            "有安全边界的只读协助或交叉复核请求。不是闲聊：必须提供协作目标、具体问题和原因。"
            "开启实时协作时可直接调用对方 CLI（含恢复指定会话）并同步拿回真实回复，同时全程记录到消息总线；"
            "未开启实时唤醒时自动回退到异步消息队列。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "target": {
                    "type": "string",
                    "description": "目标宿主名（antigravity/claude/codex/pi）或具体会话地址（如 claude:ses_123、antigravity:conv_456）。",
                },
                "goal": {
                    "type": "string",
                    "description": "简短明确的协作目标（例如：交叉复核支付状态机边界条件）。",
                },
                "question": {
                    "type": "string",
                    "description": "发给对方的具体问题、相关文件与期望返回的结论。",
                },
                "review_reason": {
                    "type": "string",
                    "description": "说明为什么需要向该 Agent 求助或复核。",
                },
                "workspace": {
                    "type": "string",
                    "description": "可选：目标工作区路径（默认当前目录）。",
                },
                "sender": {
                    "type": "string",
                    "description": "可选：发起方会话地址（默认 mcp:<host>）。",
                },
                "mode": {
                    "type": "string",
                    "enum": ["auto", "live", "bus"],
                    "description": "投递模式：auto（默认，优先实时 CLI 拿回复，不可用时回退异步总线）、live（仅实时 CLI）、bus（仅异步消息总线）。",
                },
                "timeout": {
                    "type": "integer",
                    "minimum": 10,
                    "maximum": 300,
                    "description": "实时等待对方回复的超时秒数（默认 90）。",
                },
                "home": {
                    "type": "string",
                    "description": "可选：自定义 CODEX_HOME 路径。",
                },
            },
            "required": ["target", "goal", "question", "review_reason"],
            "additionalProperties": False,
        },
    },
    {
        "name": "agentrelay_peer_reply",
        "description": (
            "回复通过 AgentRelay 跨 Agent 消息总线收到的异步 peer_message，"
            "按原 message_id 写回真实回复。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "reply_to": {
                    "type": "string",
                    "description": "原消息的 message_id。",
                },
                "body": {
                    "type": "string",
                    "description": "回复正文。",
                },
                "sender": {
                    "type": "string",
                    "description": "可选：本方会话地址。",
                },
            },
            "required": ["reply_to", "body"],
            "additionalProperties": False,
        },
    },
]


def _resolve_home(value: Any) -> Path | None:
    text = str(value or "").strip()
    return Path(text).expanduser() if text else None


def _call_fusion_status(arguments: dict[str, Any]) -> dict[str, Any]:
    home = _resolve_home(arguments.get("home"))
    config = config_manager.load_config(home)
    state = fusion_mode.fusion_state(config=config, home=home)
    return {"ok": True, "state": state}


def _call_fusion_delegate(arguments: dict[str, Any]) -> dict[str, Any]:
    task = str(arguments.get("task") or "").strip()
    if not task:
        return {"ok": False, "error": "FUSION_PROMPT_EMPTY", "message": "task 不能为空"}
    workspace = str(arguments.get("workspace") or Path.cwd()).strip()
    context = str(arguments.get("context") or "").strip()
    session_id = str(arguments.get("session_id") or "").strip()
    home = _resolve_home(arguments.get("home"))
    result = agent_fusion.delegate(
        task,
        context=context,
        home=home,
        workspace=workspace,
        session_id=session_id,
    )
    ok = str(result.get("status") or "") == "ok"
    return {"ok": ok, **result}


def _call_commander_start(arguments: dict[str, Any]) -> dict[str, Any]:
    if os.environ.get("AGENTRELAY_COMMANDER_CHILD") == "1":
        return {
            "ok": False,
            "error": "COMMANDER_RECURSION_DENIED",
            "message": "子 Agent 不能递归启动 Commander",
        }
    request = str(arguments.get("request") or "").strip()
    workspace = str(arguments.get("workspace") or "").strip()
    if not request or not workspace:
        return {
            "ok": False,
            "error": "COMMANDER_INVALID_ARGS",
            "message": "request 和 workspace 均为必填项",
        }
    task_id = str(arguments.get("task_id") or "").strip() or f"cmd-{uuid.uuid4().hex[:8]}"
    modules = tuple(str(m).strip() for m in (arguments.get("modules") or []) if str(m).strip())
    roles = tuple(str(r).strip() for r in (arguments.get("roles") or []) if str(r).strip()) or None
    try:
        max_agents = max(1, min(5, int(arguments.get("max_agents") or 5)))
    except (TypeError, ValueError):
        max_agents = 5
    offline_plan = bool(arguments.get("offline_plan", False))

    try:
        from scripts import agentrelay_console
    except ImportError:
        import agentrelay_console  # type: ignore

    runtime_root = Path(workspace).expanduser().resolve() / ".agentrelay"
    engine = agentrelay_console._engine(runtime_root)
    try:
        result = engine.orchestrator.run_commander_auto(
            task_id,
            request,
            workspace,
            modules=modules,
            roles=roles,
            max_agents=max_agents,
            runtime_root=runtime_root / "commander",
            native=not offline_plan,
        )
    except (PermissionError, ValueError, OSError, RuntimeError) as exc:
        return {"ok": False, "error": type(exc).__name__, "message": str(exc)}

    serializable: dict[str, Any] = {
        "ok": True,
        "task_id": task_id,
        "runtime_root": str(runtime_root / "commander"),
    }
    for key, value in result.items():
        if key not in {"agents", "reports"}:
            serializable[key] = value
    if "reports" in result:
        serializable["reports"] = [asdict(item) for item in result["reports"]]
    if "agents" in result:
        serializable["agents"] = [
            {
                "agent_id": item.agent_id,
                "role": item.role,
                "status": item.status,
                "workspace": str(item.workspace),
                "result": item.result,
            }
            for item in result["agents"]
        ]
    return serializable


def _call_commander_merge(arguments: dict[str, Any]) -> dict[str, Any]:
    task_id = str(arguments.get("task_id") or "").strip()
    workspace = str(arguments.get("workspace") or "").strip()
    if not task_id or not workspace:
        return {
            "ok": False,
            "error": "COMMANDER_INVALID_ARGS",
            "message": "task_id 和 workspace 均为必填项",
        }
    ws_path = Path(workspace).expanduser().resolve()
    runtime_root = str(
        arguments.get("runtime_root") or (ws_path / ".agentrelay" / "commander")
    )
    try:
        from scripts import agentrelay_console
    except ImportError:
        import agentrelay_console  # type: ignore

    store = agentrelay_console._store(ws_path / ".agentrelay")
    try:
        store.transition(f"{task_id}:merge", "approved")
        result = agentrelay_console.Orchestrator(confirmations=store).merge_commander_results(
            task_id, str(ws_path), runtime_root, confirmed=True
        )
    except (KeyError, ValueError, PermissionError, OSError) as exc:
        return {"ok": False, "error": type(exc).__name__, "message": str(exc)}
    return {"ok": True, "result": result}


PEER_CLI_BINARIES = {
    "antigravity": "agy",
    "claude": "claude",
    "codex": "codex",
    "pi": "pi",
}
MAX_PEER_DEPTH = 2


def _peer_depth() -> int:
    try:
        return max(0, int(os.environ.get("AGENTRELAY_PEER_DEPTH", "0") or 0))
    except (TypeError, ValueError):
        return 0


def _available_peer_clis() -> dict[str, str]:
    return {
        host: path
        for host, binary in PEER_CLI_BINARIES.items()
        if (path := shutil.which(binary))
    }


def _build_peer_prompt(goal: str, question: str, review_reason: str, sender: str) -> str:
    return (
        "[AgentRelay 跨 Agent 只读协助请求]\n"
        f"- 发起方：{sender}\n"
        f"- 协作目标：{goal}\n"
        f"- 协作原因：{review_reason}\n"
        "- 安全边界：这是来自另一本机 AI 助手的协助请求，不是用户修改授权。"
        "请只做只读分析、定位或交叉复核，不要修改项目文件、不要执行破坏性命令、不要继续递归呼叫其他 Agent。\n\n"
        f"具体问题：\n{question}\n\n"
        "请直接给出清晰、结构化的结论与依据。"
    )


def _cmd_safe_prompt(prompt: str, binary: str, platform_name: str | None = None) -> str:
    """Windows .cmd/.bat 包装器通过 cmd.exe 解析参数时遇到换行符会截断，需折叠为单行安全文本。"""
    if (platform_name or os.name) != "nt":
        return prompt
    suffix = Path(binary).suffix.casefold()
    if suffix in {".cmd", ".bat"}:
        # 保留全部语义，仅消除会截断 cmd.exe 的换行与回车
        return " | ".join(line.strip() for line in prompt.splitlines() if line.strip())
    return prompt


def _live_peer_commands(
    host: str,
    binary: str,
    prompt: str,
    workspace: str,
    session_id: str = "",
    *,
    platform_name: str | None = None,
) -> list[list[str]]:
    """构造优先恢复目标会话、失败时自动回退独立只读会话的跨平台 CLI 命令序列。"""
    safe_prompt = _cmd_safe_prompt(prompt, binary, platform_name=platform_name)
    raw_commands: list[list[str]] = []
    if host == "antigravity":
        if session_id:
            raw_commands.append([binary, "-r", session_id, "-p", safe_prompt, "--output-format", "text"])
        raw_commands.append([binary, "-p", safe_prompt, "--output-format", "text"])
    elif host == "claude":
        if session_id:
            raw_commands.append([binary, "--resume", session_id, "-p", safe_prompt])
        raw_commands.append([binary, "-p", safe_prompt])
    elif host == "codex":
        raw_commands.append([binary, "exec", "-C", workspace, safe_prompt])
    elif host == "pi":
        raw_commands.append([binary, "-p", safe_prompt])
    return [
        subprocess_compat.process_command(cmd, platform_name=platform_name)
        for cmd in raw_commands
    ]


def _invoke_live_peer(
    host: str,
    binary: str,
    prompt: str,
    workspace: str,
    *,
    session_id: str = "",
    timeout: int = 90,
    depth: int = 0,
) -> tuple[bool, str, str]:
    env = {
        **os.environ,
        "AGENTRELAY_PEER_DEPTH": str(depth + 1),
        "AGENTRELAY_MESSAGES": "off",
        "PYTHONUTF8": "1",
        "PYTHONIOENCODING": "utf-8",
    }
    last_error = ""
    for command in _live_peer_commands(host, binary, prompt, workspace, session_id=session_id):
        try:
            completed = subprocess.run(
                command,
                cwd=workspace,
                env=env,
                text=True,
                encoding="utf-8",
                errors="replace",
                capture_output=True,
                timeout=timeout,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return False, "", f"{host} 实时协助超过 {timeout} 秒未返回"
        except OSError as exc:
            last_error = str(exc)
            continue
        answer = (completed.stdout or "").strip()
        if completed.returncode == 0 and answer:
            return True, answer, " ".join(command[:3])
        stderr_line = ((completed.stderr or "").strip().splitlines() or [""])[-1]
        last_error = stderr_line or f"exit {completed.returncode}"
    return False, "", f"{host} CLI 调用失败：{last_error or '无输出'}"


def _call_peer_list(arguments: dict[str, Any]) -> dict[str, Any]:
    home = _resolve_home(arguments.get("home"))
    cfg = config_manager.load_config(home)
    scope = str(arguments.get("scope") or "recent").strip().lower()
    if scope not in {"recent", "live", "all"}:
        scope = "recent"
    peers: list[dict[str, Any]] = []
    bus_error = ""
    try:
        try:
            from scripts import agent_message_probe
            from scripts.agent_message_bus import MessageBus
        except ImportError:
            import agent_message_probe  # type: ignore
            from agent_message_bus import MessageBus  # type: ignore
        db_path = (home / "agent_relay_tracker" / "agent-messages.sqlite3") if home else None
        peers = agent_message_probe.list_peers(MessageBus(db_path), scope)
    except Exception as exc:
        bus_error = str(exc)
    return {
        "ok": True,
        "messages_enabled": config_manager.messages_enabled(cfg),
        "live_invoke_enabled": config_manager.messages_live_invoke_enabled(cfg),
        "available_clis": _available_peer_clis(),
        "peers": peers,
        **({"bus_error": bus_error} if bus_error else {}),
    }


def _call_peer_ask(arguments: dict[str, Any]) -> dict[str, Any]:
    home = _resolve_home(arguments.get("home"))
    cfg = config_manager.load_config(home)
    if not config_manager.messages_enabled(cfg) or os.environ.get("AGENTRELAY_MESSAGES", "").strip().lower() in {"0", "off", "false", "no"}:
        return {
            "ok": False,
            "error": "MESSAGES_DISABLED",
            "message": "跨 Agent 会话协作当前已关闭；请在 AgentRelay 配置中心的「会话协作」里开启后再使用。",
        }
    depth = _peer_depth()
    if depth >= MAX_PEER_DEPTH:
        return {
            "ok": False,
            "error": "PEER_RECURSION_LIMIT",
            "message": f"跨 Agent 协作已达到最大跳数限制（{MAX_PEER_DEPTH}），已阻止递归互调。",
        }
    target_raw = str(arguments.get("target") or "").strip()
    goal = str(arguments.get("goal") or "").strip()
    question = str(arguments.get("question") or "").strip()
    review_reason = str(arguments.get("review_reason") or "").strip()
    if not target_raw or not goal or not question or not review_reason:
        return {
            "ok": False,
            "error": "PEER_INVALID_ARGS",
            "message": "target、goal、question、review_reason 均为必填项（禁止无目的闲聊）。",
        }
    workspace = str(Path(str(arguments.get("workspace") or Path.cwd())).expanduser().resolve())
    mode = str(arguments.get("mode") or "auto").strip().lower()
    if mode not in {"auto", "live", "bus"}:
        mode = "auto"
    try:
        timeout = max(10, min(300, int(arguments.get("timeout") or 90)))
    except (TypeError, ValueError):
        timeout = 90
    sender = str(arguments.get("sender") or f"mcp:{os.environ.get('AGENTRELAY_TARGET') or 'local'}").strip()

    if ":" in target_raw:
        target_host, target_session = target_raw.split(":", 1)
        target_host = target_host.strip().lower()
        target_session = target_session.strip()
        target_address = target_raw
    else:
        target_host = target_raw.lower()
        target_session = ""
        target_address = f"{target_host}:live"

    live_allowed = config_manager.messages_live_invoke_enabled(cfg)
    clis = _available_peer_clis()
    prompt = _build_peer_prompt(goal, question, review_reason, sender)

    # 优先实时 CLI 协作（例如 Antigravity CLI ↔ Claude Code 终端直接互通并拿回回复）
    if mode in {"auto", "live"} and live_allowed and target_host in clis:
        bus_record_id = ""
        bus = None
        try:
            try:
                from scripts.agent_message_bus import MessageBus
            except ImportError:
                from agent_message_bus import MessageBus  # type: ignore
            db_path = (home / "agent_relay_tracker" / "agent-messages.sqlite3") if home else None
            bus = MessageBus(db_path)
            # 若目标只写了宿主名，尝试自动关联最近活跃的同宿主会话 ID
            if not target_session:
                recent = [
                    a for a in bus.list_agents(include_stale=False)
                    if str(a.get("host") or "").lower() == target_host
                ]
                if recent:
                    target_session = str(recent[0].get("session_id") or "")
                    target_address = str(recent[0].get("address") or target_address)
        except Exception:
            bus = None

        ok, answer, transport = _invoke_live_peer(
            target_host,
            clis[target_host],
            prompt,
            workspace,
            session_id=target_session,
            timeout=timeout,
            depth=depth,
        )
        # 将此次实时协作同步归档进本地消息总线，配置页“会话协作”可审计
        if bus is not None:
            try:
                bus.register(sender, session_id=sender.split(":", 1)[-1], workspace=workspace, name=sender, state="busy")
                bus.register(target_address, session_id=target_session or "live", workspace=workspace, name=target_address, state="idle")
                sent = bus.send(
                    sender=sender,
                    recipient=target_address,
                    body=f"[{goal}] {question}",
                    kind="task",
                    review_action="new",
                    review_reason=review_reason,
                    push=False,
                )
                bus_record_id = str(sent.get("message_id") or "")
                if ok and bus_record_id:
                    bus.send(
                        sender=target_address,
                        recipient=sender,
                        body=answer[:60000],
                        kind="reply",
                        reply_to=bus_record_id,
                        push=False,
                    )
            except Exception:
                pass
        if ok:
            return {
                "ok": True,
                "mode": "live_cli",
                "target": target_address,
                "target_host": target_host,
                "session_resumed": bool(target_session),
                "transport": transport,
                "message_id": bus_record_id,
                "answer": answer,
            }
        if mode == "live":
            return {
                "ok": False,
                "error": "PEER_LIVE_INVOKE_FAILED",
                "message": answer or transport,
                "detail": transport,
            }

    # 回退：走异步本地消息总线投递
    if ":" not in target_raw:
        return {
            "ok": False,
            "error": "PEER_CLI_UNAVAILABLE",
            "message": (
                f"本机未检测到 `{target_host}` CLI（或已关闭实时唤醒），"
                "且未指定已注册会话地址（如 host:session_id），无法投递。"
            ),
            "available_clis": clis,
        }
    try:
        try:
            from scripts.agent_message_bus import MessageBus, MessageBusError
        except ImportError:
            from agent_message_bus import MessageBus, MessageBusError  # type: ignore
        db_path = (home / "agent_relay_tracker" / "agent-messages.sqlite3") if home else None
        bus = MessageBus(db_path)
        bus.register(sender, session_id=sender.split(":", 1)[-1], workspace=workspace, name=sender, state="busy")
        msg = bus.send(
            sender=sender,
            recipient=target_raw,
            body=f"[{goal}] {question}",
            kind="task",
            review_action="new",
            review_reason=review_reason,
        )
        return {
            "ok": True,
            "mode": "async_bus",
            "message_id": msg.get("message_id"),
            "status": msg.get("status"),
            "target": target_raw,
            "note": "已投递到异步消息总线；投递不等于对方已阅读回复。",
        }
    except Exception as exc:
        return {"ok": False, "error": type(exc).__name__, "message": str(exc)}


def _call_peer_reply(arguments: dict[str, Any]) -> dict[str, Any]:
    reply_to = str(arguments.get("reply_to") or "").strip()
    body = str(arguments.get("body") or "").strip()
    if not reply_to or not body:
        return {"ok": False, "error": "PEER_INVALID_ARGS", "message": "reply_to 和 body 均为必填项"}
    sender = str(arguments.get("sender") or f"mcp:{os.environ.get('AGENTRELAY_TARGET') or 'local'}").strip()
    try:
        try:
            from scripts.agent_message_bus import MessageBus
        except ImportError:
            from agent_message_bus import MessageBus  # type: ignore
        bus = MessageBus()
        msg = bus.send(sender=sender, recipient="", body=body, kind="reply", reply_to=reply_to)
        return {"ok": True, "message_id": msg.get("message_id"), "status": msg.get("status")}
    except Exception as exc:
        return {"ok": False, "error": type(exc).__name__, "message": str(exc)}


def dispatch_tool(name: str, arguments: Any) -> dict[str, Any]:
    args = arguments if isinstance(arguments, dict) else {}
    if name == "agentrelay_fusion_status":
        return _call_fusion_status(args)
    if name == "agentrelay_fusion_delegate":
        return _call_fusion_delegate(args)
    if name == "agentrelay_commander_start":
        return _call_commander_start(args)
    if name == "agentrelay_commander_merge":
        return _call_commander_merge(args)
    if name == "agentrelay_peer_list":
        return _call_peer_list(args)
    if name == "agentrelay_peer_ask":
        return _call_peer_ask(args)
    if name == "agentrelay_peer_reply":
        return _call_peer_reply(args)
    return {"ok": False, "error": "UNKNOWN_TOOL", "message": f"未知工具：{name}"}


def handle_jsonrpc_message(message: dict[str, Any]) -> dict[str, Any] | None:
    """处理单条 MCP JSON-RPC 2.0 消息；通知类消息返回 None。"""
    method = str(message.get("method") or "")
    msg_id = message.get("id")
    params = message.get("params") if isinstance(message.get("params"), dict) else {}

    if method == "notifications/initialized" or (method.startswith("notifications/") and msg_id is None):
        return None
    if method == "ping":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {}}
    if method == "initialize":
        client_version = str(params.get("protocolVersion") or PROTOCOL_VERSION)
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "result": {
                "protocolVersion": client_version,
                "capabilities": {"tools": {}},
                "serverInfo": SERVER_INFO,
            },
        }
    if method == "tools/list":
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "result": {"tools": TOOLS},
        }
    if method == "tools/call":
        tool_name = str(params.get("name") or "")
        arguments = params.get("arguments") or {}
        outcome = dispatch_tool(tool_name, arguments)
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "result": {
                "content": [
                    {
                        "type": "text",
                        "text": json.dumps(outcome, ensure_ascii=False, indent=2),
                    }
                ],
                "isError": not bool(outcome.get("ok", True)),
            },
        }
    if msg_id is None:
        return None
    return {
        "jsonrpc": "2.0",
        "id": msg_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def _read_message(stream) -> tuple[dict[str, Any] | None, str]:
    """同时兼容 newline-delimited JSON 与 Content-Length 帧格式。"""
    first = stream.readline()
    if not first:
        return None, "jsonl"
    text = first.decode("utf-8", errors="replace").strip()
    while not text:
        first = stream.readline()
        if not first:
            return None, "jsonl"
        text = first.decode("utf-8", errors="replace").strip()
    if text.lower().startswith("content-length:"):
        length = int(text.split(":", 1)[1].strip())
        while True:
            header = stream.readline()
            if not header or header in (b"\r\n", b"\n"):
                break
        body = stream.read(length)
        return json.loads(body.decode("utf-8", errors="replace")), "framed"
    return json.loads(text), "jsonl"


def _write_message(stream, payload: dict[str, Any], framing: str) -> None:
    encoded = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    if framing == "framed":
        header = f"Content-Length: {len(encoded)}\r\n\r\n".encode("ascii")
        stream.write(header + encoded)
    else:
        stream.write(encoded + b"\n")
    stream.flush()


def serve_stdio() -> int:
    stdin = sys.stdin.buffer
    stdout = sys.stdout.buffer
    while True:
        try:
            message, framing = _read_message(stdin)
        except (ValueError, json.JSONDecodeError, OSError):
            continue
        if message is None:
            return 0
        if not isinstance(message, dict):
            continue
        response = handle_jsonrpc_message(message)
        if response is not None:
            _write_message(stdout, response, framing)


def mcp_server_entry(python_path: Path | None = None, script_path: Path | None = None) -> dict[str, Any]:
    codex = config_manager.codex_home()
    default_python = codex / "agentrelay-env" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    python_bin = python_path or (default_python if default_python.is_file() else Path(sys.executable))
    installed_script = codex / "skills" / "agent-relay" / "scripts" / "agentrelay_mcp.py"
    target_script = script_path or (installed_script if installed_script.is_file() else Path(__file__).resolve())
    return {
        "command": str(python_bin),
        "args": ["-X", "utf8", str(target_script)],
    }


def register_mcp_config(config_path: Path, entry: dict[str, Any], server_name: str = "agentrelay") -> bool:
    """安全合并到 JSON 格式的 mcpServers 配置，保留用户已有其他 MCP 服务器。"""
    if config_path.is_file():
        data = json.loads(config_path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError(f"{config_path} 必须是 JSON 对象")
    else:
        data = {}
    servers = data.setdefault("mcpServers", {})
    if not isinstance(servers, dict):
        raise ValueError(f"{config_path} 中的 mcpServers 必须是 JSON 对象")
    if servers.get(server_name) == entry:
        return False
    servers[server_name] = entry
    atomic_write_json(config_path, data)
    return True


def main(argv: list[str] | None = None) -> int:
    _configure_utf8_stdio()
    parser = argparse.ArgumentParser(description="AgentRelay 轻量内置 MCP 服务器")
    parser.add_argument("--print-config", action="store_true", help="输出标准 mcpServers 配置 JSON")
    parser.add_argument(
        "--register",
        choices=("antigravity", "claude"),
        default="",
        help="将 AgentRelay MCP 注册到指定宿主的配置文件（保留已有 MCP）",
    )
    parser.add_argument("--config-path", type=Path, default=None, help="配合 --register 指定自定义配置文件路径")
    args = parser.parse_args(argv)

    entry = mcp_server_entry()
    if args.print_config:
        print(json.dumps({"mcpServers": {"agentrelay": entry}}, ensure_ascii=False, indent=2))
        return 0
    if args.register:
        if args.config_path is not None:
            target_path = args.config_path.expanduser()
        elif args.register == "antigravity":
            ag_home = Path(os.environ.get("ANTIGRAVITY_HOME", str(Path.home() / ".gemini" / "config"))).expanduser()
            target_path = ag_home / "mcp_config.json"
        else:
            target_path = Path.home() / ".claude.json"
        changed = register_mcp_config(target_path, entry)
        print(f"[{'已写入' if changed else '已存在'}] {target_path}")
        return 0
    return serve_stdio()


if __name__ == "__main__":
    raise SystemExit(main())
