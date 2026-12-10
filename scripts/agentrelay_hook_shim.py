#!/usr/bin/env python3
"""AgentRelay Hook shim：为不同 Agent 适配 stdin 事件名与 stdout 输出协议。

用法（由安装器注册到各 Agent 的 Hook 配置中）：

    agentrelay_hook_shim.py --target hermes --event UserPromptSubmit

职责：
1. 读取 stdin 的 Hook payload，注入缺失的 hook_event_name（Hermes 的 payload
   不带事件名，事件来自注册时的 --event 参数）。
2. 调用主 Hook（$CODEX_HOME/hooks/agent_relay_hook.py）透传 payload。
3. 按目标协议翻译 stdout：Hermes 使用 {"context": ...}，并可保留顶层
   systemMessage 供宿主展示确认卡；其余原样透传。
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path


try:
    from .stdio_encoding import (
        configure_utf8_stdio as _configure_utf8_stdio,
        utf8_environment as _utf8_environment,
    )
except ImportError:
    from stdio_encoding import (
        configure_utf8_stdio as _configure_utf8_stdio,
        utf8_environment as _utf8_environment,
    )


def main_hook_path() -> Path:
    override = os.environ.get("AGENTRELAY_MAIN_HOOK", "").strip()
    if override:
        return Path(override).expanduser()
    codex_home = Path(
        os.environ.get("CODEX_HOME", str(Path.home() / ".codex"))
    ).expanduser()
    return codex_home / "hooks" / "agent_relay_hook.py"


def _antigravity_default_output(event: str) -> str:
    """Antigravity 使用严格 protojson 解析，任何事件都返回该事件允许的最小合法 JSON。"""
    if event == "PreToolUse":
        return json.dumps({"decision": "allow"}, ensure_ascii=False)
    if event == "Stop":
        return json.dumps({"decision": ""}, ensure_ascii=False)
    return "{}"


def _antigravity_should_skip(payload_text: str, event: str) -> bool:
    """PreInvocation 在每轮每次模型调用前触发，仅首轮 (invocationNum == 0) 映射为用户输入。"""
    try:
        payload = json.loads(payload_text) if payload_text.strip() else {}
    except json.JSONDecodeError:
        return False
    if not isinstance(payload, dict):
        return False
    resolved_event = str(payload.get("hookEventName") or payload.get("hook_event_name") or event or "")
    if resolved_event == "PreInvocation" and "invocationNum" in payload:
        try:
            return int(payload["invocationNum"]) != 0
        except (TypeError, ValueError):
            return False
    return False


def normalize_payload(payload_text: str, target: str, event: str) -> str:
    """按目标 Agent 补齐 payload 缺失字段，返回可直接传给主 Hook 的 JSON。"""
    try:
        payload = json.loads(payload_text) if payload_text.strip() else {}
    except json.JSONDecodeError:
        return payload_text
    if not isinstance(payload, dict):
        return payload_text

    has_event = any(
        payload.get(key)
        for key in ("hook_event_name", "hookEventName", "event", "event_name", "eventName")
    )
    if not has_event and event:
        payload["hook_event_name"] = event

    if target == "antigravity":
        raw_event = str(
            payload.get("hookEventName")
            or payload.get("hook_event_name")
            or event
            or ""
        )
        if raw_event == "PreInvocation":
            payload["hook_event_name"] = "UserPromptSubmit"
            if not payload.get("prompt") and payload.get("lastUserInput"):
                payload["prompt"] = str(payload["lastUserInput"])
        elif raw_event:
            payload["hook_event_name"] = raw_event

        if not payload.get("session_id") and payload.get("conversationId"):
            payload["session_id"] = str(payload["conversationId"])
        if not payload.get("cwd"):
            workspaces = payload.get("workspacePaths")
            if isinstance(workspaces, list) and workspaces:
                payload["cwd"] = str(workspaces[0])

        tool_call = payload.get("toolCall")
        if isinstance(tool_call, dict):
            if not payload.get("tool_name") and tool_call.get("name"):
                payload["tool_name"] = str(tool_call["name"])
            if not payload.get("tool_use_id") and tool_call.get("id"):
                payload["tool_use_id"] = str(tool_call["id"])
            raw_args = tool_call.get("args")
            if isinstance(raw_args, dict) and "tool_input" not in payload:
                tool_input = dict(raw_args)
                if "CommandLine" in tool_input and "cmd" not in tool_input and "command" not in tool_input:
                    tool_input["cmd"] = tool_input["CommandLine"]
                if "Path" in tool_input and "file_path" not in tool_input and "path" not in tool_input:
                    tool_input["file_path"] = tool_input["Path"]
                if "TargetFile" in tool_input and "file_path" not in tool_input and "path" not in tool_input:
                    tool_input["file_path"] = tool_input["TargetFile"]
                payload["tool_input"] = tool_input

        if (
            raw_event == "PostToolUse"
            and payload.get("error")
            and not any(
                payload.get(key)
                for key in ("tool_output", "toolOutput", "output", "result", "tool_response", "toolResponse")
            )
        ):
            payload["tool_output"] = str(payload["error"])

    # Kimi Code 的 PostToolUseFailure 只带 error、不带 tool_output；
    # 主 Tracker 通过 tool_output 判定失败，这里把 error 桥接过去。
    if (
        target == "kimi"
        and str(payload.get("hook_event_name") or "") == "PostToolUseFailure"
        and payload.get("error") is not None
        and not any(payload.get(key) for key in ("tool_output", "toolOutput", "output", "result", "tool_response", "toolResponse"))
    ):
        payload["tool_output"] = payload["error"]

    return json.dumps(payload, ensure_ascii=False)


def inject_event(payload_text: str, event: str) -> str:
    """payload 缺少事件名时，用注册时的事件补齐（Hermes 场景）。"""
    if not event:
        return payload_text
    try:
        payload = json.loads(payload_text) if payload_text.strip() else {}
    except json.JSONDecodeError:
        return payload_text
    if not isinstance(payload, dict):
        return payload_text
    has_event = any(
        payload.get(key)
        for key in ("hook_event_name", "hookEventName", "event", "event_name", "eventName")
    )
    if not has_event:
        payload["hook_event_name"] = event
    return json.dumps(payload, ensure_ascii=False)


def translate_output(stdout_text: str, target: str) -> str:
    """把 Tracker 输出翻译为目标 Agent 的协议。"""
    if target != "hermes" or not stdout_text.strip():
        return stdout_text
    try:
        payload = json.loads(stdout_text)
    except json.JSONDecodeError:
        return stdout_text
    if not isinstance(payload, dict):
        return stdout_text
    output = payload.get("hookSpecificOutput")
    if isinstance(output, dict) and isinstance(output.get("additionalContext"), str):
        translated = {"context": output["additionalContext"]}
        if isinstance(payload.get("systemMessage"), str) and payload["systemMessage"].strip():
            translated["systemMessage"] = payload["systemMessage"]
        return json.dumps(translated, ensure_ascii=False)
    # Stop 的 {"decision": "block", "reason": ...} 与 Hermes 兼容，原样透传。
    return stdout_text


def translate_antigravity_output(stdout_text: str, event: str) -> str:
    """将 Tracker 输出翻译为 Antigravity 严格 protojson 契约。"""
    if not stdout_text.strip():
        return _antigravity_default_output(event)
    try:
        payload = json.loads(stdout_text)
    except json.JSONDecodeError:
        return _antigravity_default_output(event)
    if not isinstance(payload, dict):
        return _antigravity_default_output(event)

    hook_output = payload.get("hookSpecificOutput")
    if not isinstance(hook_output, dict):
        hook_output = {}

    if event == "PreToolUse":
        if hook_output.get("permissionDecision") == "deny":
            reason = str(
                hook_output.get("permissionDecisionReason")
                or payload.get("systemMessage")
                or "操作未获批准"
            ).strip()
            return json.dumps({"decision": "deny", "reason": reason}, ensure_ascii=False)
        return json.dumps({"decision": "allow"}, ensure_ascii=False)

    if event == "Stop":
        if payload.get("decision") == "block" and isinstance(payload.get("reason"), str) and payload["reason"].strip():
            return json.dumps(
                {"decision": "continue", "reason": payload["reason"].strip()},
                ensure_ascii=False,
            )
        return json.dumps({"decision": ""}, ensure_ascii=False)

    if event in {"SessionStart", "PreInvocation", "UserPromptSubmit"}:
        context = str(hook_output.get("additionalContext") or "").strip()
        user_card = str(payload.get("systemMessage") or "").strip()
        if not context and not user_card:
            return "{}"
        step_body: dict[str, object] = {
            "systemMessage": context or user_card,
        }
        if user_card:
            step_body["metadata"] = {"user_markdown": user_card}
        return json.dumps(
            {"injectSteps": [{"systemMessage": step_body}]},
            ensure_ascii=False,
        )

    return _antigravity_default_output(event)


def render_for_target(
    stdout_text: str, target: str, event: str = ""
) -> tuple[str, str, int]:
    """返回 (stdout, stderr, exit_code)。

    Kimi Code 的约定：Stop 事件用退出码 2 + stderr 作为阻断原因写回上下文；
    其余事件的 stdout 文本只进入 transcript，不会发给模型，因此非阻断输出直接丢弃，
    避免把 JSON 原文当普通文本展示给用户。
    Antigravity 的约定：每个事件按严格 protojson 契约返回 JSON。
    """
    if target == "antigravity":
        return translate_antigravity_output(stdout_text, event), "", 0
    if target != "kimi":
        return translate_output(stdout_text, target), "", 0
    if not stdout_text.strip():
        return "", "", 0
    try:
        payload = json.loads(stdout_text)
    except json.JSONDecodeError:
        return stdout_text, "", 0
    if not isinstance(payload, dict):
        return stdout_text, "", 0
    if payload.get("decision") == "block" and isinstance(payload.get("reason"), str):
        return "", payload["reason"], 2
    return "", "", 0


def _detect_raw_event(payload_text: str, fallback: str) -> str:
    try:
        payload = json.loads(payload_text) if payload_text.strip() else {}
    except json.JSONDecodeError:
        return fallback
    if not isinstance(payload, dict):
        return fallback
    return str(
        payload.get("hookEventName")
        or payload.get("hook_event_name")
        or payload.get("event")
        or payload.get("event_name")
        or fallback
        or ""
    )


def main(argv: list[str] | None = None) -> int:
    _configure_utf8_stdio()
    parser = argparse.ArgumentParser(description="AgentRelay Hook shim")
    parser.add_argument("--target", default="", help="目标 Agent，例如 hermes、pi、antigravity")
    parser.add_argument("--event", default="", help="payload 缺失时注入的事件名")
    args = parser.parse_args(argv)

    hook = main_hook_path()
    raw = sys.stdin.read()
    raw_event = _detect_raw_event(raw, args.event)
    if args.target == "antigravity" and _antigravity_should_skip(raw, raw_event):
        sys.stdout.write("{}\n")
        sys.stdout.flush()
        return 0
    if not hook.is_file():
        # Hook 缺失时静默放行，绝不阻塞宿主 Agent。
        if args.target == "antigravity":
            sys.stdout.write(_antigravity_default_output(raw_event) + "\n")
            sys.stdout.flush()
        return 0

    payload = normalize_payload(raw, args.target, args.event)
    env = _utf8_environment()
    if args.target:
        env["AGENTRELAY_TARGET"] = args.target
    try:
        result = subprocess.run(
            [sys.executable, "-X", "utf8", str(hook)],
            input=payload,
            text=True,
            encoding="utf-8",
            errors="replace",
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=14,
            check=False,
            env=env,
        )
    except (OSError, subprocess.SubprocessError):
        if args.target == "antigravity":
            sys.stdout.write(_antigravity_default_output(raw_event) + "\n")
            sys.stdout.flush()
        return 0

    stdout_text, stderr_text, exit_code = render_for_target(
        result.stdout, args.target, raw_event
    )
    if stdout_text.strip():
        sys.stdout.write(stdout_text.rstrip() + "\n")
        sys.stdout.flush()
    if stderr_text.strip():
        sys.stderr.write(stderr_text.rstrip() + "\n")
        sys.stderr.flush()
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
