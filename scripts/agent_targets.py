#!/usr/bin/env python3
"""Agent 安装目标：注册 Hook、安装 Skill、安装后验证。

每个目标 Agent 的 Hook 机制不同：
- codex：$CODEX_HOME/hooks.json（现有流程，在 scripts/installer.py 中）。
- claude：~/.claude/settings.json 的 hooks 块，stdin/stdout 协议与 Codex 兼容。
- hermes：~/.hermes/config.yaml 的 hooks 块，stdout 需要 {"context": ...}，由 shim 翻译。
- pi：~/.pi/agent/extensions/agent-relay.ts，TS 扩展调起 shim 并注入 message。
- opencode：无上下文注入事件，仅安装 Skill 供手动调用。
"""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime
from collections.abc import Iterable
from pathlib import Path

try:
    from . import approval_policy
except ImportError:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import approval_policy


class TargetError(RuntimeError):
    """某个目标的注册或验证无法安全继续时抛出。"""


try:
    from .stdio_encoding import configure_utf8_stdio as _configure_utf8_stdio
except ImportError:
    from stdio_encoding import configure_utf8_stdio as _configure_utf8_stdio


HOOK_TIMEOUT = 15
PYTHON_UTF8_ARGS = ("-X", "utf8")
CLAUDE_EVENTS = ("SessionStart", "UserPromptSubmit", "PreToolUse", "PostToolUse", "Stop")
HERMES_EVENTS = {
    "pre_llm_call": "UserPromptSubmit",
    "post_tool_call": "PostToolUse",
    "subagent_stop": "Stop",
}
KIMI_EVENTS = (
    "SessionStart",
    "UserPromptSubmit",
    "PostToolUseFailure",
    "Stop",
)
ANTIGRAVITY_HOOK_KEY = "agentrelay"
ANTIGRAVITY_FLAT_EVENTS = ("SessionStart", "PreInvocation", "Stop")
ANTIGRAVITY_TOOL_EVENTS = ("PreToolUse", "PostToolUse")
ANTIGRAVITY_EVENTS = (*ANTIGRAVITY_FLAT_EVENTS, *ANTIGRAVITY_TOOL_EVENTS)


def kimi_code_home() -> Path:
    return Path(
        os.environ.get("KIMI_CODE_HOME", str(Path.home() / ".kimi-code"))
    ).expanduser()


def antigravity_home() -> Path:
    return Path(
        os.environ.get("ANTIGRAVITY_HOME", str(Path.home() / ".gemini" / "config"))
    ).expanduser()


def codex_home() -> Path:
    return Path(
        os.environ.get("CODEX_HOME", str(Path.home() / ".codex"))
    ).expanduser()


def agent_targets(home: Path | None = None) -> dict[str, dict]:
    """返回目标注册表；home 用于测试注入，默认按当前环境解析。"""
    base = (home or codex_home()).expanduser()
    user_home = Path.home()
    xdg = Path(os.environ.get("XDG_CONFIG_HOME", str(user_home / ".config")))
    return {
        "codex": {
            "id": "codex",
            "label": "Codex CLI",
            "detect": "codex",
            "level": "full",
            "level_note": "完整支持：Hook 计时、提醒和上下文注入",
            "skill_dir": base / "skills" / "agent-relay",
            "hook_dir": base / "hooks",
            "config_path": base / "hooks.json",
            "command_dir": base / "prompts",
        },
        "claude": {
            "id": "claude",
            "label": "Claude Code",
            "detect": "claude",
            "level": "full",
            "level_note": "完整支持：写入 ~/.claude/settings.json 的 hooks 块",
            "skill_dir": user_home / ".claude" / "skills" / "agent-relay",
            "hook_dir": base / "hooks",
            "config_path": user_home / ".claude" / "settings.json",
            "command_dir": user_home / ".claude" / "commands",
        },
        "pi": {
            "id": "pi",
            "label": "Pi",
            "detect": "pi",
            "level": "full",
            "level_note": "完整支持：生成 ~/.pi/agent/extensions/agent-relay.ts",
            "skill_dir": user_home / ".pi" / "agent" / "skills" / "agent-relay",
            "hook_dir": base / "hooks",
            "config_path": user_home / ".pi" / "agent" / "extensions" / "agent-relay.ts",
        },
        "opencode": {
            "id": "opencode",
            "label": "OpenCode",
            "detect": "opencode",
            "level": "skill-only",
            "level_note": "仅安装 Skill：OpenCode 没有 prompt 提交时注入上下文的 Hook 事件，自动提醒不可用",
            "skill_dir": xdg / "opencode" / "skills" / "agent-relay",
            "hook_dir": base / "hooks",
            "config_path": None,
            "command_dir": xdg / "opencode" / "commands",
        },
        "hermes": {
            "id": "hermes",
            "label": "Hermes",
            "detect": "hermes",
            "level": "full",
            "level_note": "完整支持：写入 ~/.hermes/config.yaml 的 hooks 块；首次触发需在终端确认 consent",
            "skill_dir": user_home / ".hermes" / "skills" / "agent-relay",
            "hook_dir": base / "hooks",
            "config_path": user_home / ".hermes" / "config.yaml",
        },
        "kimi": {
            "id": "kimi",
            "label": "Kimi Code",
            "detect": "kimi",
            "level": "full",
            "level_note": "完整支持：写入 $KIMI_CODE_HOME/config.toml 的 [[hooks]]；提醒经 Stop 事件注入上下文，失败重试经 PostToolUseFailure 计数",
            "skill_dir": kimi_code_home() / "skills" / "agent-relay",
            "hook_dir": base / "hooks",
            "config_path": kimi_code_home() / "config.toml",
        },
        "antigravity": {
            "id": "antigravity",
            "label": "Antigravity",
            "detect": "agy",
            "level": "full",
            "level_note": "完整支持：写入 ~/.gemini/config/hooks.json 的 agentrelay 钩子组与 skills/",
            "skill_dir": antigravity_home() / "skills" / "agent-relay",
            "hook_dir": base / "hooks",
            "config_path": antigravity_home() / "hooks.json",
        },
    }


UNSUPPORTED_AGENTS = (
    {
        "id": "deepseek-cli",
        "label": "DeepSeek CLI",
        "reason": "deepseek-cli 没有 Hook、插件或 Skill 机制，无法接入自动提醒；"
                  "DeepSeek 网页版请通过“线上模型”作为外援 Provider 使用。",
    },
)


def detect_agents(targets: dict[str, dict]) -> dict[str, bool]:
    detected: dict[str, bool] = {}
    for target_id, meta in targets.items():
        found = bool(shutil.which(str(meta["detect"])))
        if not found and target_id == "antigravity":
            config_path = meta.get("config_path")
            found = bool(shutil.which("antigravity")) or (
                config_path is not None and Path(config_path).parent.is_dir()
            )
        detected[target_id] = found
    return detected


def atomic_write_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=path.parent
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(value, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def backup_file(path: Path, tag: str) -> Path | None:
    if not path.is_file():
        return None
    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    backup = path.with_name(f"{path.name}.{tag}.{timestamp}")
    shutil.copy2(path, backup)
    return backup


def is_agent_relay_hook(hook) -> bool:
    return isinstance(hook, dict) and (
        "agent_relay_hook" in str(hook.get("command", ""))
        or "agentrelay_hook_shim" in str(hook.get("command", ""))
    )


def agent_relay_hooks(entries: list) -> list[dict]:
    return [
        hook for entry in entries if isinstance(entry, dict)
        for hook in entry.get("hooks", []) if isinstance(entry.get("hooks"), list)
        and is_agent_relay_hook(hook)
    ]


def dedupe_agent_relay_entries(entries: list, command: str, timeout: int) -> tuple[bool, bool]:
    """Keep one AgentRelay hook per event, normalizing it to `command`.

    Returns ``(seen_owned, changed)``. Unrelated hooks and their entries are
    preserved; entries left empty because only duplicates were removed are
    dropped.
    """
    merged_entries = []
    seen_owned = False
    changed = False
    for entry in entries:
        if not isinstance(entry, dict) or not isinstance(entry.get("hooks"), list):
            merged_entries.append(entry)
            continue
        kept_hooks = []
        for hook in entry["hooks"]:
            if not is_agent_relay_hook(hook):
                kept_hooks.append(hook)
                continue
            if seen_owned:
                changed = True
                continue
            seen_owned = True
            desired = {**hook, "type": "command", "command": command, "timeout": timeout}
            if desired != hook:
                changed = True
            kept_hooks.append(desired)
        if kept_hooks:
            merged_entries.append({**entry, "hooks": kept_hooks})
        elif entry["hooks"]:
            changed = True
        else:
            merged_entries.append(entry)
    entries[:] = merged_entries
    return seen_owned, changed


def find_agent_relay_hook(entries: list):
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        nested = entry.get("hooks")
        if not isinstance(nested, list):
            continue
        for hook in nested:
            if is_agent_relay_hook(hook):
                return hook
    return None


def build_command(parts: list[str]) -> str:
    if os.name == "nt":
        return subprocess.list2cmdline(parts)
    return shlex.join(parts)


def shim_command(
    venv_python: Path,
    shim_path: Path,
    target: str,
    event: str = "",
) -> str:
    parts = [
        str(venv_python),
        *PYTHON_UTF8_ARGS,
        str(shim_path),
        "--target",
        target,
    ]
    if event:
        parts.extend(["--event", event])
    # Agent hooks run through a POSIX shell (Git Bash on Windows), so native
    # list2cmdline quoting would let Bash consume Windows path backslashes.
    command = shlex.join(parts)
    # 其他管理器可能整体搬移 Skill 目录；shim 不在时静默放行，绝不阻塞宿主。
    exists_check = str(shim_path).replace("\\", "/") if os.name == "nt" else str(shim_path)
    return f"if [ -f {shlex.quote(exists_check)} ]; then exec {command}; fi; exit 0"


def antigravity_shim_command(
    venv_python: Path,
    shim_path: Path,
    event: str,
    platform_name: str | None = None,
) -> str:
    """生成 Antigravity 钩子命令（Unix 走 sh -c，Windows 走 cmd /c，缺失时输出合法 JSON）。"""
    parts = [
        str(venv_python),
        *PYTHON_UTF8_ARGS,
        str(shim_path),
        "--target",
        "antigravity",
        "--event",
        event,
    ]
    if event == "PreToolUse":
        fallback = '{"decision":"allow"}'
    elif event == "Stop":
        fallback = '{"decision":""}'
    else:
        fallback = "{}"
    if (platform_name or os.name) == "nt":
        cmd = subprocess.list2cmdline(parts)
        escaped_shim = str(shim_path).replace('"', '""')
        # else 分支不加外层括号，避免路径含 (x86) 等括号字符时被 cmd.exe 提前闭合。
        return f'if not exist "{escaped_shim}" (echo {fallback}) else {cmd}'
    command = shlex.join(parts)
    return (
        f"if [ -f {shlex.quote(str(shim_path))} ]; then exec {command}; fi; "
        f"printf '%s\\n' {shlex.quote(fallback)}"
    )


def command_has_target(command: str, target: str) -> bool:
    """Return whether a registered command explicitly selects the target host."""
    text = str(command).replace('"', "").replace("'", "").replace(",", " ")
    return bool(re.search(
        "--target(?:=|\\s+)" + re.escape(target) + r"(?=$|[\s,\]]|\}|;)",
        text,
    ))


def command_uses_shim_target(command: str, target: str) -> bool:
    text = str(command)
    return "agentrelay_hook_shim" in text and command_has_target(text, target)


def install_managed_file(source: Path, destination: Path) -> bool:
    """原子安装文件；旧版本不一致时先备份。"""
    if source.is_symlink():
        raise TargetError(f"拒绝安装符号链接文件：{source}")
    if not source.is_file():
        raise TargetError(f"发布包缺少必要文件：{source}")
    if destination.is_symlink():
        raise TargetError(f"拒绝覆盖符号链接目标：{destination}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.is_file():
        if source.read_bytes() == destination.read_bytes():
            return False
        backup_file(destination, "before-agentrelay-update")
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{destination.name}.", suffix=".tmp", dir=destination.parent
    )
    os.close(descriptor)
    temporary = Path(temporary_name)
    try:
        shutil.copy2(source, temporary)
        os.replace(temporary, destination)
    finally:
        if temporary.exists():
            temporary.unlink()
    return True


def _regular_tree_files(
    root: Path,
    label: str,
    *,
    tolerate_symlinks: Iterable[str] = (),
) -> list[Path]:
    """Return regular files from a tree while rejecting links and special files.

    ``tolerate_symlinks`` names relative path prefixes that may hold user-owned
    links (a shared profile, for example). Those entries are left untouched:
    they are neither followed nor installed, so an upgrade cannot rewrite them.
    """

    if root.is_symlink():
        raise TargetError(f"{label}不能是符号链接：{root}")
    if not root.exists():
        raise TargetError(f"{label}不存在：{root}")
    if not root.is_dir():
        raise TargetError(f"{label}不是目录：{root}")

    tolerated = tuple(Path(value) for value in tolerate_symlinks)

    def is_tolerated(relative: Path) -> bool:
        return any(
            relative == prefix or prefix in relative.parents
            for prefix in tolerated
        )

    files: list[Path] = []
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root)
        tolerated_entry = is_tolerated(relative)
        if path.is_symlink():
            if tolerated_entry:
                continue
            raise TargetError(f"{label}包含符号链接：{path}")
        if tolerated_entry:
            continue
        if path.is_file():
            files.append(path)
        elif not path.is_dir():
            raise TargetError(f"{label}包含非普通文件：{path}")
    return files


