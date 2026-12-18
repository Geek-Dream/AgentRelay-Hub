#!/usr/bin/env python3
"""Install AgentRelay and open the new independent configuration console."""
from __future__ import annotations

import argparse
import importlib
import json
import os
import sys
import webbrowser
from pathlib import Path


ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _choose_mode(has_config: bool, input_fn=None, *, has_memory_skill: bool = False) -> str | None:
    """Ask whether to initialize, modify existing configuration, or open external memory skill config."""
    input_fn = input if input_fn is None else input_fn
    print("\n请选择要执行的操作：")
    print("  1. 初始化：安装/更新文件，然后打开配置页")
    if has_config:
        print("  2. 修改配置：跳过安装，直接打开现有配置页")
    else:
        print("  2. 修改配置（当前没有现有配置，不可用）")
    if has_memory_skill:
        print("  3. 记忆系统配置：打开外装 adaptive-voice 人物肖像与全局记忆独立配置页")
    prompt_tip = "输入 1、2 或 3：" if has_memory_skill else "输入 1 或 2："
    while True:
        try:
            choice = str(input_fn(prompt_tip)).strip()
        except EOFError:
            return None
        if choice == "1":
            return "init"
        if choice == "2":
            if has_config:
                return "modify"
            print("[提示] 尚无现有配置，请先选择 1 初始化。")
            continue
        if choice == "3" and has_memory_skill:
            return "memory_config"
        print("[提示] " + ("请输入 1、2 或 3。" if has_memory_skill else "请输入 1 或 2。"))


def _confirm(input_fn=None) -> bool:
    input_fn = input if input_fn is None else input_fn
    try:
        return str(input_fn("确认执行？输入 y/Y 回车：")).strip().lower() == "y"
    except EOFError:
        return False


def _codex_hooks_need_repair(path: Path) -> bool:
    """Only rewrite hooks.json when an old installer left duplicates."""
    try:
        config = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    hooks = config.get("hooks") if isinstance(config, dict) else None
    if not isinstance(hooks, dict):
        return False
    for entries in hooks.values():
        if not isinstance(entries, list):
            continue
        owned = [
            str(hook.get("command", ""))
            for entry in entries
            if isinstance(entry, dict)
            for hook in (entry.get("hooks") or [])
            if isinstance(hook, dict)
            and (
                "agent_relay_hook" in str(hook.get("command", ""))
                or "agentrelay_hook_shim" in str(hook.get("command", ""))
            )
        ]
        if len(owned) > 1:
            return True
        if any("agentrelay_hook_shim" in command for command in owned):
            return True
    return False


