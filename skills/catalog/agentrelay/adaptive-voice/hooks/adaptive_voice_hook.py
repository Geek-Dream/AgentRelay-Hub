#!/usr/bin/env python3
"""Adaptive Voice 独立轻量 Hook（纯标准库，支持 Codex / Claude Code / Antigravity）。

职责：
1. 独立运行时（未安装 AgentRelay），在每轮用户输入（UserPromptSubmit / PreInvocation）
   自动处理 `/adaptive-voice` 及明确自然语言风格切换，并注入当前风格、已同意保存的
   人物画像与精简画像进化提示（含达标待确认候选提醒）。
2. 若检测到当前宿主已挂载 AgentRelay 主 Hook，默认静默让位避免重复注入；
   可通过环境变量 `ADAPTIVE_VOICE_FORCE_HOOK=1` 强制启用。
3. 任何异常均静默降级为安全空响应，绝不阻塞宿主对话。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = SKILL_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import voice_mode  # noqa: E402


def _configure_utf8_stdio() -> None:
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (OSError, ValueError):
                pass


def _agentrelay_hook_active(target: str) -> bool:
    """Detect whether AgentRelay already manages voice injection for this host."""
    if os.environ.get("ADAPTIVE_VOICE_FORCE_HOOK", "").strip().lower() in {"1", "true", "yes", "on"}:
        return False
    if os.environ.get("AGENTRELAY_DISABLE_VOICE_YIELD", "").strip() == "1":
        return False
    home = Path.home()
    candidates = {
        "codex": Path(os.environ.get("CODEX_HOME", str(home / ".codex"))).expanduser() / "hooks.json",
        "claude": Path(os.environ.get("CLAUDE_HOME", str(home / ".claude"))).expanduser() / "settings.json",
        "antigravity": Path(os.environ.get("ANTIGRAVITY_HOME", str(home / ".gemini" / "config"))).expanduser() / "hooks.json",
    }
    config_path = candidates.get(target)
    if config_path is None or not config_path.is_file():
        return False
    try:
        text = config_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    return "agent_relay_hook.py" in text or "agentrelay_hook_shim.py" in text


def _extract_event_and_prompt(payload: dict, target: str) -> tuple[str, str, bool]:
    """Return (normalized_event, prompt_text, should_skip)."""
    raw_event = str(
        payload.get("hookEventName")
        or payload.get("hook_event_name")
        or payload.get("event")
        or payload.get("event_name")
        or payload.get("eventName")
        or ""
    ).strip()
    if target == "antigravity":
        if raw_event == "PreInvocation":
            if "invocationNum" in payload:
                try:
                    if int(payload["invocationNum"]) != 0:
                        return "PreInvocation", "", True
                except (TypeError, ValueError):
                    pass
            prompt = str(payload.get("prompt") or payload.get("lastUserInput") or "")
            return "UserPromptSubmit", prompt, False
        return raw_event, str(payload.get("prompt") or ""), raw_event != "UserPromptSubmit"

    prompt = str(
        payload.get("prompt")
        or payload.get("user_prompt")
        or payload.get("userPrompt")
        or ""
    )
    if not raw_event:
        raw_event = "UserPromptSubmit"
    return raw_event, prompt, raw_event != "UserPromptSubmit"


def _format_output(target: str, context: str, system_message: str = "") -> str:
    if not context.strip():
        return "{}" if target == "antigravity" else ""
    if target == "antigravity":
        return json.dumps({"additionalContext": context}, ensure_ascii=False)
    output: dict[str, object] = {
        "hookSpecificOutput": {
            "hookEventName": "UserPromptSubmit",
            "additionalContext": context,
        }
    }
    if system_message.strip():
        output["systemMessage"] = system_message.strip()
    return json.dumps(output, ensure_ascii=False)


def process_payload(
    raw_payload: str,
    *,
    target: str = "codex",
    home: Path | None = None,
    agent_id: str = "",
) -> str:
    if not raw_payload.strip():
        return "{}" if target == "antigravity" else ""
    if _agentrelay_hook_active(target):
        return "{}" if target == "antigravity" else ""
    try:
        payload = json.loads(raw_payload)
    except json.JSONDecodeError:
        return "{}" if target == "antigravity" else ""
    if not isinstance(payload, dict):
        return "{}" if target == "antigravity" else ""

    event_name, prompt, should_skip = _extract_event_and_prompt(payload, target)
    if should_skip or event_name != "UserPromptSubmit":
        return "{}" if target == "antigravity" else ""

    effective_agent = agent_id or target
    resolved_home = home
    if resolved_home is None:
        env_home = os.environ.get("ADAPTIVE_VOICE_HOME", "").strip()
        if env_home:
            resolved_home = Path(env_home).expanduser()

    try:
        request = voice_mode.parse_command(prompt)
    except ValueError as exc:
        msg = f"[Adaptive Voice] 模式未修改：{exc}"
        return _format_output(target, msg, system_message=msg)

    if request is not None:
        try:
            result = voice_mode.apply_command(request, home=resolved_home)
            mode = str(result.get("mode") or voice_mode.DEFAULT_MODE)
            message = str(result.get("message") or "").strip()
            extra = ""
            if request.get("action") == "set" and mode != "normal":
                extra = voice_mode.instruction(mode, home=resolved_home, agent_id=effective_agent)
            context = "\n\n".join(part for part in (message, extra) if part)
            return _format_output(target, context, system_message=message)
        except Exception as exc:
            msg = f"[Adaptive Voice] 模式未修改：{exc}"
            return _format_output(target, msg, system_message=msg)

    mode = voice_mode.current_mode(home=resolved_home)
    if mode == "normal":
        return "{}" if target == "antigravity" else ""
    base = voice_mode.instruction(mode, home=resolved_home, agent_id=effective_agent)
    hint = voice_mode.learn_hint(mode, home=resolved_home, include_pending=True)
    context = "\n\n".join(part for part in (base, hint) if part)
    return _format_output(target, context)


def main(argv: list[str] | None = None) -> int:
    _configure_utf8_stdio()
    parser = argparse.ArgumentParser(description="Adaptive Voice 独立 Hook")
    parser.add_argument(
        "--target",
        choices=("codex", "claude", "antigravity"),
        default="codex",
        help="宿主协议类型",
    )
    parser.add_argument("--home", default="", help="可选：覆盖模式与画像根目录")
    parser.add_argument("--agent-id", default="", help="可选：显式指定 Agent 专属画像 ID")
    args = parser.parse_args(argv)
    home = Path(args.home).expanduser() if args.home else None
    try:
        raw = sys.stdin.read()
        output = process_payload(raw, target=args.target, home=home, agent_id=args.agent_id)
        if output:
            sys.stdout.write(output.rstrip() + "\n")
            sys.stdout.flush()
    except Exception:
        if args.target == "antigravity":
            sys.stdout.write("{}\n")
            sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