def install_skill_tree_to(
    source: Path,
    destination: Path,
    extra_files: Path | Iterable[Path] | None = None,
    *,
    preserve_paths: Iterable[str] = (),
) -> dict[str, int]:
    """Recursively install a Skill tree without following links.

    Existing files are backed up before replacement. Extra files keep their own
    basename, which lets catalog installs attach a shared LICENSE to each Skill.
    ``preserve_paths`` are user-owned subtrees that must keep whatever is on disk.
    """

    source = Path(source)
    destination = Path(destination)
    source_files = _regular_tree_files(source, "Skill 源目录")

    if destination.is_symlink():
        raise TargetError(f"拒绝安装到符号链接目标：{destination}")
    if destination.exists() and not destination.is_dir():
        raise TargetError(f"Skill 安装目标不是目录：{destination}")
    if destination.exists():
        _regular_tree_files(
            destination, "Skill 安装目标", tolerate_symlinks=preserve_paths,
        )

    if destination.exists() and destination.resolve() == source.resolve():
        return {"installed": 0, "files": len(source_files)}

    try:
        destination.resolve().relative_to(source.resolve())
    except ValueError:
        pass
    else:
        raise TargetError("Skill 安装目标不能位于源目录内部")

    if extra_files is None:
        extras: list[Path] = []
    elif isinstance(extra_files, (str, Path)):
        extras = [Path(extra_files)]
    else:
        extras = [Path(path) for path in extra_files]

    planned: list[tuple[Path, Path]] = []
    seen_destinations: set[Path] = set()
    preserved = tuple(Path(value) for value in preserve_paths)
    for path in source_files:
        relative = path.relative_to(source)
        if any(relative == prefix or prefix in relative.parents for prefix in preserved):
            # Anything already on disk under a preserved prefix wins: a saved
            # profile or a link to one is never rewritten by an upgrade.
            if (destination / relative).exists() or (destination / relative).is_symlink():
                continue
        target_path = destination / relative
        if target_path in seen_destinations:
            raise TargetError(f"Skill 安装计划包含重复文件：{target_path}")
        seen_destinations.add(target_path)
        planned.append((path, target_path))

    for path in extras:
        if path.is_symlink():
            raise TargetError(f"附加文件不能是符号链接：{path}")
        if not path.is_file():
            raise TargetError(f"附加文件不存在：{path}")
        target_path = destination / path.name
        if target_path in seen_destinations:
            raise TargetError(f"附加文件与 Skill 内文件重名：{path.name}")
        seen_destinations.add(target_path)
        planned.append((path, target_path))

    installed = 0
    for source_path, destination_path in planned:
        if install_managed_file(source_path, destination_path):
            installed += 1
    return {"installed": installed, "files": len(planned)}


def replace_skill_tree_to(source: Path, destination: Path) -> dict[str, int]:
    """Atomically replace a downloaded Skill tree and retain the old tree."""

    source = Path(source)
    destination = Path(destination)
    source_files = _regular_tree_files(source, "Skill 源目录")
    if destination.is_symlink():
        raise TargetError(f"拒绝安装到符号链接目标：{destination}")
    if destination.exists() and not destination.is_dir():
        raise TargetError(f"Skill 安装目标不是目录：{destination}")

    destination.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(
        prefix=f".{destination.name}.agentrelay-staging.",
        dir=destination.parent,
    ))
    staging_tree = staging / destination.name
    backup: Path | None = None
    try:
        install_skill_tree_to(source, staging_tree)
        staged_count, staged_digest = _tree_sha256_tree(staging_tree)
        source_count, source_digest = _tree_sha256_tree(source)
        if (
            staged_count != source_count
            or staged_digest != source_digest
        ):
            raise TargetError("下载 Skill 的暂存内容校验失败")

        if destination.exists():
            _regular_tree_files(destination, "Skill 安装目标")
            timestamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
            backup = destination.with_name(
                f"{destination.name}.before-agentrelay-update.{timestamp}"
            )
            os.replace(destination, backup)
        try:
            os.replace(staging_tree, destination)
        except BaseException:
            # Any interruption after the old tree was moved away must put it
            # back; otherwise a failed update deletes the user's Skill.
            if backup is not None and backup.exists() and not destination.exists():
                os.replace(backup, destination)
                backup = None
            raise
    finally:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)
    return {"installed": len(source_files), "files": len(source_files)}


def _tree_sha256_tree(root: Path) -> tuple[int, str]:
    import hashlib

    files = _regular_tree_files(root, "Skill 目录")
    digest = hashlib.sha256()
    for path in files:
        relative = path.relative_to(root).as_posix()
        digest.update(relative.encode("utf-8"))
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return len(files), digest.hexdigest()


def install_catalog_skill_to(
    target: dict,
    project_root: Path,
    skill_id: str,
    catalog: dict | None = None,
    archive_source: Path | None = None,
) -> Path:
    """Install one bundled, downloaded, or locally discovered Skill."""

    try:
        from . import skill_catalog
    except ImportError:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import skill_catalog

    try:
        catalog = catalog or skill_catalog.load_catalog(project_root)
        entry = skill_catalog.catalog_skill_entry(catalog, skill_id)
        if not skill_catalog.skill_is_installable(entry):
            reason = str(entry.get("restriction") or "")
            detail = f"：{reason}" if reason else ""
            raise skill_catalog.CatalogError(
                f"Skill cannot be installed: {skill_id}{detail}"
            )
        destination = Path(target["skill_dir"]).parent / skill_id
        if entry.get("install_method") == skill_catalog.OFFICIAL_DOWNLOAD_METHOD:
            with skill_catalog.official_skill_source(
                skill_id, archive_source=archive_source
            ) as source:
                replace_skill_tree_to(source, destination)
            return destination
        source = skill_catalog.skill_source_dir(project_root, catalog, skill_id)
        extra_files = skill_catalog.skill_extra_files(
            project_root, catalog, skill_id
        )
    except skill_catalog.CatalogError as exc:
        raise TargetError(str(exc)) from exc
    install_skill_tree_to(
        source,
        destination,
        extra_files,
        preserve_paths=("profiles",) if skill_id == "adaptive-voice" else (),
    )
    return destination


def install_skill_to(
    target: dict,
    project_root: Path,
    skill_files: tuple[str, ...],
    script_files: tuple[str, ...],
    config_files: tuple[str, ...],
    reference_files: tuple[str, ...],
    skill_name: str = "agent-relay",
) -> None:
    """把 Skill 目录完整装到目标 Agent 的 skills 目录。"""
    destination_root = Path(target["skill_dir"])
    for filename in skill_files:
        install_managed_file(
            project_root / "skills" / skill_name / filename,
            destination_root / filename,
        )
    for filename in (*script_files, *config_files):
        install_managed_file(
            project_root / "scripts" / filename,
            destination_root / "scripts" / filename,
        )
    for filename in reference_files:
        install_managed_file(
            project_root / "skills" / skill_name / "references" / filename,
            destination_root / "references" / filename,
        )


def install_adaptive_voice_to(target: dict, source: Path) -> dict[str, int]:
    """Install only the public skill; never overwrite saved personal profiles."""
    source = Path(source)
    destination = Path(target["skill_dir"]).with_name("adaptive-voice")
    _regular_tree_files(source, "Adaptive Voice 源目录")
    files = [
        path for path in source.rglob("*")
        if path.is_file()
        and path.relative_to(source).parts[0] not in {"profiles", ".git"}
    ]
    with tempfile.TemporaryDirectory(prefix="agentrelay-adaptive-voice-") as directory:
        staging = Path(directory) / "adaptive-voice"
        for path in files:
            target_path = staging / path.relative_to(source)
            target_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target_path)
        default_target = destination / "profiles" / "default.md"
        if not default_target.exists() and not default_target.is_symlink():
            default_profile = staging / "profiles" / "default.md"
            default_profile.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source / "profiles" / "default.md", default_profile)
        agents = staging / "profiles" / "agents"
        agents.mkdir(parents=True, exist_ok=True)
        example = source / "profiles" / "agents" / "codex.example.md"
        if example.is_file():
            shutil.copyfile(example, agents / example.name)
        (agents / ".gitkeep").touch()
        result = install_skill_tree_to(
            staging, destination, preserve_paths=("profiles",),
        )
        command_dir = target.get("command_dir")
        command_source = destination / "commands" / "adaptive-voice.md"
        if command_dir and command_source.is_file():
            install_managed_file(command_source, Path(command_dir) / command_source.name)
        return result


SLASH_COMMAND_DESCRIPTIONS = {
    "agent-approval": "设置哪些操作需要你先确认",
    "agent-audit": "查看当前任务还缺哪些验收",
    "agent-fusion": "让助手分担耗时调查、批量阅读或独立实现",
    "adaptive-voice": "切换 Agent 的说话风格",
}

SLASH_COMMANDS = {
    "agent-approval": "打开 AgentRelay 权限设置。输入 /agent-approval 查看；输入 /agent-approval 1、2、3 选择 strict、standard、relaxed。输入 /agent-approval apps 查看已允许关闭的应用，输入 /agent-approval forget <应用名> 撤销。",
    "agent-audit": "只查看当前交付审计状态，不代表审计通过，也不要开始修改。",
    "agent-fusion": "检查 AgentRelay Fusion 状态，按当前任务需要调用 agent-fusion Skill；不可用就本地继续，不要等待。",
    "adaptive-voice": "管理 Adaptive Voice 输出风格。/adaptive-voice 查看；/adaptive-voice normal|eli5|expert|adaptive 切换；/adaptive-voice clear 恢复正常；/adaptive-voice learn 仅在明确同意后保存个人画像。通过已安装的 adaptive-voice skill 或 agent-relay/scripts/voice_mode.py 操作，不要臆造新的风格配置。",
}


def install_slash_commands(target: dict, skill_dir: Path) -> list[Path]:
    directory = target.get("command_dir")
    if directory is None:
        return []
    installed = []
    for name, body in SLASH_COMMANDS.items():
        text = f"---\ndescription: {SLASH_COMMAND_DESCRIPTIONS[name]}\n---\n\n{body}\n"
        source = skill_dir / "commands" / f"{name}.md"
        source.parent.mkdir(parents=True, exist_ok=True)
        source.write_text(text, encoding="utf-8")
        destination = Path(directory) / f"{name}.md"
        install_managed_file(source, destination)
        installed.append(destination)
    return installed


def remove_slash_commands(target: dict) -> list[Path]:
    removed = []
    directory = target.get("command_dir")
    if directory is None:
        return removed
    for name in SLASH_COMMANDS:
        path = Path(directory) / f"{name}.md"
        if path.is_file() and not path.is_symlink():
            backup_file(path, "before-agentrelay-uninstall")
            path.unlink()
            removed.append(path)
    return removed


def _remove_agent_relay_registration(target_id: str, target: dict) -> list[Path]:
    """Remove host hook registrations without touching Skill directories."""
    config_path = target.get("config_path")
    if config_path is None:
        return []
    path = Path(config_path)
    if target_id == "pi":
        changes = []
        for managed_path in (path, path.with_name("agent-message.ts")):
            if managed_path.is_symlink():
                raise TargetError(f"拒绝卸载符号链接 Pi 扩展：{managed_path}")
            if managed_path.is_file():
                backup_file(managed_path, "before-agentrelay-uninstall")
                managed_path.unlink()
                changes.append(managed_path)
        return changes
    if not path.is_file():
        return []
    backup_file(path, "before-agentrelay-uninstall")
    changes = [path]
    if target_id in {"codex", "claude"}:
        config = json.loads(path.read_text(encoding="utf-8"))
        hooks = config.get("hooks") or {}
        for event, entries in list(hooks.items()):
            if not isinstance(entries, list):
                continue
            kept = []
            for entry in entries:
                nested = entry.get("hooks") if isinstance(entry, dict) else None
                if isinstance(nested, list):
                    nested = [hook for hook in nested if not (
                        isinstance(hook, dict) and (
                            "agent_relay_hook" in str(hook.get("command", ""))
                            or "agentrelay_hook_shim" in str(hook.get("command", ""))
                        )
                    )]
                    if nested:
                        entry["hooks"] = nested
                        kept.append(entry)
                else:
                    kept.append(entry)
            hooks[event] = kept
        atomic_write_json(path, config)
    elif target_id == "kimi":
        preamble, blocks = _split_toml_hook_blocks(path.read_text(encoding="utf-8"))
        kept = [block for block in blocks if "agentrelay_hook_shim" not in "\n".join(block)]
        sections = ["\n".join(preamble).rstrip("\n")] if preamble else []
        sections.extend("[[hooks]]\n" + "\n".join(block).rstrip("\n") for block in kept)
        path.write_text("\n\n".join(sections) + ("\n" if sections else ""), encoding="utf-8")
    elif target_id == "hermes":
        import yaml
        config = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        for event, entries in list((config.get("hooks") or {}).items()):
            if isinstance(entries, list):
                config["hooks"][event] = [item for item in entries if "agentrelay_hook_shim" not in str(item.get("command", ""))]
        path.write_text(yaml.safe_dump(config, allow_unicode=True, sort_keys=False), encoding="utf-8")
    elif target_id == "antigravity":
        config = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(config, dict):
            removed_any = False
            for key in list(config.keys()):
                if key == ANTIGRAVITY_HOOK_KEY or _antigravity_group_is_agentrelay(config[key]):
                    config.pop(key, None)
                    removed_any = True
            if removed_any:
                atomic_write_json(path, config)
    return changes