def _repair_hook_registrations(install, home: Path | None = None) -> None:
    """Collapse stale duplicate hooks before opening the configuration page."""
    codex_home = getattr(install, "CODEX_HOME", None)
    hooks_json = getattr(install, "HOOKS_JSON", None)
    base = (
        Path(hooks_json).parent if isinstance(hooks_json, (str, Path))
        else Path(codex_home) if isinstance(codex_home, (str, Path))
        else None
    )
    if not isinstance(hooks_json, (str, Path)) and base is not None:
        hooks_json = base / "hooks.json"
    if isinstance(hooks_json, (str, Path)):
        hooks_path = Path(hooks_json)
        if hooks_path.is_file() and _codex_hooks_need_repair(hooks_path):
            try:
                install.merge_hooks_json()
                print("[修复] Codex Hook 重复注册已收敛为每事件 1 条。")
            except (OSError, RuntimeError, ValueError) as exc:
                print(f"[提示] Codex Hook 自动修复跳过：{exc}", file=sys.stderr)

    venv_python = getattr(install, "VENV_PYTHON", None)
    if not isinstance(venv_python, (str, Path)):
        return
    # Claude's config lives beside CODEX_HOME in a real install. A temp home
    # used by tests must not reach back into the real ~/.claude.
    home = Path(home) if home is not None else (
        base.parent if base is not None and base.is_relative_to(Path.home()) else None
    )
    if home is None:
        return
    for target_id in ("claude", "hermes", "kimi", "antigravity"):
        try:
            from scripts import agent_targets

            registry = agent_targets.agent_targets(base)
            meta = registry.get(target_id)
            if not meta or not meta.get("config_path"):
                continue
            config_file = Path(meta["config_path"])
            if not config_file.is_relative_to(home):
                continue
            shim = Path(meta["skill_dir"]) / "scripts" / "agentrelay_hook_shim.py"
            if not config_file.is_file() or not shim.is_file():
                continue
            changed = False
            if target_id == "claude":
                command = agent_targets.shim_command(Path(venv_python), shim, "claude")
                changed = agent_targets.register_claude(config_file, command)
            elif target_id == "hermes":
                changed = agent_targets.register_hermes(config_file, Path(venv_python), shim)
            elif target_id == "kimi":
                changed = agent_targets.register_kimi(config_file, Path(venv_python), shim)
            elif target_id == "antigravity":
                changed = agent_targets.register_antigravity(
                    config_file, Path(venv_python), shim
                )
            if changed:
                print(f"[修复] {meta['label']} Hook 注册已收敛为每事件 1 条。")
        except (OSError, RuntimeError, ValueError) as exc:
            print(f"[提示] {target_id} Hook 自动修复跳过：{exc}", file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="AgentRelay 安装与新配置页")
    parser.add_argument("--targets", default="", help="非交互安装目标，逗号分隔")
    parser.add_argument(
        "--skills",
        default="",
        help="安装指定开发 Skill，逗号分隔；all 表示全部；默认本机已装项加 Vue 兜底",
    )
    parser.add_argument("--no-skills", action="store_true", help="不安装额外开发 Skill")
    parser.add_argument(
        "--skip-agent-install",
        action="store_true",
        help="只安装基础脚本与 Skill，不把 Agent 目标的 Hook/Skill 接入",
    )
    parser.add_argument("--skips-install", action="store_true", help="跳过文件安装，仅打开新配置页")
    parser.add_argument("--init", action="store_true", help="跳过交互菜单，直接执行初始化")
    parser.add_argument("--modify", action="store_true", help="跳过交互菜单，直接修改现有配置")
    parser.add_argument("--with-memory-skill", action="store_true", help="初始化时同时安装外装 adaptive-voice 记忆系统")
    parser.add_argument("--memory-config", action="store_true", help="直接打开已安装的外装记忆系统独立配置页（选项 3）")
    parser.add_argument("--yes", action="store_true", help="跳过交互菜单的 y/Y 确认")
    parser.add_argument("--no-browser", action="store_true", help="不自动打开浏览器")
    parser.add_argument(
        "--skip-browser",
        action="store_true",
        help="跳过 Playwright/Chromium 浏览器下载（弱网或 Windows 极速安装推荐，核心功能不受影响）",
    )
    parser.add_argument("--menu", action="store_true", help="使用终端安装与配置菜单")
    parser.add_argument(
        "--adaptive-voice-source",
        type=Path,
        default=None,
        help="可选：Adaptive Voice skill 的显式本地源目录",
    )
    parser.add_argument("--install-daemon", action="store_true", help="生成后台服务配置")
    parser.add_argument("--register-daemon", action="store_true", help="注册已生成的后台服务")
    args = parser.parse_args(argv)
    if args.init and args.modify:
        print("[错误] --init 与 --modify 不能同时使用。", file=sys.stderr)
        return 2
    install = importlib.import_module("scripts.installer")
    if args.adaptive_voice_source is not None:
        os.environ["ADAPTIVE_VOICE_SOURCE"] = str(
            args.adaptive_voice_source.expanduser().resolve()
        )
    if sys.version_info < (3, 10):
        print("[错误] 需要 Python 3.10 或更高版本。", file=sys.stderr)
        return 1
    install.configure_utf8_output()
    try:
        from scripts import config_manager, memory_skill_bridge

        config_path = config_manager.config_path(install.CODEX_HOME)
        has_config = config_path.is_file()
        config_mode = "existing" if has_config else "first_run"
        mem_status = memory_skill_bridge.get_skill_status()
        has_memory_skill = bool(mem_status.get("installed"))

        if args.memory_config:
            choice = "memory_config"
        elif args.init:
            choice = "init"
        elif args.modify:
            choice = "modify"
        elif args.skips_install:
            choice = "open"
        elif sys.stdin.isatty() and not args.targets:
            print(f"配置路径：{config_path}")
            print("状态：" + ("检测到现有配置" if has_config else "尚无现有配置"))
            if has_memory_skill:
                print(f"外装记忆系统：已安装（{mem_status.get('storage_dir')}）")
            choice = _choose_mode(has_config, has_memory_skill=has_memory_skill)
            if choice is None:
                print("已取消，未做任何修改。")
                return 0
            if not args.yes and not _confirm():
                print("已取消，未做任何修改。")
                return 0
        else:
            choice = "init"

        if choice == "memory_config":
            if not has_memory_skill:
                print("[提示] 尚未安装外装 adaptive-voice 记忆系统，请先通过初始化安装或在配置页启用。", file=sys.stderr)
                return 1
            res = memory_skill_bridge.launch_external_web(no_browser=args.no_browser, detach=False)
            if not res.get("ok"):
                print(f"[错误] 无法打开外装记忆系统配置页：{res.get('error')}", file=sys.stderr)
                return 1
            return 0
        if choice == "modify" and not has_config:
            print(
                f"[错误] 没有可修改的现有配置：{config_path}\n"
                "请先去终端运行 python3 install.py 选择 1 初始化。",
                file=sys.stderr,
            )
            return 1
        skip_install = choice in {"modify", "open"}
        if skip_install:
            if has_config:
                print(f"[读取] 检测到现有配置，按“修改”打开：{config_path}")
            else:
                print(f"[初始化] 尚无配置，按“首次初始化”打开：{config_path}")
        elif has_config:
            print("[提示] 已选择初始化，但检测到现有配置；本次只更新文件，不会重置现有值。")
            print(f"[修改] 检测到现有配置，安装器只更新文件，不会重置审查官/Fusion：{config_path}")
        else:
            print("[初始化] 首次安装：安装文件后在新页面完成配置。")
        if args.skip_browser:
            os.environ["AGENTRELAY_SKIP_BROWSER"] = "1"
        install.ensure_web_environment()
        if not skip_install:
            install.validate_publish_tree()
            install.check_base_environment()
            install.ensure_virtualenv()
            install.install_dependencies()
            try:
                install.install_and_verify_chromium()
            except RuntimeError as exc:
                print(
                    f"[警告] Chromium 安装或验证未完成（{exc}），已降级继续；核心 Hook/Skill/API/MCP 仍可正常使用。",
                    file=sys.stderr,
                )
            targets = [value.strip() for value in args.targets.split(",") if value.strip()]
            config, save_config = install._load_local_config()
            if targets:
                effective_targets = targets
            else:
                saved_targets = [
                    str(item).strip()
                    for item in (config.get("install_targets") or [])
                    if isinstance(item, str) and item.strip()
                ]
                effective_targets = saved_targets or ["codex"]
            install.install_files(include_hooks="codex" in effective_targets)
            if "codex" in effective_targets:
                install.merge_hooks_json()
            from scripts import skill_catalog

            catalog = install.load_install_skill_catalog(effective_targets)
            skills = skill_catalog.selection_from_cli(
                catalog, args.skills, args.no_skills
            )
            if not args.skip_agent_install:
                results, errors = install.apply_agent_targets(effective_targets, skills)
                install.print_verify_results(results, errors)
                if errors:
                    print(
                        "[提示] 部分 Agent/Skill 未安装成功，但基础文件和配置页仍可继续；"
                        "可在新页面中查看状态。",
                        file=sys.stderr,
                    )
            config["install_targets"] = effective_targets
            config["install_skills"] = skills
            save_config(config, install.CODEX_HOME)

            # 可选安装外装 adaptive-voice 独立记忆系统（装完后以后启动将自动出现选项 3）
            want_memory = bool(args.with_memory_skill)
            if not want_memory and not has_memory_skill and mem_status.get("available") and sys.stdin.isatty() and not args.yes:
                try:
                    ans = input("\n是否可选安装外装记忆系统（adaptive-voice 肖像与神经网记忆）？输入 y 安装，回车跳过：").strip().lower()
                    want_memory = ans in {"y", "yes"}
                except (EOFError, StopIteration):
                    want_memory = False
            if want_memory:
                m_res = memory_skill_bridge.install_external_skill(effective_targets)
                if m_res.get("ok"):
                    print(f"[外装记忆系统] 已安装完成（存储目录：{m_res.get('storage_dir')}），下次启动将提供选项 3 独立配置入口。")
                else:
                    print(f"[外装记忆系统] 安装跳过：{m_res.get('error')}", file=sys.stderr)
        _repair_hook_registrations(install)
        if args.install_daemon or args.register_daemon:
            os.environ["AGENTRELAY_INSTALL_DAEMON"] = "1"
        service = install.write_daemon_service_config()
        if args.register_daemon and service is not None:
            install.register_daemon_service(service)
        if not skip_install:
            install.print_next_steps()
        if args.menu:
            install.run_chinese_menu()
            return 0
        from scripts.new_config_server import run_configurator

        opener = (lambda _url: None) if args.no_browser else webbrowser.open
        start_wizard = choice == "init" or not has_config
        run_configurator(
            home=install.CODEX_HOME,
            opener=opener,
            config_mode=config_mode,
            wizard=start_wizard,
        )
    except (ImportError, OSError, RuntimeError, ValueError) as exc:
        print(f"[错误] 新配置页无法启动：{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print("\n已结束，已保存的配置不受影响。")
        raise SystemExit(0)
