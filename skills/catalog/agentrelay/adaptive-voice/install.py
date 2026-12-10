#!/usr/bin/env python3
"""Adaptive Voice 独立跨平台安装、Hook 注册与校验工具（纯标准库，支持 macOS / Linux / Windows）。

特性：
- 零外部依赖，脱离 AgentRelay 可独立完整运行。
- 升级绝不覆盖用户已填写的 `profiles/default.md` 或 `profiles/agents/*.md`，
  并安全保留 `profiles/` 下的共享软链接。
- 支持 `--shared-home`（默认 `~/.adaptive-voice`）让多宿主共用同一份风格模式与人物画像。
- 支持给 Codex / Claude Code / Antigravity 注册独立轻量 Hook，自动去重且保留已有第三方 Hook；
  若检测到该宿主已安装 AgentRelay 主 Hook，自动提示避免重复注册（可用 `--force-hook` 覆盖）。
"""
from __future__ import annotations

import argparse
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent
HOOK_MARKER = "adaptive_voice_hook.py"
HOOK_TIMEOUT = 10
PUBLIC_FILES = (
    "SKILL.md",
    "README.md",
    "LICENSE",
    "assets/profile-template.md",
    "commands/adaptive-voice.md",
    "hooks/adaptive_voice_hook.py",
    "references/agent-protocol.md",
    "references/modes.md",
    "references/profile-memory.md",
    "scripts/profile_memory.py",
    "scripts/voice_mode.py",
    "profiles/agents/codex.example.md",
)


def _atomic_write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()


def _load_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def target_homes(overrides: dict[str, Path] | None = None) -> dict[str, dict[str, Path | None]]:
    home = Path.home()
    ov = overrides or {}
    codex = ov.get("codex") or Path(os.environ.get("CODEX_HOME", str(home / ".codex"))).expanduser()
    claude = ov.get("claude") or Path(os.environ.get("CLAUDE_HOME", str(home / ".claude"))).expanduser()
    agy = ov.get("antigravity") or Path(os.environ.get("ANTIGRAVITY_HOME", str(home / ".gemini" / "config"))).expanduser()
    agy_skills = ov.get("antigravity_skills") or (home / ".agents" / "skills")
    return {
        "codex": {
            "home": codex,
            "skill_dir": codex / "skills" / "adaptive-voice",
            "command_file": codex / "prompts" / "adaptive-voice.md",
            "hook_config": codex / "hooks.json",
        },
        "claude": {
            "home": claude,
            "skill_dir": claude / "skills" / "adaptive-voice",
            "command_file": claude / "commands" / "adaptive-voice.md",
            "hook_config": claude / "settings.json",
        },
        "antigravity": {
            "home": agy,
            "skill_dir": agy_skills / "adaptive-voice",
            "command_file": None,
            "hook_config": agy / "hooks.json",
        },
    }


def detect_installed_targets(overrides: dict[str, Path] | None = None) -> list[str]:
    found: list[str] = []
    for tid, paths in target_homes(overrides).items():
        base = paths["home"]
        if base is not None and base.exists():
            found.append(tid)
    return found or ["codex"]


def _format_hook_command(
    python_executable: str,
    hook_script: Path,
    target: str,
    shared_home: Path | None = None,
) -> str:
    argv = [python_executable, "-X", "utf8", str(hook_script), "--target", target]
    if shared_home is not None:
        argv.extend(["--home", str(shared_home)])
    if os.name == "nt":
        raw = subprocess.list2cmdline(argv)
        fallback = "{}" if target == "antigravity" else ""
        if fallback:
            return f'if not exist "{hook_script}" (echo {fallback}) else {raw}'
        return f'if exist "{hook_script}" {raw}'
    quoted = " ".join(shlex.quote(part) for part in argv)
    fallback = "printf '{}\\n'" if target == "antigravity" else ":"
    return f'if [ -f {shlex.quote(str(hook_script))} ]; then exec {quoted}; else {fallback}; fi'


def _has_agentrelay_hook(config_path: Path) -> bool:
    if not config_path.is_file():
        return False
    try:
        text = config_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    return "agent_relay_hook.py" in text or "agentrelay_hook_shim.py" in text