def unregister_agent_relay(target_id: str, target: dict) -> list[str]:
    """Remove only AgentRelay-owned registrations, preserving other entries."""
    # Remove hook registrations first. If config cleanup fails, the Skill files
    # must remain so no host is left pointing at a moved shim.
    changes = _remove_agent_relay_registration(target_id, target)
    changes.extend(remove_slash_commands(target))
    for skill_name in ("agent-relay", "agent-image", "agent-fusion"):
        directory = Path(target["skill_dir"]).with_name(skill_name)
        if directory.is_symlink():
            continue
        if directory.is_dir():
            # Preserve encrypted configuration, keys and other user files. Never
            # move the entire Skill directory merely to remove our registrations.
            stamp = datetime.now().strftime('%Y%m%d-%H%M%S-%f')
            source = Path(__file__).resolve().parents[1] / "skills" / skill_name
            owned = {
                path.relative_to(source) for path in source.rglob("*")
                if path.is_file() and not path.is_symlink()
            }
            for path in sorted(directory.rglob("*"), reverse=True):
                if path.is_symlink() or not path.is_file():
                    continue
                relative = path.relative_to(directory)
                if relative not in owned:
                    continue
                backup = directory.with_name(
                    f"{directory.name}.before-agentrelay-uninstall.{stamp}"
                ) / relative
                backup.parent.mkdir(parents=True, exist_ok=True)
                os.replace(path, backup)
                changes.append(backup)
            for path in sorted(directory.rglob("*"), key=lambda item: len(item.parts), reverse=True):
                if path.is_dir() and not path.is_symlink():
                    try:
                        path.rmdir()
                    except OSError:
                        pass
    return [str(path) for path in changes]


