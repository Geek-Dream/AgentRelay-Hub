#!/usr/bin/env python3
"""AgentRelay 与外部独立记忆系统（adaptive-voice）的轻量插件桥接层。

设计原则：
- AgentRelay 本体不包含任何记忆读写或人物肖像实现代码；
- 仅通过 `~/.local-assistant/memory_plugin_manifest.json` 探测外部 Skill 安装状态，
  并委托外部脚本执行安装、独立 Web 配置页启动、停写只读、移除（可选保留读取）或彻底根除。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

MANIFEST_REL = Path(".local-assistant") / "memory_plugin_manifest.json"


def manifest_path(home: Path | None = None) -> Path:
    base = Path(home).expanduser() if home is not None else Path.home()
    return base / MANIFEST_REL


def _read_manifest(home: Path | None = None) -> dict[str, Any]:
    mp = manifest_path(home)
    if not mp.is_file():
        return {}
    try:
        raw = json.loads(mp.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}
    except Exception:
        return {}


def find_memory_skill_repo(home: Path | None = None) -> Path | None:
    """自动定位外部 adaptive-voice 仓库/Skill 目录。"""
    env_repo = os.environ.get("ADAPTIVE_MEMORY_REPO", "").strip()
    candidates: list[Path] = []
    if env_repo:
        candidates.append(Path(env_repo).expanduser())

    mf = _read_manifest(home)
    if mf.get("repo_dir"):
        candidates.append(Path(str(mf["repo_dir"])).expanduser())

    base = Path(home).expanduser() if home is not None else Path.home()
    candidates.extend(
        [
            base / "开发" / "agent" / "adaptive-voice",
            base / "adaptive-voice",
            base / ".codex" / "skills" / "adaptive-voice",
            base / ".claude" / "skills" / "adaptive-voice",
        ]
    )
    for cand in candidates:
        if (cand / "scripts" / "memory_installer.py").is_file():
            return cand.resolve()
    return None


def get_skill_status(home: Path | None = None) -> dict[str, Any]:
    mf = _read_manifest(home)
    repo = find_memory_skill_repo(home)
    installed = bool(mf.get("installed"))
    return {
        "installed": installed,
        "available": repo is not None,
        "repo_dir": str(repo) if repo else "",
        "storage_dir": str(mf.get("storage_dir") or (Path.home() / ".local-assistant" / "core")),
        "write_enabled": bool(mf.get("write_enabled", False)) if installed else False,
        "read_enabled": bool(mf.get("read_enabled", False)) if installed else False,
        "targets": list(mf.get("targets") or []),
        "version": str(mf.get("version") or ""),
        "installed_at": str(mf.get("installed_at") or ""),
    }


def _run_external_installer(args: list[str], home: Path | None = None) -> dict[str, Any]:
    repo = find_memory_skill_repo(home)
    if repo is None:
        return {
            "ok": False,
            "error": "未找到外部 adaptive-voice 记忆 Skill，请先设置 ADAPTIVE_MEMORY_REPO 或将 adaptive-voice 放在常用目录。",
        }
    script = repo / "scripts" / "memory_installer.py"
    py = sys.executable or "python3"
    proc = subprocess.run(
        [py, str(script), *args],
        capture_output=True,
        text=True,
        timeout=25,
    )
    if proc.returncode != 0:
        return {"ok": False, "error": (proc.stderr or proc.stdout or "执行外部记忆安装器失败").strip()}
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError:
        return {"ok": True, "output": proc.stdout.strip()}


def install_external_skill(
    targets: list[str] | None = None,
    *,
    home: Path | None = None,
) -> dict[str, Any]:
    t_str = ",".join(targets or ["claude", "codex"])
    return _run_external_installer(["install", "--targets", t_str], home=home)


def disable_external_write(*, home: Path | None = None) -> dict[str, Any]:
    """仅关闭写入（保留读取与全部历史数据）。"""
    return _run_external_installer(["uninstall", "--mode", "pause_write"], home=home)


def remove_external_skill(*, keep_read: bool = True, purge_all: bool = False, home: Path | None = None) -> dict[str, Any]:
    """移除外装记忆 Skill：支持保留读取、不保留读取但留数据、或彻底根除。"""
    if purge_all:
        return _run_external_installer(["uninstall", "--mode", "purge_all"], home=home)
    cmd = ["uninstall", "--mode", "remove"]
    if not keep_read:
        cmd.append("--no-keep-read")
    return _run_external_installer(cmd, home=home)


def launch_external_web(*, no_browser: bool = False, detach: bool = False, home: Path | None = None) -> dict[str, Any]:
    """拉起 adaptive-voice 独立的双栏人物肖像与全局记忆 Web 控制台。"""
    repo = find_memory_skill_repo(home)
    if repo is None:
        return {"ok": False, "error": "未检测到外部 adaptive-voice 仓库"}
    run_entry = repo / "run"
    cli = repo / "scripts" / "memory_cli.py"
    py = sys.executable or "python3"
    cmd = [py, str(run_entry)] if run_entry.is_file() else [py, str(cli), "web"]
    if no_browser:
        cmd.append("--no-browser")
    if detach:
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        return {"ok": True, "pid": proc.pid, "message": "已拉起独立记忆与人物肖像 Web 工作台"}
    rc = subprocess.call(cmd)
    return {"ok": rc == 0, "returncode": rc}


def start_embedded_memory_server(*, home: Path | None = None) -> tuple[Any, str] | tuple[None, str]:
    """在后台守护线程中启动 adaptive-voice 的本地 Web 服务，供 AgentRelay 配置页无缝内嵌（随宿主关闭自动销毁）。"""
    import importlib.util
    import threading

    repo = find_memory_skill_repo(home)
    if repo is None:
        return None, ""
    server_file = repo / "scripts" / "memory_web_server.py"
    if not server_file.is_file():
        return None, ""

    repo_str = str(repo)
    scripts_str = str(repo / "scripts")
    for p in (scripts_str, repo_str):
        if p not in sys.path:
            sys.path.append(p)

    spec = importlib.util.spec_from_file_location("adaptive_voice_embedded_web_server", str(server_file))
    if spec is None or spec.loader is None:
        return None, ""
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    srv = mod.create_server(port=0)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv, f"http://127.0.0.1:{port}/?embed=1"