def install_skill_files(
    skill_dir: Path,
    command_file: Path | None,
    *,
    shared_home: Path | None = None,
) -> dict[str, Any]:
    """Copy public skill files while strictly preserving user profiles and symlinks."""
    copied = 0
    for rel in PUBLIC_FILES:
        src = REPO_ROOT / rel
        if not src.is_file():
            continue
        dst = skill_dir / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        copied += 1

    # 绝不覆盖用户已有的 default.md（包含普通文件或用户自建的软链接）
    profile_root = (shared_home / "profiles") if shared_home is not None else (skill_dir / "profiles")
    default_profile = profile_root / "default.md"
    if not default_profile.exists() and not default_profile.is_symlink():
        default_profile.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(REPO_ROOT / "profiles" / "default.md", default_profile)
    (profile_root / "agents").mkdir(parents=True, exist_ok=True)
    # 同时确保 skill 本地 profiles/default.md 在未用共享目录或不存在时也初始化一份空模板
    local_default = skill_dir / "profiles" / "default.md"
    if not local_default.exists() and not local_default.is_symlink():
        local_default.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(REPO_ROOT / "profiles" / "default.md", local_default)

    if command_file is not None:
        command_file.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(REPO_ROOT / "commands" / "adaptive-voice.md", command_file)

    return {"copied": copied, "skill_dir": str(skill_dir), "profile_root": str(profile_root)}


def _dedupe_standard_hooks(entries: list[Any], command: str) -> list[Any]:
    kept: list[Any] = []
    inserted = False
    for entry in entries:
        if not isinstance(entry, dict):
            kept.append(entry)
            continue
        hooks = entry.get("hooks")
        if not isinstance(hooks, list):
            kept.append(entry)
            continue
        is_av = any(isinstance(h, dict) and HOOK_MARKER in str(h.get("command") or "") for h in hooks)
        if not is_av:
            kept.append(entry)
            continue
        if not inserted:
            kept.append({"hooks": [{"type": "command", "command": command, "timeout": HOOK_TIMEOUT}]})
            inserted = True
    if not inserted:
        kept.append({"hooks": [{"type": "command", "command": command, "timeout": HOOK_TIMEOUT}]})
    return kept


def register_hook(
    target: str,
    config_path: Path,
    hook_script: Path,
    *,
    python_executable: str = "",
    shared_home: Path | None = None,
    force_hook: bool = False,
) -> dict[str, Any]:
    if not force_hook and _has_agentrelay_hook(config_path):
        return {
            "registered": False,
            "skipped": True,
            "reason": "检测到该宿主已安装 AgentRelay 主 Hook（已内置语音风格注入），已跳过独立 Hook 避免重复注入；如需强制注册请加 --force-hook。",
        }
    py = python_executable or sys.executable
    command = _format_hook_command(py, hook_script, target, shared_home=shared_home)
    data = _load_json(config_path)
    if target == "antigravity":
        data["adaptive-voice"] = {
            "events": ["PreInvocation"],
            "command": command,
            "timeoutMs": HOOK_TIMEOUT * 1000,
        }
        _atomic_write_json(config_path, data)
        return {"registered": True, "skipped": False, "config": str(config_path), "command": command}

    hooks = data.get("hooks")
    if not isinstance(hooks, dict):
        hooks = {}
        data["hooks"] = hooks
    existing = hooks.get("UserPromptSubmit")
    entries = existing if isinstance(existing, list) else []
    hooks["UserPromptSubmit"] = _dedupe_standard_hooks(entries, command)
    _atomic_write_json(config_path, data)
    return {"registered": True, "skipped": False, "config": str(config_path), "command": command}


def unregister_hook(target: str, config_path: Path) -> bool:
    if not config_path.is_file():
        return False
    data = _load_json(config_path)
    changed = False
    if target == "antigravity":
        if "adaptive-voice" in data:
            del data["adaptive-voice"]
            changed = True
    else:
        hooks = data.get("hooks")
        if isinstance(hooks, dict) and isinstance(hooks.get("UserPromptSubmit"), list):
            before = len(hooks["UserPromptSubmit"])
            hooks["UserPromptSubmit"] = [
                entry for entry in hooks["UserPromptSubmit"]
                if not (
                    isinstance(entry, dict)
                    and isinstance(entry.get("hooks"), list)
                    and any(isinstance(h, dict) and HOOK_MARKER in str(h.get("command") or "") for h in entry["hooks"])
                )
            ]
            changed = len(hooks["UserPromptSubmit"]) != before
    if changed:
        _atomic_write_json(config_path, data)
    return changed