def register_claude(settings_path: Path, command: str) -> bool:
    """向 Claude Code 的 settings.json 合并 hooks；保留用户已有配置。"""
    if settings_path.is_file():
        try:
            config = json.loads(settings_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise TargetError(
                f"无法安全合并格式无效的 {settings_path}：{exc}"
            ) from exc
        if not isinstance(config, dict):
            raise TargetError(f"{settings_path} 的根节点必须是 JSON 对象")
    else:
        config = {}

    hooks = config.setdefault("hooks", {})
    if not isinstance(hooks, dict):
        raise TargetError(f"{settings_path} 中的 hooks 必须是 JSON 对象")

    changed = False
    for event in CLAUDE_EVENTS:
        entries = hooks.setdefault(event, [])
        if not isinstance(entries, list):
            raise TargetError(f"{settings_path} 中的 hooks.{event} 必须是 JSON 数组")
        seen_owned, event_changed = dedupe_agent_relay_entries(
            entries, command, HOOK_TIMEOUT,
        )
        changed = changed or event_changed
        if not seen_owned:
            entries.append(
                {"hooks": [{"type": "command", "command": command, "timeout": HOOK_TIMEOUT}]}
            )
            changed = True

    if not changed:
        return False
    backup_file(settings_path, "before-agentrelay-install")
    atomic_write_json(settings_path, config)
    return True


def register_hermes_with_yaml(config_path: Path, entries: dict[str, list[dict]]) -> bool:
    """合并 ~/.hermes/config.yaml 的 hooks 块。需要在有 PyYAML 的环境运行。"""
    try:
        import yaml
    except ImportError as exc:
        raise TargetError("合并 Hermes 配置需要 PyYAML（AgentRelay 虚拟环境已安装）") from exc

    if config_path.is_file():
        data = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
        if not isinstance(data, dict):
            raise TargetError(f"{config_path} 的根节点必须是 YAML 映射")
    else:
        data = {}

    hooks = data.setdefault("hooks", {})
    if not isinstance(hooks, dict):
        raise TargetError(f"{config_path} 中的 hooks 必须是 YAML 映射")

    changed = False
    for event, items in entries.items():
        existing = hooks.setdefault(event, [])
        if not isinstance(existing, list):
            raise TargetError(f"{config_path} 中的 hooks.{event} 必须是 YAML 列表")
        for item in items:
            normalized_existing = []
            seen_owned = False
            for entry in existing:
                is_owned = isinstance(entry, dict) and (
                    "agentrelay_hook_shim" in str(entry.get("command", ""))
                    or "--target hermes" in str(entry.get("command", ""))
                    or "agent_relay_hook" in str(entry.get("command", ""))
                )
                if not is_owned:
                    normalized_existing.append(entry)
                    continue
                if seen_owned:
                    changed = True
                    continue
                seen_owned = True
                if entry.get("command") != item["command"] or entry.get("timeout") != item.get("timeout"):
                    updated = {**entry, **item}
                    normalized_existing.append(updated)
                    changed = True
                else:
                    normalized_existing.append(entry)
            if not seen_owned:
                normalized_existing.append(dict(item))
                changed = True
            existing[:] = normalized_existing

    if not changed:
        return False
    backup_file(config_path, "before-agentrelay-install")
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(
        yaml.safe_dump(data, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )
    return True


def _antigravity_iter_handlers(group: object) -> list[tuple[str, dict]]:
    """遍历 Antigravity 单个顶层钩子组内的 (event, handler_dict)。"""
    found: list[tuple[str, dict]] = []
    if not isinstance(group, dict):
        return found
    for event, entries in group.items():
        if not isinstance(entries, list):
            continue
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            nested = entry.get("hooks")
            if isinstance(nested, list):
                for hook in nested:
                    if isinstance(hook, dict):
                        found.append((event, hook))
            elif "command" in entry:
                found.append((event, entry))
    return found


def _antigravity_group_is_agentrelay(group: object) -> bool:
    handlers = _antigravity_iter_handlers(group)
    return bool(handlers) and all(is_agent_relay_hook(hook) for _, hook in handlers)


def _antigravity_group_has_agentrelay(group: object) -> bool:
    return any(is_agent_relay_hook(hook) for _, hook in _antigravity_iter_handlers(group))


def register_antigravity(
    hooks_path: Path,
    venv_python: Path,
    shim_path: Path,
    *,
    platform_name: str | None = None,
) -> bool:
    """向 Antigravity 的 hooks.json 合并顶层 agentrelay 钩子组，保留用户其他钩子（如 orca-status）。"""
    if hooks_path.is_file():
        try:
            config = json.loads(hooks_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise TargetError(
                f"无法安全合并格式无效的 {hooks_path}：{exc}"
            ) from exc
        if not isinstance(config, dict):
            raise TargetError(f"{hooks_path} 的根节点必须是 JSON 对象")
    else:
        config = {}

    desired: dict[str, object] = {}
    for event in ANTIGRAVITY_FLAT_EVENTS:
        desired[event] = [
            {
                "type": "command",
                "command": antigravity_shim_command(
                    venv_python, shim_path, event, platform_name=platform_name
                ),
                "timeout": HOOK_TIMEOUT,
            }
        ]
    for event in ANTIGRAVITY_TOOL_EVENTS:
        desired[event] = [
            {
                "matcher": "*",
                "hooks": [
                    {
                        "type": "command",
                        "command": antigravity_shim_command(
                            venv_python, shim_path, event, platform_name=platform_name
                        ),
                        "timeout": HOOK_TIMEOUT,
                    }
                ],
            }
        ]

    changed = False
    for key in list(config.keys()):
        if key != ANTIGRAVITY_HOOK_KEY and _antigravity_group_is_agentrelay(config[key]):
            config.pop(key, None)
            changed = True

    if config.get(ANTIGRAVITY_HOOK_KEY) != desired:
        config[ANTIGRAVITY_HOOK_KEY] = desired
        changed = True

    if not changed:
        return False
    backup_file(hooks_path, "before-agentrelay-install")
    atomic_write_json(hooks_path, config)
    return True


def register_hermes(config_path: Path, venv_python: Path, shim_path: Path) -> bool:
    """通过虚拟环境 Python 执行 YAML 合并，避免要求系统 Python 安装 PyYAML。"""
    entries = {
        event: [{"command": shim_command(venv_python, shim_path, "hermes", canonical),
                 "timeout": HOOK_TIMEOUT}]
        for event, canonical in HERMES_EVENTS.items()
    }
    try:
        import yaml  # noqa: F401
    except ImportError:
        pass
    else:
        return register_hermes_with_yaml(config_path, entries)

    result = subprocess.run(
        [
            str(venv_python),
            *PYTHON_UTF8_ARGS,
            str(Path(__file__).resolve()),
            "register-hermes",
            str(config_path),
            json.dumps(entries, ensure_ascii=False),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if result.returncode != 0:
        raise TargetError(
            f"Hermes 配置合并失败：{result.stderr.strip() or result.stdout.strip()}"
        )
    return result.stdout.strip() == "changed"


PI_EXTENSION_TEMPLATE = """// AgentRelay 上下文注入扩展（由 AgentRelay 安装器生成，重新安装会覆盖此文件）
import agentRelayMessages from "./agent-message.ts";
import {{ execFile, spawnSync }} from "node:child_process";
import {{ existsSync }} from "node:fs";
import {{ homedir }} from "node:os";
import {{ dirname, join }} from "node:path";
import {{ fileURLToPath }} from "node:url";
import {{ Type }} from "typebox";

const IS_WIN = process.platform === "win32";
const HOME = homedir();
const CODEX_HOME = process.env.CODEX_HOME || join(HOME, ".codex");
const FUSION_TOOL_NAME = "agent_fusion_delegate";
const VENV = join(CODEX_HOME, "agentrelay-env");
const EXTENSION_DIR = dirname(fileURLToPath(import.meta.url));
const PI_AGENT_DIR = dirname(EXTENSION_DIR);
const PI_SKILLS = join(PI_AGENT_DIR, "skills");
const HOME_PI_SKILLS = join(HOME, ".pi", "agent", "skills");
const BACKSLASH = String.fromCharCode(92);

function firstExisting(candidates) {{
  return candidates.find((candidate) => {{
    try {{
      return Boolean(candidate && existsSync(candidate));
    }} catch {{
      return false;
    }}
  }}) ?? "";
}}

const SHIM = firstExisting([
  process.env.AGENTRELAY_SHIM,
  join(PI_SKILLS, "agent-relay", "scripts", "agentrelay_hook_shim.py"),
  join(HOME_PI_SKILLS, "agent-relay", "scripts", "agentrelay_hook_shim.py"),
  join(CODEX_HOME, "skills", "agent-relay", "scripts", "agentrelay_hook_shim.py"),
]);
const FUSION = firstExisting([
  process.env.AGENTRELAY_FUSION,
  join(PI_SKILLS, "agent-fusion", "scripts", "agent_fusion.py"),
  join(HOME_PI_SKILLS, "agent-fusion", "scripts", "agent_fusion.py"),
  join(CODEX_HOME, "skills", "agent-fusion", "scripts", "agent_fusion.py"),
]);
const APPROVAL = firstExisting([
  process.env.AGENTRELAY_APPROVAL,
  join(PI_SKILLS, "agent-relay", "scripts", "approval_policy.py"),
  join(HOME_PI_SKILLS, "agent-relay", "scripts", "approval_policy.py"),
  join(CODEX_HOME, "skills", "agent-relay", "scripts", "approval_policy.py"),
]);
const VENV_PYTHONS = IS_WIN
  ? [
      join(VENV, "Scripts", "python.exe"),
      join(VENV, "bin", "python"),
    ]
  : [
      join(VENV, "bin", "python"),
      join(VENV, "Scripts", "python.exe"),
    ];
const PYTHON_CANDIDATES = [
  process.env.AGENTRELAY_PYTHON,
  ...VENV_PYTHONS,
  IS_WIN ? "py" : "python3",
  IS_WIN ? "python" : "python",
].filter(Boolean);
const PYTHON_ARGS = ["-X", "utf8"];

const fusionDelegateSchema = Type.Object({{
  task: Type.String({{
    description: "Self-contained unit of work: what to do, and where.",
  }}),
  context: Type.Optional(Type.String({{
    description: "Plan, constraints, and decisions the sidekick cannot see.",
  }})),
  expect: Type.Optional(Type.String({{
    description: "What to report back.",
  }})),
}});

let resolvedPython;

function pythonCommand() {{
  if (resolvedPython !== undefined) return resolvedPython;
  for (const candidate of PYTHON_CANDIDATES) {{
    const looksLikePath = candidate.includes("/")
      || candidate.includes(BACKSLASH)
      || candidate.includes(":");
    if (looksLikePath && !existsSync(candidate)) continue;
    try {{
      const probe = spawnSync(candidate, [...PYTHON_ARGS, "--version"], {{
        encoding: "utf-8",
        timeout: 2000,
      }});
      if (!probe?.error && probe?.status === 0) {{
        resolvedPython = candidate;
        return candidate;
      }}
    }} catch {{
      // Try the next interpreter instead of blocking the host Agent.
    }}
  }}
  resolvedPython = null;
  return null;
}}

function runPython(script, args, options) {{
  if (!script || !existsSync(script)) return null;
  const python = pythonCommand();
  if (!python) return null;
  try {{
    return spawnSync(python, [...PYTHON_ARGS, script, ...args], options);
  }} catch {{
    return null;
  }}
}}

function relay(payload) {{
  let rawPayload;
  try {{
    rawPayload = JSON.stringify(payload);
  }} catch {{
    return {{ context: "", card: "", denial: "", stopBlock: "" }};
  }}
  const res = runPython(
    SHIM,
    ["--target", "pi", "--event", payload.hook_event_name || "UserPromptSubmit"],
    {{
      input: rawPayload,
      encoding: "utf-8",
      timeout: 12000,
    }},
  );
  if (!res || res.status !== 0 || !res.stdout) {{
    return {{ context: "", card: "", denial: "", stopBlock: "" }};
  }}
  try {{
    const out = JSON.parse(String(res.stdout).trim());
    return {{
      context: out?.hookSpecificOutput?.additionalContext ?? out?.additionalContext ?? "",
      card: out?.systemMessage ?? "",
      denial: out?.hookSpecificOutput?.permissionDecision === "deny"
        ? String(out?.hookSpecificOutput?.permissionDecisionReason || out?.systemMessage || "操作未获批准")
        : "",
      stopBlock: out?.decision === "block"
        ? String(out?.reason || out?.systemMessage || "任务尚未完成")
        : "",
    }};
  }} catch {{
    return {{ context: "", card: "", denial: "", stopBlock: "" }};
  }}
}}

function fusion(args) {{
  if (!FUSION) {{
    return {{ result: null, status: null, error: "Agent Fusion 文件未安装" }};
  }}
  const res = runPython(FUSION, args, {{
    encoding: "utf-8",
    timeout: 5000,
  }});
  if (!res) {{
    return {{ result: null, status: null, error: "未找到可用的 AgentRelay Python" }};
  }}
  return {{
    result: parseFusionOutput(res?.stdout),
    status: res?.status ?? null,
    error: String(res?.stderr ?? "").trim(),
  }};
}}

function approval(args) {{
  const res = runPython(APPROVAL, args, {{ encoding: "utf-8", timeout: 5000 }});
  return {{
    stdout: String(res?.stdout ?? "").trim(),
    stderr: String(res?.stderr ?? res?.error?.message ?? "").trim(),
    status: res?.status ?? null,
  }};
}}

function approvalResult(outcome) {{
  try {{
    return JSON.parse(outcome.stdout);
  }} catch {{
    return null;
  }}
}}

const APPROVAL_MENU_MODES = [
  {{ id: "1", mode: "strict", label: "严格", description: "写入先确认；完整需求/diff/行为/视觉/主审/独立审计通过才完成" }},
  {{ id: "2", mode: "standard", label: "标准（默认）", description: "小改轻量检查；单点样式只验目标/边界，复杂/共享/高风险自动升级" }},
  {{ id: "3", mode: "relaxed", label: "宽松", description: "小任务不做正式审计；大型/多文件/多目标/共享/高风险才审计" }},
];

function approvalMenuText(item) {{
  return item.id + ". " + item.label + " - " + item.description;
}}

async function approvalMenu(ctx) {{
  const selected = await ctx.ui.select(
    "Agent Approval 权限设置\\n选择 1、2、3；取消不会修改配置。切换模式不会批准当前待确认任务。",
    APPROVAL_MENU_MODES.map(approvalMenuText),
  );
  const item = APPROVAL_MENU_MODES.find((entry) => approvalMenuText(entry) === selected);
  if (!item) return;
  await approvalCommand(item.id, ctx);
}}

async function approvalCommand(args, ctx) {{
  const value = String(args || "").trim();
  if (!value) {{
    if (!ctx.hasUI) {{
      ctx.ui.notify("非交互模式请使用：/agent-approval [1|2|3]", "warning");
      return;
    }}
    await approvalMenu(ctx);
    return;
  }}
  if (!/^[1-3]$/.test(value)) {{
    ctx.ui.notify("权限模式请输入 1、2、3：1=严格，2=标准（默认），3=宽松", "warning");
    return;
  }}
  const outcome = approval([value]);
  const result = approvalResult(outcome);
  if (outcome.status !== 0 || !result?.mode) {{
    ctx.ui.notify("权限设置保存失败：" + (outcome.stderr || "无法读取设置结果"), "error");
    return;
  }}
  const verify = approvalResult(approval(["show"]));
  if (verify?.mode !== result.mode) {{
    ctx.ui.notify("权限设置回读不一致，请检查配置目录写入权限", "error");
    return;
  }}
  const item = APPROVAL_MENU_MODES.find((entry) => entry.mode === result.mode);
  ctx.ui.notify(
    "Agent Approval 已保存并回读验证\\n"
      + item.id + ". " + item.label + "：" + item.description + "\\n"
      + "配置：" + result.path + "\\n"
      + "当前待确认任务仍需单独批准；危险命令和越界门禁不变。",
    "info",
  );
}}

function parseFusionOutput(output) {{
  const stdout = String(output ?? "").trim();
  const line = stdout.split(/\\r?\\n/).find((item) => item.startsWith("AGENT_FUSION_RESULT="));
  let result = null;
  if (line) {{
    try {{
      result = JSON.parse(line.slice("AGENT_FUSION_RESULT=".length));
    }} catch {{
      result = null;
    }}
  }}
  return result;
}}

function runPythonAsync(script, args, options = {{}}) {{
  return new Promise((resolve) => {{
    if (!script || !existsSync(script)) {{
      resolve({{ result: null, status: null, error: "Agent Fusion 文件未安装" }});
      return;
    }}
    const python = pythonCommand();
    if (!python) {{
      resolve({{ result: null, status: null, error: "未找到可用的 AgentRelay Python" }});
      return;
    }}
    try {{
      execFile(
        python,
        [...PYTHON_ARGS, script, ...args],
        {{
          encoding: "utf-8",
          maxBuffer: 32 * 1024 * 1024,
          signal: options.signal,
        }},
        (error, stdout, stderr) => {{
          const status = typeof error?.code === "number" ? error.code : (error ? 1 : 0);
          resolve({{
            result: parseFusionOutput(stdout),
            status,
            error: String(stderr || error?.message || "").trim(),
            cancelled: error?.name === "AbortError",
          }});
        }},
      );
    }} catch (error) {{
      resolve({{
        result: null,
        status: 1,
        error: String(error?.message || error),
      }});
    }}
  }});
}}

async function fusionAsync(args, signal) {{
  if (!FUSION) {{
    return {{ result: null, status: null, error: "Agent Fusion 文件未安装" }};
  }}
  return runPythonAsync(FUSION, args, {{ signal }});
}}

function fusionStatus() {{
  return fusion(["status", "--json"]).result?.state ?? null;
}}

function syncFusionTool(pi, state) {{
  try {{
    const active = pi.getActiveTools();
    const present = active.includes(FUSION_TOOL_NAME);
    const available = Boolean(state?.delegable && FUSION && pythonCommand());
    if (available && !present) {{
      pi.setActiveTools([...active, FUSION_TOOL_NAME]);
    }} else if (!available && present) {{
      pi.setActiveTools(active.filter((tool) => tool !== FUSION_TOOL_NAME));
    }}
  }} catch {{
    // Extension tools may not be bound yet during initial loading.
  }}
}}

function fusionGuidance(state) {{
  if (!state?.delegable) return "";
  const toolMode = String(state.tool_mode || "readonly");
  return [
    "You are the main agent in a two-agent harness. `agent_fusion_delegate` hands work to AgentRelay Fusion, a persistent sidekick with its own tools and context. It cannot see this conversation, so put what it needs in `context`.",
    "Take minimal actions yourself. Default to delegating and monitoring, and keep the decisions that matter: the plan, the interpretation of ambiguity, and the final review.",
    "Use the sidekick before repeating bulky or isolated execution work locally: a test suite, a wide search, batch reading, a mechanical sweep, independent reproduction or verification, or a well-scoped implementation.",
    "When the deliverable is the judgment itself, do the work yourself.",
    "Delegate by how much output the work produces, not how many steps it takes: one command printing hundreds of lines belongs with the sidekick; a lookup answered in a line or two does not.",
    toolMode === "coding"
      ? "The sidekick edits files and runs commands unattended; review its changes and verification before accepting them."
      : "The sidekick is read-only: it investigates and verifies, while you apply every change.",
    "Continue local work if Fusion is unavailable or fails; do not block the main task.",
  ].join("\\n");
}}

function contextSessionId(ctx) {{
  const managed = typeof ctx?.sessionManager?.getSessionId === "function"
    ? ctx.sessionManager.getSessionId()
    : "";
  return String(
    managed
      || ctx?.sessionId
      || ctx?.session_id
      || process.env.PI_SESSION_ID
      || ""
  ).trim();
}}

function assistantText(message) {{
  const content = message?.content;
  if (typeof content === "string") return content.trim();
  if (!Array.isArray(content)) return "";
  return content
    .filter((part) => part?.type === "text" && typeof part?.text === "string")
    .map((part) => part.text)
    .join("")
    .trim();
}}

function lastAssistantText(messages) {{
  if (!Array.isArray(messages)) return "";
  for (let index = messages.length - 1; index >= 0; index -= 1) {{
    const message = messages[index];
    if (message?.role !== "assistant") continue;
    const text = assistantText(message);
    if (text) return text;
  }}
  return "";
}}

function fusionDelegateContext(params) {{
  const context = String(params?.context || "").trim();
  const expect = String(params?.expect || "").trim();
  if (!expect) return context;
  const expected = "Expected return:\\n" + expect;
  return context ? context + "\\n\\n" + expected : expected;
}}

function fusionEvidence(result) {{
  const parts = ["Fusion evidence"];
  if (result?.session_id) parts.push("session=" + String(result.session_id));
  if (result?.tool_mode) parts.push("mode=" + String(result.tool_mode));
  if (result?.steps !== undefined) parts.push("steps=" + String(result.steps));
  if (Array.isArray(result?.tools_used)) {{
    parts.push("tools_used=" + String(result.tools_used.length));
  }}
  if (result?.handoff_path) parts.push("handoff=" + String(result.handoff_path));
  return parts.join("; ");
}}

const FUSION_REASONS = {{
  FUSION_DISABLED: "Fusion 已关闭",
  FUSION_PROVIDER_NOT_CONFIGURED: "没有可用的 API 或本地 Provider",
  WEB_ASSIST_BETA_DISABLED: "Beta 网页测试协助未开启，网页 Provider 已阻止",
  FUSION_PROVIDER_NOT_FOUND: "配置的 Provider 已不存在",
  FUSION_PROVIDER_DISABLED: "配置的 Provider 已停用",
  FUSION_PROVIDER_NOT_READY: "Provider 缺少必要地址或模型名称",
  FUSION_PROVIDER_AMBIGUOUS: "Provider ID 同时匹配多个类型，请使用类型前缀",
  COMMANDER_ACTIVE: "Commander 正在运行，拥有最高优先级并强制停用 Fusion",
  COMMANDER_CHILD: "当前是 Commander 子 Agent，禁止调用 Fusion",
  FUSION_CHILD: "当前是 Fusion 子会话，禁止递归调用 Fusion 或 Commander",
  FUSION_TOOL_MODE_UNSUPPORTED: "网页 Provider 不支持 coding 工具模式，请改为 readonly",
  FUSION_BUSY: "该 Fusion 会话已有任务正在运行",
}};

function fusionReasonText(state) {{
  const reason = String(state?.reason || "");
  if (!reason || reason === "READY") return "就绪";
  return FUSION_REASONS[reason] || ("状态码 " + reason);
}}

function describeFusion(result) {{
  if (!result) return "Agent Fusion 状态不可读";
  if (result.status !== "success") return String(result.message || result.error || "Agent Fusion 操作失败");
  const state = result.state || {{}};
  const provider = state.provider?.ref || state.provider_id || "未配置";
  const status = state.delegable ? "可调用" : "不可调用";
  return "Agent Fusion：" + status
    + "；开关偏好 " + (state.enabled ? "开启" : "关闭")
    + "；运行态 " + (state.effective_enabled ? "开启" : "关闭")
    + "；工具模式 " + String(state.tool_mode || "readonly")
    + "；最多 " + String(state.max_steps || 8) + " 步"
    + "；Provider " + provider
    + "；说明：" + fusionReasonText(state);
}}

function fusionMenuText(item) {{
  return item.label + " - " + item.description;
}}

function fusionMenuChoice(items, selected) {{
  return items.find((item) => fusionMenuText(item) === selected);
}}

function fusionProviderDescription(kind) {{
  if (kind === "web") return "Beta 网页最后辅助；仅列出已显式开启 Beta 的可用项";
  if (kind === "local") return "本地模型 Provider，只调用本机配置，不访问云端";
  if (kind === "api") return "API Provider，使用已配置的接口、协议和模型";
  return "已配置的外部模型 Provider";
}}

async function fusionProviderMenu(ctx) {{
  const state = fusionStatus();
  if (!state) {{
    ctx.ui.notify("无法读取 Agent Fusion 状态，请检查 AgentRelay 安装", "error");
    return;
  }}
  const current = String(state.provider_id || "");
  const providers = Array.isArray(state.available_providers) ? state.available_providers : [];
  const items = providers
    .filter((provider) => provider && provider.ref)
    .map((provider) => ({{
      id: String(provider.ref),
      label: String(provider.ref) + (String(provider.ref) === current ? "（当前）" : ""),
      description: fusionProviderDescription(String(provider.kind || "")),
    }}));
  items.push({{
    id: "",
    label: "返回",
    description: "不修改当前 Provider",
  }});
  const selected = await ctx.ui.select(
    providers.length > 0
      ? "选择 Agent Fusion Provider（只列出本机已配置项，不探测登录）"
      : "没有可用 Provider，请先配置 API/本地；网页还需显式开启 Beta",
    items.map(fusionMenuText),
  );
  const item = fusionMenuChoice(items, selected);
  if (!item || !item.id) return;
  const outcome = fusion(["provider", item.id]);
  const level = outcome.result?.status === "success" ? "info" : "error";
  ctx.ui.notify(
    describeFusion(outcome.result || {{ status: "failed", error: outcome.error }}),
    level,
  );
}}

async function confirmFusionCoding(ctx) {{
  const choices = [
    "确认启用 coding - 允许 Fusion 修改工作区文件并执行命令",
    "取消 - 保持当前工具模式",
  ];
  const selected = await ctx.ui.select(
    "确定要启用 coding 模式吗？\\n"
      + "coding 模式会修改文件和执行命令，风险明显高于 readonly。",
    choices,
  );
  return selected === choices[0];
}}

async function fusionMenu(ctx) {{
  const state = fusionStatus();
  const current = state
    ? "当前：开关" + (state.enabled ? "开启" : "关闭")
      + "；工具模式 " + String(state.tool_mode || "readonly")
      + "；最多 " + String(state.max_steps || 8) + " 步"
      + "；" + (state.delegable ? "可调用" : fusionReasonText(state))
    : "当前：状态不可读";
  const items = [
    {{
      id: "status",
      label: "查看当前状态",
      description: "检查开关、Commander 最高优先级互斥和 Provider 是否可用",
    }},
    {{
      id: "on",
      label: "开启 Fusion",
      description: "保存开启偏好；Commander 运行期间仍会强制停用",
    }},
    {{
      id: "off",
      label: "关闭 Fusion",
      description: "保存关闭偏好；普通任务不再调用外部模型",
    }},
    {{
      id: "provider",
      label: "选择 Provider",
      description: "选择 API、本地或已开启 Beta 的网页 Provider；留空配置会自动 API → 本地",
    }},
    {{
      id: "mode-readonly",
      label: "切换为 readonly",
      description: "允许读取、列目录和搜索，不允许写文件或执行命令，适合默认安全协作",
    }},
    {{
      id: "mode-coding",
      label: "切换为 coding",
      description: "允许修改工作区文件并执行 shell 命令，启用前会再次要求确认风险",
    }},
    {{
      id: "reset-session",
      label: "重置当前会话",
      description: "清除当前工作区和会话 ID 对应的持久上下文，下一次从空白 Fusion 会话开始",
    }},
    {{
      id: "clear-provider",
      label: "恢复自动 Provider",
      description: "清除手动选择，恢复 API → 本地自动路由；网页仍受 Beta 开关限制",
    }},
  ];
  const selected = await ctx.ui.select("Agent Fusion 设置\\n" + current, items.map(fusionMenuText));
  const item = fusionMenuChoice(items, selected);
  if (!item) return;
  if (item.id === "provider") {{
    await fusionProviderMenu(ctx);
    return;
  }}
  if (item.id === "mode-coding") {{
    if (!await confirmFusionCoding(ctx)) return;
  }}
  let command = null;
  if (item.id === "clear-provider") {{
    command = ["provider", "none"];
  }} else if (item.id === "mode-readonly") {{
    command = ["mode", "readonly"];
  }} else if (item.id === "mode-coding") {{
    command = ["mode", "coding", "--confirm-coding"];
  }} else if (item.id === "reset-session") {{
    const workspace = ctx?.cwd ?? process.cwd();
    const sessionId = ctx?.sessionId ?? ctx?.session_id ?? "";
    command = ["reset", "--workspace", workspace];
    if (sessionId) command.push("--session-id", sessionId);
  }} else {{
    command = [item.id];
  }}
  const outcome = fusion(command);
  const level = outcome.result?.status === "success" ? "info" : "error";
  ctx.ui.notify(
    describeFusion(outcome.result || {{ status: "failed", error: outcome.error }}),
    level,
  );
}}

async function fusionCommand(args, ctx) {{
  const parts = String(args || "").trim().split(/\\s+/).filter(Boolean);
  if (parts.length === 0) {{
    if (!ctx.hasUI) {{
      ctx.ui.notify(
        "非交互模式请使用：/agent-fusion [status|on|off|provider <ref|none>|mode <readonly|coding>|reset]",
        "warning",
      );
      return;
    }}
    await fusionMenu(ctx);
    return;
  }}
  let command = null;
  if (parts.length === 1 && parts[0] === "status") {{
    command = ["status", "--json"];
  }} else if (parts.length === 1 && (parts[0] === "on" || parts[0] === "off")) {{
    command = [parts[0]];
  }} else if (parts[0] === "provider" && parts.length === 2) {{
    command = ["provider", parts[1]];
  }} else if (parts.length === 2 && parts[0] === "mode"
             && (parts[1] === "readonly" || parts[1] === "coding")) {{
    if (parts[1] === "coding") {{
      if (!ctx.hasUI) {{
        ctx.ui.notify(
          "非交互启用 coding 请使用：/agent-fusion mode coding --confirm-coding",
          "warning",
        );
        return;
      }}
      if (!await confirmFusionCoding(ctx)) return;
      command = ["mode", "coding", "--confirm-coding"];
    }} else {{
      command = ["mode", "readonly"];
    }}
  }} else if (parts.length === 3 && parts[0] === "mode"
             && parts[1] === "coding" && parts[2] === "--confirm-coding") {{
    command = ["mode", "coding", "--confirm-coding"];
  }} else if (parts.length === 1 && parts[0] === "reset") {{
    command = ["reset", "--workspace", ctx?.cwd ?? process.cwd()];
    const sessionId = ctx?.sessionId ?? ctx?.session_id ?? "";
    if (sessionId) command.push("--session-id", sessionId);
  }}
  if (!command) {{
    ctx.ui.notify(
      "用法：/agent-fusion [status|on|off|provider <ref|none>|mode <readonly|coding>|reset]",
      "warning",
    );
    return;
  }}
  const outcome = fusion(command);
  const level = outcome.result?.status === "success" ? "info" : "error";
  ctx.ui.notify(
    describeFusion(outcome.result || {{ status: "failed", error: outcome.error }}),
    level,
  );
}}

export default function agentRelay(pi) {{
  agentRelayMessages(pi);

  let lastReplyText = "";
  let finalStopEmitted = false;
  let agentSettledSupported = false;
  let pendingAgentEndCheck = null;
  let pendingAgentEndContext = null;

  function clearPendingAgentEndCheck() {{
    if (pendingAgentEndCheck !== null) clearTimeout(pendingAgentEndCheck);
    pendingAgentEndCheck = null;
    pendingAgentEndContext = null;
  }}

  function emitFinalStop(ctx, event) {{
    if (finalStopEmitted) return;
    finalStopEmitted = true;
    clearPendingAgentEndCheck();
    const message = lastAssistantText(event?.messages) || lastReplyText;
    const result = relay({{
      hook_event_name: "Stop",
      session_id: contextSessionId(ctx),
      cwd: ctx?.cwd ?? process.cwd(),
      last_assistant_message: message,
    }});
    const notice = result.card || result.stopBlock;
    if (notice) {{
      ctx?.ui?.notify(notice, result.stopBlock ? "warning" : "info");
    }}
  }}

  function checkPendingAgentEnd() {{
    pendingAgentEndCheck = null;
    const ctx = pendingAgentEndContext;
    if (!ctx || finalStopEmitted) return;
    try {{
      if (ctx.isIdle() === true) {{
        pendingAgentEndContext = null;
        emitFinalStop(ctx);
        return;
      }}
    }} catch {{
      pendingAgentEndContext = null;
      return;
    }}
    pendingAgentEndCheck = setTimeout(checkPendingAgentEnd, 25);
    if (typeof pendingAgentEndCheck.unref === "function") {{
      pendingAgentEndCheck.unref();
    }}
  }}

  pi.registerTool({{
    name: FUSION_TOOL_NAME,
    label: "Delegate to AgentRelay Fusion",
    description:
      "Hand a unit of execution work to AgentRelay Fusion, a persistent sidekick with its own tools and context.",
    promptSnippet: "Delegate slow, bulky, or isolated execution work to AgentRelay Fusion.",
    promptGuidelines: [
      "Default to delegating and monitoring bulky or repetitive work: test suites, wide searches, batch reading, mechanical sweeps, independent reproduction or verification, and well-scoped implementations.",
      "Keep the plan, interpretation of ambiguity, and final review in the main agent. When the judgment itself is the deliverable, do the work yourself.",
      "Delegate by output volume, not step count. A command printing hundreds of lines belongs with the sidekick; a lookup answered in a line or two does not.",
      "Fusion cannot see this conversation. Put the plan and constraints in `context`, state the expected return in `expect`, and review what comes back.",
    ],
    parameters: fusionDelegateSchema,
    executionMode: "sequential",
    async execute(_toolCallId, params, signal, onUpdate, ctx) {{
      const state = fusionStatus();
      syncFusionTool(pi, state);
      if (!state?.delegable) {{
        const reason = state?.reason || "FUSION_UNAVAILABLE";
        return {{
          content: [{{
            type: "text",
            text: "AgentRelay Fusion is not available (" + fusionReasonText(state)
              + "). Continue this task locally.",
          }}],
          details: {{ status: "skipped", reason, state }},
        }};
      }}

      const task = String(params?.task || "").trim();
      if (!task) {{
        return {{
          content: [{{
            type: "text",
            text: "Fusion delegation requires a non-empty task. Continue locally.",
          }}],
          details: {{ status: "skipped", reason: "FUSION_TASK_EMPTY", state }},
        }};
      }}

      const workspace = String(ctx?.cwd || process.cwd());
      const sessionId = contextSessionId(ctx);
      const context = fusionDelegateContext(params);
      const args = ["delegate", task, "--workspace", workspace];
      if (sessionId) args.push("--session-id", sessionId);
      args.push("--context", context);

      onUpdate?.({{
        content: [{{
          type: "text",
          text: "Delegating to AgentRelay Fusion"
            + (state.provider?.ref ? " via " + String(state.provider.ref) : "")
            + "...",
        }}],
        details: {{ status: "running", task, session_id: sessionId }},
      }});

      const outcome = await fusionAsync(args, signal);
      const result = outcome.result;
      if (!result) {{
        const error = outcome.error || "AgentRelay Fusion returned no readable result";
        return {{
          content: [{{
            type: "text",
            text: "Fusion delegation failed: " + error + ". Continue this task locally.",
          }}],
          details: {{
            status: "failed",
            error,
            exit_status: outcome.status,
            cancelled: Boolean(outcome.cancelled),
            state,
          }},
        }};
      }}
      if (result.status !== "success") {{
        const error = String(result.message || result.error || "AgentRelay Fusion failed");
        return {{
          content: [{{
            type: "text",
            text: "Fusion delegation did not complete: " + error
              + ". Continue this task locally.",
          }}],
          details: result,
        }};
      }}

      const answer = String(result.answer || "").trim()
        || "Fusion completed without a final text answer.";
      return {{
        content: [{{
          type: "text",
          text: answer + "\\n\\n[" + fusionEvidence(result) + "]",
        }}],
        details: result,
      }};
    }},
  }});

  pi.registerCommand("agent-approval", {{
    description: "设置权限与交付审计：1=严格完整审计，2=标准轻量/必要升级，3=宽松保留底线",
    handler: approvalCommand,
  }});

  pi.registerCommand("设置", {{
    description: "打开 Agent Approval 权限设置",
    handler: approvalCommand,
  }});

  pi.registerCommand("agent-fusion", {{
    description: "管理 AgentRelay Fusion；无参数进入中文选择菜单",
    handler: fusionCommand,
  }});

  pi.on("session_start", () => {{
    syncFusionTool(pi, fusionStatus());
  }});

  pi.on("before_agent_start", (event, ctx) => {{
    clearPendingAgentEndCheck();
    lastReplyText = "";
    finalStopEmitted = false;
    const fusionState = fusionStatus();
    syncFusionTool(pi, fusionState);
    const relayResult = relay({{
      hook_event_name: "UserPromptSubmit",
      session_id: contextSessionId(ctx),
      cwd: ctx?.cwd ?? process.cwd(),
      prompt: event?.prompt ?? event?.message ?? "",
    }});
    if (relayResult.card) ctx?.ui?.notify(relayResult.card, "info");
    const fusionContent = fusionGuidance(fusionState);
    const result = {{}};
    if (fusionContent) {{
      result.systemPrompt = String(event?.systemPrompt || "") + "\\n\\n" + fusionContent;
    }}
    if (relayResult.context) {{
      result.message = {{
        customType: "agent-relay",
        content: relayResult.context,
        display: false,
      }};
    }}
    return Object.keys(result).length > 0 ? result : undefined;
  }});

  pi.on("tool_call", (event, ctx) => {{
    const result = relay({{
      hook_event_name: "PreToolUse",
      session_id: contextSessionId(ctx),
      cwd: ctx?.cwd ?? process.cwd(),
      tool_name: event?.toolName,
      tool_input: event?.input ?? {{}},
      tool_use_id: event?.toolCallId,
    }});
    if (result.card) ctx?.ui?.notify(result.card, result.denial ? "warning" : "info");
    if (result.denial) return {{ block: true, reason: result.denial }};
    return undefined;
  }});

  pi.on("tool_result", (event, ctx) => {{
    const result = relay({{
      hook_event_name: "PostToolUse",
      session_id: contextSessionId(ctx),
      cwd: ctx?.cwd ?? process.cwd(),
      tool_name: event?.toolName,
      tool_input: event?.input ?? {{}},
      tool_use_id: event?.toolCallId,
      tool_response: {{
        exit_code: event?.isError ? 1 : 0,
      }},
    }});
    if (result.card) ctx?.ui?.notify(result.card, "info");
    return undefined;
  }});

  pi.on("message_end", (event) => {{
    if (event?.message?.role !== "assistant") return undefined;
    const text = assistantText(event.message);
    if (text) lastReplyText = text;
    return undefined;
  }});

  pi.on("agent_settled", (event, ctx) => {{
    agentSettledSupported = true;
    clearPendingAgentEndCheck();
    emitFinalStop(ctx, event);
  }});

  pi.on("agent_end", (event, ctx) => {{
    lastReplyText = lastAssistantText(event?.messages) || lastReplyText;
    if (event?.willContinue === true || agentSettledSupported || finalStopEmitted) return;
    if (!ctx || typeof ctx.isIdle !== "function") {{
      emitFinalStop(ctx, event);
      return;
    }}
    clearPendingAgentEndCheck();
    pendingAgentEndContext = ctx;
    pendingAgentEndCheck = setTimeout(checkPendingAgentEnd, 0);
    if (typeof pendingAgentEndCheck.unref === "function") {{
      pendingAgentEndCheck.unref();
    }}
  }});
}}
"""


def _split_toml_hook_blocks(text: str) -> tuple[list[str], list[list[str]]]:
    """把 config.toml 文本拆成序言和 [[hooks]] 块（每块为行列表）。"""
    preamble: list[str] = []
    blocks: list[list[str]] = []
    current: list[str] | None = None
    for line in text.splitlines():
        if line.strip() == "[[hooks]]":
            current = []
            blocks.append(current)
        elif current is None:
            preamble.append(line)
        else:
            current.append(line)
    return preamble, blocks


def _parse_simple_block(lines: list[str]) -> dict[str, str] | None:
    """解析只含简单 key = value 行的块；遇到多行值等复杂结构返回 None（不碰）。"""
    values: dict[str, str] = {}
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if "=" not in stripped:
            return None
        key, _, value = stripped.partition("=")
        raw_value = value.strip()
        if raw_value.startswith('"') and raw_value.endswith('"'):
            try:
                parsed = json.loads(raw_value)
            except json.JSONDecodeError:
                return None
            if not isinstance(parsed, str):
                return None
            parsed_value = parsed
        elif raw_value.startswith("'") and raw_value.endswith("'"):
            parsed_value = raw_value[1:-1]
        else:
            parsed_value = raw_value
        values[key.strip()] = parsed_value
    return values


def _validate_toml(text: str, path: Path) -> None:
    try:
        import tomllib
    except ImportError:
        return
    try:
        tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise TargetError(f"{path} 不是有效 TOML：{exc}") from exc


def register_kimi(config_path: Path, venv_python: Path, shim_path: Path) -> bool:
    """向 Kimi Code 的 config.toml 追加 [[hooks]] 条目（保留用户已有配置）。"""
    text = config_path.read_text(encoding="utf-8") if config_path.is_file() else ""
    if text.strip():
        _validate_toml(text, config_path)

    preamble, blocks = _split_toml_hook_blocks(text)
    changed = False
    for event in KIMI_EVENTS:
        command = shim_command(venv_python, shim_path, "kimi", event)
        kept_blocks: list[list[str]] = []
        matched = False
        for block in blocks:
            values = _parse_simple_block(block)
            is_owned = bool(
                values
                and (
                    "agentrelay_hook_shim" in str(values.get("command", ""))
                    or "agent_relay_hook" in str(values.get("command", ""))
                )
                and values.get("event") == event
            )
            if not is_owned:
                kept_blocks.append(block)
                continue
            if matched:
                changed = True
                continue
            matched = True
            if values.get("command") != command or str(values.get("timeout")) != str(HOOK_TIMEOUT):
                has_timeout = False
                for index, line in enumerate(block):
                    stripped = line.strip()
                    if stripped.startswith("command") and "=" in stripped:
                        block[index] = f"command = {json.dumps(command, ensure_ascii=False)}"
                    elif stripped.startswith("timeout") and "=" in stripped:
                        block[index] = f"timeout = {HOOK_TIMEOUT}"
                        has_timeout = True
                if not has_timeout:
                    block.append(f"timeout = {HOOK_TIMEOUT}")
                changed = True
            kept_blocks.append(block)
        blocks = kept_blocks
        if matched:
            continue
        blocks.append([
            f'event = "{event}"',
            f"command = {json.dumps(command, ensure_ascii=False)}",
            f"timeout = {HOOK_TIMEOUT}",
            "",
        ])
        changed = True

    if not changed:
        return False
    backup_file(config_path, "before-agentrelay-install")
    rebuilt = "\n".join(preamble).rstrip("\n")
    parts = [rebuilt] if rebuilt else []
    for block in blocks:
        parts.append("[[hooks]]\n" + "\n".join(block).rstrip("\n"))
    merged = "\n\n".join(part for part in parts if part) + "\n"
    _validate_toml(merged, config_path)
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(merged, encoding="utf-8")
    return True


def write_pi_extension(
    extension_path: Path,
    venv_python: Path,
    shim_path: Path,
    fusion_path: Path | None = None,
) -> bool:
    """Write a portable Pi extension without embedding this machine's paths.

    The path arguments remain part of the public helper signature for installer
    compatibility. The generated extension resolves them again at runtime.
    """
    _ = venv_python, shim_path, fusion_path
    message_changed = install_managed_file(
        Path(__file__).resolve().with_name("agent_message_pi.ts"),
        extension_path.with_name("agent-message.ts"),
    )
    content = PI_EXTENSION_TEMPLATE.format()
    if extension_path.is_file() and extension_path.read_text(encoding="utf-8") == content:
        return message_changed
    backup_file(extension_path, "before-agentrelay-update")
    extension_path.parent.mkdir(parents=True, exist_ok=True)
    extension_path.write_text(content, encoding="utf-8")
    return True


def registered_in_config(target_id: str, meta: dict, venv_python: Path, shim_path: Path) -> tuple[bool, str]:
    """检查该 Agent 的配置文件里是否已注册 AgentRelay Hook。"""
    config_path = meta.get("config_path")
    if config_path is None:
        return True, "该目标无需注册 Hook 配置"
    path = Path(config_path)
    if not path.is_file():
        return False, f"配置文件不存在：{path}"
    if target_id in {"codex", "claude"}:
        try:
            config = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            return False, f"配置文件不是有效 JSON：{exc}"
        hooks = config.get("hooks", {})
        events = CLAUDE_EVENTS if target_id == "claude" else (
            "SessionStart", "UserPromptSubmit", "PreToolUse", "PostToolUse", "Stop"
        )
        missing = [
            event for event in events
            if not isinstance(hooks.get(event), list)
            or find_agent_relay_hook(hooks[event]) is None
        ]
        if missing:
            return False, f"hooks 缺少事件：{', '.join(missing)}"
        duplicated = [
            event for event in events
            if len(agent_relay_hooks(hooks[event])) > 1
        ]
        if duplicated:
            return (
                False,
                f"{meta.get('label', target_id)} Hook 重复注册的事件：{', '.join(duplicated)}",
            )
        if target_id == "codex":
            shim_mixed = [
                event for event in events
                if "agentrelay_hook_shim" in str((find_agent_relay_hook(hooks[event]) or {}).get("command", ""))
            ]
            if shim_mixed:
                return (
                    False,
                    "Codex Hook 混入了非 Codex shim 命令："
                    f"{', '.join(shim_mixed)}",
                )
        if target_id == "claude":
            invalid = []
            for event in events:
                hook = find_agent_relay_hook(hooks[event])
                if hook is None or not command_uses_shim_target(
                    hook.get("command", ""), "claude"
                ):
                    invalid.append(event)
            if invalid:
                return (
                    False,
                    "Claude Hook 未显式使用 agentrelay_hook_shim.py --target claude；"
                    f"缺少目标参数的事件：{', '.join(invalid)}",
                )
            if venv_python is not None and shim_path is not None:
                expected = shim_command(venv_python, shim_path, "claude")
                mismatched = [
                    event for event in events
                    if find_agent_relay_hook(hooks[event]).get("command") != expected
                ]
                if mismatched:
                    return (
                        False,
                        "Claude Hook 命令与当前安装路径不一致："
                        f"{', '.join(mismatched)}",
                    )
        return True, f"已在 {path} 注册 {len(events)} 个事件"
    if target_id == "hermes":
        text = path.read_text(encoding="utf-8")
        missing = [event for event in HERMES_EVENTS if event not in text]
        if not command_uses_shim_target(text, "hermes") or missing:
            detail = "未找到 AgentRelay shim 条目"
            if missing:
                detail += f"；缺少事件：{', '.join(missing)}"
            return False, detail
        dup_ok, dup_detail = _duplicate_hook_check("hermes", meta)
        if not dup_ok:
            return False, f"Hermes Hook {dup_detail}"
        return True, f"已在 {path} 注册 {len(HERMES_EVENTS)} 个事件"
    if target_id == "kimi":
        text = path.read_text(encoding="utf-8")
        _, blocks = _split_toml_hook_blocks(text)
        counts: dict[str, int] = {}
        covered = set()
        for block in blocks:
            values = _parse_simple_block(block)
            if not values:
                continue
            cmd = str(values.get("command", ""))
            evt = values.get("event")
            if ("agentrelay_hook_shim" in cmd or "agent_relay_hook" in cmd) and evt:
                counts[evt] = counts.get(evt, 0) + 1
            if command_uses_shim_target(cmd, "kimi") and evt:
                covered.add(evt)
        missing = [event for event in KIMI_EVENTS if event not in covered]
        if missing:
            return False, f"缺少事件：{', '.join(missing)}"
        duplicated = [f"{evt}×{cnt}" for evt, cnt in counts.items() if cnt > 1]
        if duplicated:
            return False, f"Kimi Code Hook 重复注册：{'、'.join(duplicated)}"
        return True, f"已在 {path} 注册 {len(KIMI_EVENTS)} 个事件"
    if target_id == "antigravity":
        try:
            config = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            return False, f"配置文件不是有效 JSON：{exc}"
        if not isinstance(config, dict):
            return False, f"{path} 的根节点必须是 JSON 对象"
        group = config.get(ANTIGRAVITY_HOOK_KEY)
        if not isinstance(group, dict):
            return False, f"缺少 {ANTIGRAVITY_HOOK_KEY} 钩子组"
        extra_groups = [
            key for key, value in config.items()
            if key != ANTIGRAVITY_HOOK_KEY and _antigravity_group_has_agentrelay(value)
        ]
        if extra_groups:
            return False, f"Antigravity Hook 存在重复顶层钩子组：{', '.join(extra_groups)}"
        missing = []
        invalid = []
        duplicated = []
        for event in ANTIGRAVITY_EVENTS:
            entries = group.get(event)
            if not isinstance(entries, list) or not entries:
                missing.append(event)
                continue
            if event in ANTIGRAVITY_FLAT_EVENTS:
                handlers = [
                    item for item in entries
                    if isinstance(item, dict) and is_agent_relay_hook(item)
                ]
            else:
                handlers = [
                    hook for item in entries if isinstance(item, dict)
                    for hook in (item.get("hooks") or [])
                    if isinstance(hook, dict) and is_agent_relay_hook(hook)
                ]
            if not handlers:
                missing.append(event)
                continue
            if len(handlers) > 1:
                duplicated.append(f"{event}×{len(handlers)}")
            if not all(command_uses_shim_target(h.get("command", ""), "antigravity") for h in handlers):
                invalid.append(event)
        if missing:
            return False, f"Antigravity hooks 缺少事件：{', '.join(missing)}"
        if duplicated:
            return False, f"Antigravity Hook 重复注册：{'、'.join(duplicated)}"
        if invalid:
            return False, f"Antigravity Hook 缺少 --target antigravity：{', '.join(invalid)}"
        if venv_python is not None and shim_path is not None:
            mismatched = []
            for event in ANTIGRAVITY_EVENTS:
                expected = antigravity_shim_command(venv_python, shim_path, event)
                entries = group.get(event) or []
                if event in ANTIGRAVITY_FLAT_EVENTS:
                    cmd = next((item.get("command") for item in entries if isinstance(item, dict) and is_agent_relay_hook(item)), "")
                else:
                    cmd = next(
                        (
                            hook.get("command")
                            for item in entries if isinstance(item, dict)
                            for hook in (item.get("hooks") or [])
                            if isinstance(hook, dict) and is_agent_relay_hook(hook)
                        ),
                        "",
                    )
                if cmd != expected:
                    mismatched.append(event)
            if mismatched:
                return False, f"Antigravity Hook 命令与当前安装路径不一致：{', '.join(mismatched)}"
        return True, f"已在 {path} 注册 {len(ANTIGRAVITY_EVENTS)} 个事件"
    if target_id == "pi":
        if not path.is_file():
            return False, f"扩展文件不存在：{path}"
        message_extension = path.with_name("agent-message.ts")
        if not message_extension.is_file():
            return False, f"Pi 跨 Agent 消息扩展不存在：{message_extension}"
        text = path.read_text(encoding="utf-8")
        if "agentrelay_hook_shim.py" not in text or not command_has_target(text, "pi"):
            return False, "Pi 扩展未显式调用 agentrelay_hook_shim.py --target pi"
        return True, f"扩展文件已生成：{path}"
    return False, f"未知目标：{target_id}"


def relay_installed(target_id: str, meta: dict | None = None) -> bool:
    """轻量检查 AgentRelay 是否已接入该 Agent：Skill 就位且 Hook 已注册。

    只做文件级检查，不启动 Hook 干跑（干跑留给 verify_target）。
    """
    if meta is None:
        meta = agent_targets()[target_id]
    skill_dir = Path(meta["skill_dir"])
    skill_ok = (skill_dir / "SKILL.md").is_file()
    fusion_ok = (
        (skill_dir.with_name("agent-fusion") / "SKILL.md").is_file()
        and (skill_dir.with_name("agent-fusion") / "scripts" / "agent_fusion.py").is_file()
        and (skill_dir.with_name("agent-fusion") / "scripts" / "fusion_runner.py").is_file()
    )
    registered_ok, _ = registered_in_config(target_id, meta, None, None)
    return skill_ok and fusion_ok and registered_ok


def dry_run_hook(
    command: list[str],
    payload: dict,
    timeout: int = 15,
    env: dict[str, str] | None = None,
) -> tuple[bool, str, str]:
    """向 Hook 命令喂一个合成事件，返回执行状态、说明和 stdout。"""
    try:
        result = subprocess.run(
            command,
            input=json.dumps(payload, ensure_ascii=False),
            text=True,
            encoding="utf-8",
            errors="replace",
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
            check=False,
            env=env,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return False, f"Hook 干跑无法执行：{exc}", ""
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip().splitlines()
        return (
            False,
            f"Hook 干跑退出码 {result.returncode}：{detail[-1] if detail else '无输出'}",
            result.stdout,
        )
    return True, "Hook 干跑通过（合成事件正常执行并退出）", result.stdout


def visible_card_in_stdout(stdout_text: str) -> bool:
    try:
        payload = json.loads(stdout_text)
    except (json.JSONDecodeError, TypeError):
        return False
    message = payload.get("systemMessage") if isinstance(payload, dict) else None
    if not isinstance(message, str) or not message.strip():
        return False
    return any(
        marker in message
        for marker in ("需求卡", "需求确认", "确认卡", "执行确认", "危险操作确认", "写入确认", "审批卡", "任务门禁")
    )


def _node_version_tuple(node_path: str) -> tuple[int, int] | None:
    try:
        res = subprocess.run(
            [node_path, "-v"],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=5, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    match = re.match(r"^v?(\d+)\.(\d+)", (res.stdout or "").strip())
    if not match:
        return None
    return int(match.group(1)), int(match.group(2))


def verify_pi_visible_cards(
    extension_path: Path,
    *,
    main_hook: Path,
    shim_path: Path,
    workspace: Path,
    isolated_home: Path,
    venv_python: Path,
    session_id: str,
) -> tuple[bool, str]:
    """Execute the generated Pi extension against the real Hook and shim in an isolated temp dir."""
    node = shutil.which("node")
    if not node:
        return False, "未安装 Node.js，无法执行 Pi 扩展的真实通知协议验证"
    node_ver = _node_version_tuple(node)
    if node_ver is not None and node_ver < (22, 6):
        return (
            False,
            f"当前 Node.js v{node_ver[0]}.{node_ver[1]} 不支持直接运行 .ts 扩展"
            "（需要 >= 22.6 才能执行 Pi 扩展自检）",
        )
    # 在临时隔离目录中复制扩展并放置 typebox mock，绝不污染用户真实的 ~/.pi/agent/node_modules。
    stage_root = isolated_home / "pi-verify"
    stage_ext_dir = stage_root / "extensions"
    stage_ext_dir.mkdir(parents=True, exist_ok=True)
    staged_extension = stage_ext_dir / extension_path.name
    shutil.copy2(extension_path, staged_extension)
    sibling_message = extension_path.with_name("agent-message.ts")
    if sibling_message.is_file():
        shutil.copy2(sibling_message, stage_ext_dir / sibling_message.name)
    bridge = stage_root / "node_modules" / "typebox" / "index.js"
    bridge.parent.mkdir(parents=True, exist_ok=True)
    (bridge.parent / "package.json").write_text(
        json.dumps({"name": "typebox", "type": "module", "main": "index.js"}),
        encoding="utf-8",
    )
    bridge.write_text(
        'const schema = () => ({}); schema.Object = schema; schema.String = schema; '
        'schema.Optional = schema; schema.Boolean = schema; schema.Union = schema; '
        'schema.Literal = schema; export const Type = schema;\n',
        encoding="utf-8",
    )
    driver = stage_root / "pi-visible-card-driver.mjs"
    driver.write_text(
        "import agentRelay from " + json.dumps(staged_extension.as_uri()) + ";\n"
        "const handlers = new Map();\n"
        "const notifications = [];\n"
        "const pi = {\n"
        "  registerTool() {}, registerCommand() {},\n"
        "  on(name, handler) { handlers.set(name, handler); },\n"
        "  getActiveTools() { return []; }, setActiveTools() {},\n"
        "};\n"
        "const ctx = {\n"
        "  cwd: " + json.dumps(str(workspace)) + ",\n"
        "  sessionManager: { getSessionId() { return " + json.dumps(session_id) + "; } },\n"
        "  hasUI: true,\n"
        "  ui: { notify(message) { notifications.push(String(message)); } },\n"
        "};\n"
        "await agentRelay(pi);\n"
        "await handlers.get('before_agent_start')({\n"
        "  prompt: '请完整实现前后端和数据库功能，并补充测试和部署文档', systemPrompt: ''\n"
        "}, ctx);\n"
        "const toolGate = await handlers.get('tool_call')({\n"
        "  toolName: 'exec_command', input: {cmd: 'git reset --hard'}, toolCallId: 'verify-danger'\n"
        "}, ctx);\n"
        "const promptCard = notifications.some((text) => text.includes('需求确认'));\n"
        "const toolCard = notifications.some((text) => text.includes('危险操作确认'));\n"
        "console.log(JSON.stringify({promptCard, toolCard, blocked: toolGate?.block === true, notifications}));\n",
        encoding="utf-8",
    )
    env = {
        **os.environ,
        "CODEX_HOME": str(isolated_home),
        "AGENTRELAY_MAIN_HOOK": str(main_hook),
        "AGENTRELAY_MESSAGES": "off",
        "AGENTRELAY_TARGET": "pi",
        "AGENTRELAY_SHIM": str(shim_path),
        "AGENTRELAY_PYTHON": str(venv_python),
        "AGENTRELAY_SCRIPTS": str(shim_path.parent),
    }
    try:
        result = subprocess.run(
            [node, str(driver)], cwd=stage_root, env=env,
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=30, check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return False, f"Pi 扩展协议验证无法执行：{exc}"
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip().splitlines()
        return False, "Pi 扩展执行失败：" + (detail[-1][:500] if detail else "无输出")
    try:
        evidence = json.loads(result.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return False, "Pi 扩展未返回可核对的通知证据"
    if not evidence.get("promptCard") or not evidence.get("toolCard") or not evidence.get("blocked"):
        return False, "Pi 扩展的真实 Hook 链未同时产生需求卡、危险操作卡和工具阻断"
    return True, "真实 Pi 扩展已串联真实 shim，需求卡、危险操作卡和工具阻断均已验证"


def verify_antigravity_protocol(
    *,
    venv_python: Path,
    shim_path: Path,
    workspace: Path,
    session_id: str,
    probe_env: dict[str, str],
) -> tuple[bool, str]:
    """验证 Antigravity 的 PreInvocation（含去重）、PreToolUse 阻断与严格 protojson 契约。"""
    base_cmd = [str(venv_python), *PYTHON_UTF8_ARGS, str(shim_path), "--target", "antigravity"]

    ok0, detail0, out0 = dry_run_hook(
        [*base_cmd, "--event", "PreInvocation"],
        {
            "hookEventName": "PreInvocation",
            "conversationId": f"{session_id}-ag-card",
            "cwd": str(workspace),
            "workspacePaths": [str(workspace)],
            "invocationNum": 0,
            "lastUserInput": "请完整实现前后端和数据库功能，并补充测试和部署文档",
        },
        env=probe_env,
    )
    if not ok0:
        return False, f"PreInvocation(0) 执行失败：{detail0}"
    try:
        data0 = json.loads(out0)
    except json.JSONDecodeError:
        return False, "PreInvocation(0) 未返回合法 JSON"
    if not isinstance(data0, dict) or not set(data0).issubset({"injectSteps", "terminationBehavior"}):
        return False, f"PreInvocation(0) 含非 protojson 允许字段：{list(data0)}"
    steps = data0.get("injectSteps") or []
    step_text = ""
    if steps and isinstance(steps[0], dict):
        sm = steps[0].get("systemMessage") or {}
        if isinstance(sm, dict):
            step_text = str(sm.get("systemMessage") or "") + str((sm.get("metadata") or {}).get("user_markdown") or "")
    if not any(m in step_text for m in ("需求卡", "需求确认", "确认卡", "任务门禁")):
        return False, "PreInvocation(0) 的 injectSteps 未包含需求确认卡"

    ok1, detail1, out1 = dry_run_hook(
        [*base_cmd, "--event", "PreInvocation"],
        {
            "hookEventName": "PreInvocation",
            "conversationId": f"{session_id}-ag-card",
            "cwd": str(workspace),
            "invocationNum": 1,
            "lastUserInput": "请完整实现前后端和数据库功能，并补充测试和部署文档",
        },
        env=probe_env,
    )
    if not ok1 or out1.strip() != "{}":
        return False, f"PreInvocation(1) 应返回空对象避免重复注入，实际：{out1.strip() or detail1}"

    ok2, detail2, out2 = dry_run_hook(
        [*base_cmd, "--event", "PreToolUse"],
        {
            "hookEventName": "PreToolUse",
            "conversationId": f"{session_id}-ag-danger",
            "cwd": str(workspace),
            "toolCall": {
                "id": f"{session_id}-ag-tool",
                "name": "run_command",
                "args": {"CommandLine": "git reset --hard"},
            },
        },
        env=probe_env,
    )
    if not ok2:
        return False, f"PreToolUse 执行失败：{detail2}"
    try:
        data2 = json.loads(out2)
    except json.JSONDecodeError:
        return False, "PreToolUse 未返回合法 JSON"
    if (
        not isinstance(data2, dict)
        or not set(data2).issubset({"decision", "reason", "permissionOverrides", "overwrite"})
        or data2.get("decision") != "deny"
        or not str(data2.get("reason") or "").strip()
    ):
        return False, f"PreToolUse 未按 Antigravity 契约阻断危险命令：{out2.strip()[:200]}"

    return True, "Antigravity shim 已通过 PreInvocation(首轮注入/后续去重) 与 PreToolUse 阻断 protojson 校验"


def verify_target(
    target_id: str,
    meta: dict,
    venv_python: Path,
    main_hook: Path,
    shim_path: Path,
    tracker: Path,
    workspace: Path,
) -> list[dict]:
    """安装后验证：Skill 就位、配置已注册、Hook 干跑、Tracker 可读。"""
    checks: list[dict] = []

    skill_dir = Path(meta["skill_dir"])
    skill_ok = (skill_dir / "SKILL.md").is_file() and (
        skill_dir / "scripts" / "agent_relay.py"
    ).is_file()
    checks.append({
        "name": "Skill 文件",
        "ok": skill_ok,
        "detail": str(skill_dir),
        "reason": "缺少 SKILL.md 时该 Agent 不会加载 AgentRelay 工作流",
    })
    fusion_dir = skill_dir.with_name("agent-fusion")
    fusion_ok = (
        (fusion_dir / "SKILL.md").is_file()
        and (fusion_dir / "scripts" / "agent_fusion.py").is_file()
        and (fusion_dir / "scripts" / "fusion_mode.py").is_file()
        and (fusion_dir / "scripts" / "fusion_runner.py").is_file()
    )
    checks.append({
        "name": "Fusion Skill",
        "ok": fusion_ok,
        "detail": str(fusion_dir),
        "reason": "缺少 Fusion 文件时持久 sidekick、工具模式和 /agent-fusion 开关不可用",
    })

    if meta["level"] == "skill-only":
        checks.append({
            "name": "自动提醒",
            "ok": True,
            "detail": meta["level_note"],
            "reason": "OpenCode 没有上下文注入事件，只能手动调用脚本",
        })
        return checks

    registered_ok, registered_detail = registered_in_config(
        target_id, meta, venv_python, shim_path
    )
    checks.append({
        "name": "Hook 配置",
        "ok": registered_ok,
        "detail": registered_detail,
        "reason": "缺少注册时重试计数、计时和候选提醒不会运行",
    })

    duplicates_ok, duplicates_detail = _duplicate_hook_check(target_id, meta)
    checks.append({
        "name": "Hook 去重",
        "ok": duplicates_ok,
        "detail": duplicates_detail,
        "reason": "同一事件注册多条时，一条提示会被重复注入多次、确认卡会重复弹出",
    })

    session_id = (
        f"agentrelay-verify-{target_id}-{datetime.now().strftime('%Y%m%d%H%M%S%f')}"
    )
    payload = {
        "hook_event_name": "UserPromptSubmit",
        "session_id": session_id,
        "cwd": str(workspace),
        "prompt": "AgentRelay 安装验证，无需处理",
    }
    hook_env = {
        **os.environ,
        "AGENTRELAY_MESSAGES": "off",
        "AGENTRELAY_MAIN_HOOK": str(main_hook),
        "AGENTRELAY_SCRIPTS": str(Path(meta["skill_dir"]) / "scripts"),
    }
    if target_id == "antigravity":
        command = [
            str(venv_python),
            *PYTHON_UTF8_ARGS,
            str(shim_path),
            "--target",
            "antigravity",
            "--event",
            "PreInvocation",
        ]
        probe_payload = {
            "hookEventName": "PreInvocation",
            "conversationId": session_id,
            "cwd": str(workspace),
            "workspacePaths": [str(workspace)],
            "invocationNum": 0,
            "lastUserInput": "AgentRelay 安装验证，无需处理",
        }
        hook_ok, hook_detail, hook_out = dry_run_hook(command, probe_payload, env=hook_env)
        if hook_ok:
            try:
                json.loads(hook_out)
            except json.JSONDecodeError:
                hook_ok = False
                hook_detail = f"Antigravity Hook 未输出合法 JSON：{hook_out.strip()[:120]}"
    elif target_id in {"claude", "pi", "hermes", "kimi"}:
        command = [
            str(venv_python),
            *PYTHON_UTF8_ARGS,
            str(shim_path),
            "--target",
            target_id,
            "--event",
            "UserPromptSubmit",
        ]
        probe_payload = dict(payload)
        if target_id == "hermes":
            # Hermes 真实 payload 不带事件名，验证 shim 的注入路径。
            probe_payload.pop("hook_event_name", None)
        hook_ok, hook_detail, _ = dry_run_hook(command, probe_payload, env=hook_env)
    else:
        command = [str(venv_python), *PYTHON_UTF8_ARGS, str(main_hook)]
        hook_ok, hook_detail, _ = dry_run_hook(command, payload, env=hook_env)
    checks.append({
        "name": "Hook 干跑",
        "ok": hook_ok,
        "detail": hook_detail,
        "reason": "干跑失败说明 Hook 命令无法被该 Agent 正常拉起",
    })

    if target_id in {"codex", "claude", "pi", "hermes", "antigravity"}:
        with tempfile.TemporaryDirectory(prefix="agentrelay-visible-card-") as isolated:
            isolated_home = Path(isolated)
            approval_policy.save_policy(isolated_home, "strict")
            probe_env = {
                **os.environ,
                "CODEX_HOME": str(isolated_home),
                "AGENTRELAY_MAIN_HOOK": str(main_hook),
                "AGENTRELAY_MESSAGES": "off",
                "AGENTRELAY_SCRIPTS": str(Path(meta["skill_dir"]) / "scripts"),
                # This probe owns its protocol; an outer Agent session must not
                # turn a visible-card probe into an already-displayed reminder.
                "AGENTRELAY_TARGET": target_id,
            }
            if target_id == "antigravity":
                card_ok, card_detail = verify_antigravity_protocol(
                    venv_python=venv_python,
                    shim_path=shim_path,
                    workspace=workspace,
                    session_id=session_id,
                    probe_env=probe_env,
                )
            elif target_id == "pi":
                card_ok, card_detail = verify_pi_visible_cards(
                    Path(meta["config_path"]), main_hook=main_hook,
                    shim_path=shim_path, workspace=workspace,
                    isolated_home=isolated_home, venv_python=venv_python,
                    session_id=f"{session_id}-visible-card",
                )
                cards = []
            else:
                if target_id == "codex":
                    card_command = [
                        str(venv_python),
                        *PYTHON_UTF8_ARGS,
                        str(main_hook),
                    ]
                    # Codex invokes the main Hook directly; isolate HOME while
                    # leaving target-specific environment variables absent.
                    probe_env["HOME"] = str(isolated_home)
                    probe_env["AGENTRELAY_TARGET"] = "codex"
                    approval_policy.save_policy(isolated_home / ".codex", "strict")
                    probe_env.pop("CODEX_HOME", None)
                else:
                    card_command = [
                        str(venv_python),
                        *PYTHON_UTF8_ARGS,
                        str(shim_path),
                        "--target",
                        target_id,
                    ]
                cards = [
                    {
                        "hook_event_name": "UserPromptSubmit",
                        "session_id": f"{session_id}-visible-card",
                        "cwd": str(workspace),
                        "prompt": "请完整实现前后端和数据库功能，并补充测试和部署文档",
                    },
                    {
                        "hook_event_name": "PreToolUse",
                        "session_id": f"{session_id}-visible-danger",
                        "cwd": str(workspace),
                        "tool_name": "exec_command",
                        "tool_input": {"cmd": "git reset --hard"},
                        "tool_use_id": f"{session_id}-danger-tool",
                    },
                ]
                if target_id == "hermes":
                    card_results = []
                    for item in cards:
                        event = item["hook_event_name"]
                        item = {key: value for key, value in item.items() if key != "hook_event_name"}
                        result = dry_run_hook(
                            [*card_command, "--event", event], item, env=probe_env,
                        )
                        card_results.append(result)
                else:
                    card_results = [
                        dry_run_hook(card_command, item, env=probe_env)
                        for item in cards
                    ]
                card_ok = all(
                    item[0] and visible_card_in_stdout(item[2])
                    for item in card_results
                )
                card_detail = (
                    "真实 shim 协议已返回需求卡与 PreToolUse 危险操作卡"
                    if card_ok else "需求卡或 PreToolUse 危险操作卡缺少 systemMessage："
                    + "；".join(item[1] for item in card_results)
                )
        checks.append({
            "name": "可见卡协议",
            "ok": card_ok,
            "detail": card_detail,
            "reason": "仅能退出不够；目标宿主还必须实际收到用户可见的审批卡",
        })

    try:
        status = subprocess.run(
            [
                str(venv_python),
                *PYTHON_UTF8_ARGS,
                str(tracker),
                "status",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
            check=False,
        )
        tracker_ok = status.returncode == 0
        tracker_detail = (
            "Tracker status 正常"
            if tracker_ok
            else f"Tracker status 退出码 {status.returncode}：{status.stderr.strip()[:120]}"
        )
    except (OSError, subprocess.SubprocessError) as exc:
        tracker_ok, tracker_detail = False, f"Tracker 无法执行：{exc}"
    checks.append({
        "name": "Tracker 状态",
        "ok": tracker_ok,
        "detail": tracker_detail,
        "reason": "Tracker 不可读时不会累计重试次数和有效处理时间",
    })

    if target_id == "hermes":
        checks.append({
            "name": "Hermes consent",
            "ok": True,
            "detail": "Hermes 首次运行 Hook 时会在终端弹 consent 确认，请选择允许",
            "reason": "未确认的 Hook 不会被执行",
        })

    session_file = codex_home() / "agent_relay_tracker" / "sessions" / f"{session_id}.json"
    try:
        if session_file.is_file():
            session_file.unlink()
    except OSError:
        pass
    return checks


def _duplicate_hook_check(target_id: str, meta: dict) -> tuple[bool, str]:
    """Count AgentRelay hooks per event in the target's real config.

    Repeated installs used to leave multiple variants per event, so one prompt
    was injected repeatedly and one danger gate opened duplicate cards.
    """
    config_path = meta.get("config_path")
    if config_path is None:
        return True, "该目标无需 Hook 注册"
    if target_id == "pi":
        return True, "Pi 扩展为单文件覆写，不会产生同事件重复注册"
    path = Path(config_path)
    if not path.is_file():
        return False, f"配置文件不存在：{path}"

    if target_id in {"codex", "claude"}:
        try:
            config = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            return False, f"无法读取 {path}：{exc}"
        hooks = config.get("hooks") if isinstance(config, dict) else None
        if not isinstance(hooks, dict):
            return False, f"{path} 缺少 hooks 对象"
        duplicated = []
        for event, entries in hooks.items():
            if not isinstance(entries, list):
                continue
            count = sum(
                1 for entry in entries if isinstance(entry, dict)
                for hook in (entry.get("hooks") or []) if is_agent_relay_hook(hook)
            )
            if count > 1:
                duplicated.append(f"{event}×{count}")
        if duplicated:
            return False, "重复注册：" + "、".join(duplicated)
        return True, "每事件 1 条"

    if target_id == "kimi":
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as exc:
            return False, f"无法读取 {path}：{exc}"
        _, blocks = _split_toml_hook_blocks(text)
        counts: dict[str, int] = {}
        for block in blocks:
            values = _parse_simple_block(block)
            if not values:
                continue
            cmd = str(values.get("command", ""))
            evt = values.get("event")
            if ("agentrelay_hook_shim" in cmd or "agent_relay_hook" in cmd) and evt:
                counts[evt] = counts.get(evt, 0) + 1
        duplicated = [f"{evt}×{cnt}" for evt, cnt in counts.items() if cnt > 1]
        if duplicated:
            return False, "重复注册：" + "、".join(duplicated)
        return True, "每事件 1 条"

    if target_id == "hermes":
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as exc:
            return False, f"无法读取 {path}：{exc}"
        try:
            import yaml
            data = yaml.safe_load(text) or {}
        except ImportError:
            return True, "未安装 PyYAML，跳过 Hermes 重复项解析（运行 agent_targets repair 可清理）"
        except Exception as exc:
            return False, f"无法解析 {path}：{exc}"
        hooks = data.get("hooks") if isinstance(data, dict) else None
        if not isinstance(hooks, dict):
            return False, f"{path} 缺少 hooks 对象"
        duplicated = []
        for event, entries in hooks.items():
            if not isinstance(entries, list):
                continue
            count = sum(
                1 for entry in entries
                if isinstance(entry, dict)
                and (
                    "agentrelay_hook_shim" in str(entry.get("command", ""))
                    or "agent_relay_hook" in str(entry.get("command", ""))
                )
            )
            if count > 1:
                duplicated.append(f"{event}×{count}")
        if duplicated:
            return False, "重复注册：" + "、".join(duplicated)
        return True, "每事件 1 条"

    if target_id == "antigravity":
        try:
            config = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            return False, f"无法读取 {path}：{exc}"
        if not isinstance(config, dict):
            return False, f"{path} 的根节点必须是 JSON 对象"
        extra = [
            key for key, value in config.items()
            if key != ANTIGRAVITY_HOOK_KEY and _antigravity_group_has_agentrelay(value)
        ]
        if extra:
            return False, "重复顶层钩子组：" + "、".join(extra)
        group = config.get(ANTIGRAVITY_HOOK_KEY)
        if not isinstance(group, dict):
            return False, f"{path} 缺少 {ANTIGRAVITY_HOOK_KEY} 钩子组"
        counts: dict[str, int] = {}
        for event, hook in _antigravity_iter_handlers(group):
            if is_agent_relay_hook(hook):
                counts[event] = counts.get(event, 0) + 1
        duplicated = [f"{evt}×{cnt}" for evt, cnt in counts.items() if cnt > 1]
        if duplicated:
            return False, "重复注册：" + "、".join(duplicated)
        return True, "每事件 1 条"

    return True, "该目标由安装流程合并（见 agent_targets repair/check）"


def _shim_path_for_target(meta: dict, fallback: Path | None) -> Path | None:
    skill_dir = meta.get("skill_dir")
    if skill_dir:
        return Path(skill_dir) / "scripts" / "agentrelay_hook_shim.py"
    return fallback


def _repair_codex_hooks(hooks_path: Path, venv_python: Path, meta: dict) -> bool:
    """将 Codex hooks.json 中的 AgentRelay Hook 原地收敛为每事件 1 条，并清理混入的 shim。"""
    try:
        config = json.loads(hooks_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise TargetError(f"无法安全修复格式无效的 {hooks_path}：{exc}") from exc
    if not isinstance(config, dict):
        raise TargetError(f"{hooks_path} 的根节点必须是 JSON 对象")
    hooks = config.setdefault("hooks", {})
    if not isinstance(hooks, dict):
        raise TargetError(f"{hooks_path} 中的 hooks 必须是 JSON 对象")
    hook_dir = Path(meta.get("hook_dir") or (hooks_path.parent / "hooks"))
    command = build_command([str(venv_python), *PYTHON_UTF8_ARGS, str(hook_dir / "agent_relay_hook.py")])
    changed = False
    for event in ("SessionStart", "UserPromptSubmit", "PreToolUse", "PostToolUse", "Stop"):
        entries = hooks.setdefault(event, [])
        if not isinstance(entries, list):
            raise TargetError(f"{hooks_path} 中的 hooks.{event} 必须是 JSON 数组")
        seen_owned, event_changed = dedupe_agent_relay_entries(entries, command, 10)
        changed = changed or event_changed
        if not seen_owned:
            entries.append({"hooks": [{"type": "command", "command": command, "timeout": 10}]})
            changed = True
    if not changed:
        return False
    backup_file(hooks_path, "before-agentrelay-install")
    atomic_write_json(hooks_path, config)
    return True


def audit_agent_hooks(targets: list[str], venv_python: Path, shim_path: Path) -> list[tuple[str, bool, str]]:
    """Report whether each target's real config has exactly one hook per event."""
    registry = agent_targets()
    results = []
    for target_id in targets:
        meta = registry.get(target_id)
        if not meta:
            results.append((target_id, False, "未知目标"))
            continue
        if meta.get("config_path") is None:
            results.append((target_id, True, "该目标无需 Hook 注册"))
            continue
        target_shim = _shim_path_for_target(meta, shim_path)
        ok, detail = registered_in_config(target_id, meta, venv_python, target_shim)
        results.append((meta.get("label", target_id), ok, detail))
    return results


def repair_agent_hooks(targets: list[str], venv_python: Path, shim_path: Path) -> list[str]:
    """Collapse duplicate AgentRelay hooks in each target's real config.

    Repeated installs left several variants (guarded shim, direct shim, direct
    main hook) per event, so the same prompt was injected once per variant.
    Every other hook in the file is preserved.
    """
    registry = agent_targets()
    report = []
    for target_id in targets:
        meta = registry.get(target_id)
        if not meta:
            report.append(f"{target_id}: 未知目标，跳过")
            continue
        config_path = meta.get("config_path")
        if config_path is None:
            report.append(f"{target_id}: 该目标无需 Hook 注册")
            continue
        path = Path(config_path)
        if not path.is_file():
            report.append(f"{target_id}: 配置文件不存在 {path}")
            continue
        target_shim = _shim_path_for_target(meta, shim_path) or shim_path
        if target_id == "codex":
            changed = _repair_codex_hooks(path, venv_python, meta)
        elif target_id == "claude":
            command = shim_command(venv_python, target_shim, "claude")
            changed = register_claude(path, command)
        elif target_id == "hermes":
            changed = register_hermes(path, venv_python, target_shim)
        elif target_id == "kimi":
            changed = register_kimi(path, venv_python, target_shim)
        elif target_id == "antigravity":
            changed = register_antigravity(path, venv_python, target_shim)
        else:
            report.append(f"{target_id}: 无需配置文件去重（扩展或仅 Skill 目标）")
            continue
        report.append(f"{target_id}: {'已收敛为每事件 1 条' if changed else '本来就是 1 条'}")
    return report


def cli_main(argv: list[str]) -> int:
    """供安装器通过虚拟环境 Python 调用的子命令入口。"""
    _configure_utf8_stdio()
    if len(argv) >= 3 and argv[0] == "register-hermes":
        config_path = Path(argv[1])
        entries = json.loads(argv[2])
        changed = register_hermes_with_yaml(config_path, entries)
        print("changed" if changed else "unchanged")
        return 0
    if argv[:1] == ["repair"]:
        targets = [t.strip() for t in (argv[1] if len(argv) > 1 else "codex,claude,hermes,kimi,antigravity").split(",") if t.strip()]
        venv_python = Path(sys.executable)
        shim_path = codex_home() / "skills" / "agent-relay" / "scripts" / "agentrelay_hook_shim.py"
        for line in repair_agent_hooks(targets, venv_python, shim_path):
            print(line)
        return 0
    if argv[:1] == ["check"]:
        targets = [t.strip() for t in (argv[1] if len(argv) > 1 else "codex,claude,pi,hermes,kimi,antigravity").split(",") if t.strip()]
        venv_python = Path(sys.executable)
        shim_path = codex_home() / "skills" / "agent-relay" / "scripts" / "agentrelay_hook_shim.py"
        failing = 0
        for label, ok, detail in audit_agent_hooks(targets, venv_python, shim_path):
            print(f"{'OK  ' if ok else 'FAIL'} {label} | {detail}")
            failing += 0 if ok else 1
        return 0 if failing == 0 else 1
    print(
        "用法：agent_targets.py register-hermes <config.yaml> <entries-json>\n"
        "      agent_targets.py repair [codex,claude,hermes,kimi,antigravity]\n"
        "      agent_targets.py check [codex,claude,pi,hermes,kimi,antigravity]",
        file=sys.stderr,
    )
    return 2


if __name__ == "__main__":
    raise SystemExit(cli_main(sys.argv[1:]))