def verify_hook(
    target: str,
    hook_script: Path,
    *,
    python_executable: str = "",
    shared_home: Path | None = None,
) -> tuple[bool, str]:
    py = python_executable or sys.executable
    cmd = [py, "-X", "utf8", str(hook_script), "--target", target]
    if shared_home is not None:
        cmd.extend(["--home", str(shared_home)])
    if target == "antigravity":
        payload = {"hookEventName": "PreInvocation", "invocationNum": 0, "lastUserInput": "/adaptive-voice"}
    else:
        payload = {"hook_event_name": "UserPromptSubmit", "prompt": "/adaptive-voice"}
    env = {**os.environ, "ADAPTIVE_VOICE_FORCE_HOOK": "1", "PYTHONUTF8": "1"}
    res = subprocess.run(
        cmd,
        input=json.dumps(payload, ensure_ascii=False),
        text=True, encoding="utf-8", errors="replace",
        capture_output=True, timeout=10, check=False, env=env,
    )
    if res.returncode != 0:
        return False, f"Hook 退出码 {res.returncode}: {res.stderr.strip()}"
    try:
        parsed = json.loads(res.stdout) if res.stdout.strip() else {}
    except json.JSONDecodeError as exc:
        return False, f"Hook 输出不是合法 JSON: {exc}"
    if target == "antigravity":
        ok = isinstance(parsed, dict) and "当前输出风格" in str(parsed.get("additionalContext") or "")
    else:
        ctx = str((parsed.get("hookSpecificOutput") or {}).get("additionalContext") or "")
        ok = "当前输出风格" in ctx
    return ok, ("Hook 干跑验证通过" if ok else f"Hook 输出未包含预期风格状态：{res.stdout[:200]}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Adaptive Voice 独立安装与 Hook 注册工具")
    parser.add_argument(
        "--targets",
        default="",
        help="逗号分隔的目标宿主：codex,claude,antigravity（留空自动检测）",
    )
    parser.add_argument(
        "--shared-home",
        default="",
        help="可选：让所有宿主共用同一份模式与画像目录（例如 ~/.adaptive-voice）",
    )
    parser.add_argument("--no-hook", action="store_true", help="仅复制 Skill 文件，不注册独立 Hook")
    parser.add_argument("--force-hook", action="store_true", help="即使检测到 AgentRelay 也强制注册独立 Hook")
    parser.add_argument("--uninstall", action="store_true", help="卸载已注册的独立 Hook（保留用户画像文件）")
    parser.add_argument("--verify", action="store_true", help="安装后执行 Hook 协议干跑校验")
    args = parser.parse_args(argv)

    targets = (
        [item.strip().lower() for item in args.targets.split(",") if item.strip()]
        if args.targets
        else detect_installed_targets()
    )
    homes = target_homes()
    shared_home = Path(args.shared_home).expanduser().resolve() if args.shared_home else None

    for target in targets:
        if target not in homes:
            print(f"[跳过] 不支持的宿主：{target}", file=sys.stderr)
            continue
        meta = homes[target]
        config_path = meta["hook_config"]
        assert config_path is not None
        if args.uninstall:
            removed = unregister_hook(target, config_path)
            print(f"[{target}] {'已移除独立 Hook' if removed else '未发现独立 Hook'}（用户画像文件已保留）")
            continue
        skill_dir = meta["skill_dir"]
        assert skill_dir is not None
        info = install_skill_files(skill_dir, meta["command_file"], shared_home=shared_home)
        print(f"[{target}] 已同步 {info['copied']} 个文件到 {info['skill_dir']}（已有画像已保护）")
        hook_script = skill_dir / "hooks" / "adaptive_voice_hook.py"
        if not args.no_hook:
            hook_res = register_hook(
                target, config_path, hook_script,
                shared_home=shared_home, force_hook=args.force_hook,
            )
            if hook_res.get("registered"):
                print(f"[{target}] 已注册独立 Hook：{hook_res['config']}")
            else:
                print(f"[{target}] {hook_res.get('reason')}")
        if args.verify:
            ok, detail = verify_hook(target, hook_script, shared_home=shared_home)
            print(f"[{target}] {'[正常]' if ok else '[失败]'} {detail}")
            if not ok:
                return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
