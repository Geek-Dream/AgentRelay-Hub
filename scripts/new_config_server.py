"""Loopback-only server for the independent AgentRelay configuration console.

Each endpoint is deliberately small and independently guarded: one broken
section returns a useful error instead of taking down the whole page.
"""
from __future__ import annotations

import importlib
import json
import re
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit
from urllib.parse import urlparse
from urllib.request import Request, urlopen

try:
    from scripts import config_manager
except ImportError:
    import config_manager


def _optional_module(name: str):
    """Import a sibling installed script without requiring a source package."""
    try:
        return importlib.import_module(f"scripts.{name}")
    except ImportError:
        return importlib.import_module(name)


_PROVIDER_SECTIONS = {
    "api": "api_providers",
    "local": "local_providers",
    "web": "web_providers",
}


def _install_module():
    try:
        return importlib.import_module("scripts.installer")
    except ImportError:
        try:
            return importlib.import_module("installer")
        except ImportError:
            return None


def _valid_url(value: str) -> bool:
    parsed = urlparse(str(value or ""))
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


def _valid_provider_id(value: str) -> bool:
    return bool(re.fullmatch(r"[a-z0-9][a-z0-9-]*", value or ""))


def _probe_models(endpoint: str, api_key: str = "") -> tuple[bool, list[str], str]:
    install = _install_module()
    if install is not None and hasattr(install, "_probe_models"):
        return install._probe_models(endpoint, api_key)
    base = endpoint.rstrip("/")
    if base.endswith("/chat/completions"):
        base = base[: -len("/chat/completions")]
    headers = {"Accept": "application/json", "User-Agent": "AgentRelay/1.0"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    try:
        with urlopen(Request(base + "/models", headers=headers), timeout=5) as response:
            data = json.loads(response.read().decode("utf-8"))
        models = [
            str(item.get("id"))
            for item in data.get("data", [])
            if isinstance(item, dict) and item.get("id")
        ]
        return True, models, "连接成功"
    except Exception as exc:
        return False, [], f"连接失败：{type(exc).__name__}"


def _json_safe(value: Any) -> Any:
    """Return a copy that is safe to embed as JSON in a web response."""
    try:
        return json.loads(json.dumps(value, ensure_ascii=False))
    except (TypeError, ValueError):
        return str(value)


def _read_jsonl_tail(path: Path, *, limit: int = 20, max_bytes: int = 256 * 1024) -> list[dict]:
    """Read a bounded tail of a JSONL file without failing the caller."""
    try:
        with path.open("rb") as handle:
            handle.seek(0, 2)
            size = handle.tell()
            handle.seek(max(0, size - max_bytes))
            lines = handle.read().decode("utf-8", errors="replace").splitlines()
    except OSError:
        return []
    records = []
    for line in lines:
        try:
            item = json.loads(line)
        except (TypeError, ValueError):
            continue
        if isinstance(item, dict):
            records.append(item)
    return records[-max(1, limit):]


def _relative_time(timestamp: Any) -> str:
    try:
        value = float(timestamp)
    except (TypeError, ValueError):
        return ""
    if value > 10_000_000_000:
        value /= 1000
    age = max(0, int(time.time() - value))
    if age < 60:
        return f"{age} 秒前"
    if age < 3600:
        return f"{age // 60} 分钟前"
    if age < 86400:
        return f"{age // 3600} 小时前"
    return f"{age // 86400} 天前"


def _page(home: Path | None = None, config_mode: str | None = None, wizard: bool = False) -> str:
    new_config_web = _optional_module("new_config_web")

    return new_config_web.render(public_config(home, config_mode=config_mode, wizard=wizard))


def _activity_evidence(config: dict[str, Any], home: Path) -> dict[str, Any]:
    """Read local evidence only; no provider request is made here."""
    fusion_trace = home / "agent_relay_tracker" / "logs" / "fusion-trace.jsonl"
    fusion_events = _read_jsonl_tail(fusion_trace, limit=50)
    fusion_tail = [
        {
            "event": item.get("event") or item.get("stage") or "",
            "stage": item.get("stage") or "",
            "status": item.get("status") or "",
            "error": item.get("error") or "",
            "at": _relative_time(item.get("timestamp_unix")),
        }
        for item in fusion_events[-8:]
    ]
    commander_roots = [
        Path.cwd() / ".agentrelay" / "commander",
        home / "skills" / "agent-relay" / "runtime" / "commander",
    ]
    commander_paths = [
        path
        for root in commander_roots
        for path in [
            root / "commander-events.jsonl",
            *sorted(
                root.glob("*/commander-events.jsonl"),
                key=lambda item: item.stat().st_mtime if item.exists() else 0,
                reverse=True,
            )[:3],
        ]
    ]
    commander_events = next(
        (path for path in commander_paths if path.is_file()),
        commander_paths[0],
    )
    commander_records = _read_jsonl_tail(commander_events, limit=8)
    if not commander_records:
        for candidate in commander_paths:
            if candidate == commander_events:
                continue
            commander_records = _read_jsonl_tail(candidate, limit=8)
            if commander_records:
                commander_events = candidate
                break
    commander_tail = [
        {
            "type": item.get("type") or "",
            "task_id": item.get("task_id") or "",
            "at": _relative_time(item.get("timestamp") or item.get("created_at")),
            "message": str(item.get("message") or "")[:180],
        }
        for item in commander_records
    ]
    return {
        "fusion": {
            "trace_path": str(fusion_trace),
            "count": len(fusion_events),
            "recent": fusion_tail,
        },
        "commander": {
            "trace_path": str(commander_events),
            "count": len(commander_tail),
            "recent": commander_tail,
        },
    }


def public_config(
    home: Path | None = None,
    config_mode: str | None = None,
    wizard: bool = False,
) -> dict[str, Any]:
    """Assemble the page snapshot, isolating optional sections."""
    home = Path(home).expanduser() if home is not None else config_manager.codex_home()
    path = config_manager.config_path(home)
    saved = path.is_file()
    mode = "existing" if saved else "first_run"
    config = config_manager.load_config(home)
    result = _json_safe(config)
    result["config_path"] = str(path)
    result["config_mode"] = mode
    result["config_saved"] = saved
    result["wizard_enabled"] = bool(wizard)
    result["messages"] = {
        "enabled": config_manager.messages_enabled(config),
        "live_invoke": config_manager.messages_live_invoke_enabled(config),
    }
    try:
        fusion_mode = _optional_module("fusion_mode")

        result["fusion_state"] = fusion_mode.fusion_state(config=config, home=home)
    except Exception as exc:
        result["fusion_state"] = {
            "delegable": False,
            "reason": f"FUSION_STATE_ERROR: {exc}",
        }
    try:
        at = _optional_module("agent_targets")

        registry = at.agent_targets()
        detection = at.detect_agents(registry)
        result["agents"] = {
            target_id: {
                "id": target_id,
                "label": meta["label"],
                "level": meta["level"],
                "level_note": meta["level_note"],
                "detected": detection.get(target_id, False),
                "relay_installed": at.relay_installed(target_id, meta),
                "config_path": str(meta["config_path"]) if meta["config_path"] else "",
            }
            for target_id, meta in registry.items()
        }
    except Exception as exc:
        result["agents"] = {}
        result["agents_error"] = str(exc)
    install = _install_module()
    try:
        if install is not None and hasattr(install, "detected_executables"):
            result["executables"] = install.detected_executables()
        else:
            result["executables"] = [
                {
                    "agent": agent_id,
                    "label": label,
                    "path": shutil.which(binary) or "",
                    "ok": bool(shutil.which(binary)),
                }
                for agent_id, label, binary in (
                    ("codex", "Codex CLI", "codex"),
                    ("claude", "Claude Code", "claude"),
                    ("pi", "Pi", "pi"),
                    ("opencode", "OpenCode", "opencode"),
                    ("hermes", "Hermes", "hermes"),
                    ("kimi", "Kimi Code", "kimi"),
                    ("antigravity", "Antigravity", "agy"),
                )
            ]
    except Exception as exc:
        result["executables"] = []
        result["executables_error"] = str(exc)
    try:
        agent_message_probe = _optional_module("agent_message_probe")
        MessageBus = _optional_module("agent_message_bus").MessageBus

        result["message_agents"] = agent_message_probe.list_peers(MessageBus(), "recent")
    except Exception as exc:
        result["message_agents"] = []
        result["message_agents_error"] = str(exc)
    result["notifications"] = {"enabled": False, **(config.get("notifications") or {})}
    result["voice_state"] = _voice_state(config, home)
    result["evidence"] = _activity_evidence(config, home)
    for section in _PROVIDER_SECTIONS.values():
        for item in result.get(section) or []:
            if isinstance(item, dict):
                item["api_key_configured"] = bool(item.get("api_key"))
                item.pop("api_key", None)
    return result


def _settings(config: dict[str, Any], data: dict[str, Any]) -> None:
    """Apply only explicitly submitted settings."""
    fusion = data.get("fusion")
    if isinstance(fusion, dict):
        fusion_mode = _optional_module("fusion_mode")

        changes = {
            key: fusion[key]
            for key in ("enabled", "provider_id", "tool_mode", "timeout", "max_steps")
            if key in fusion
        }
        config["fusion"] = fusion_mode.validated_fusion_config(
            config,
            changes,
            confirm_coding=bool(fusion.get("confirm_coding")),
        )
    commander = data.get("commander")
    if isinstance(commander, dict):
        enabled = bool(commander.get("enabled", False))
        terminal = str(
            commander.get("terminal_path") or commander.get("terminal") or "codex"
        ).strip() or "codex"
        try:
            max_agents = int(commander.get("max_agents", 5))
        except (TypeError, ValueError):
            max_agents = 5
        config.setdefault("commander", {}).update(
            {
                "enabled": enabled,
                "manual_disabled": not enabled,
                "terminal": terminal,
                "terminal_path": terminal,
                "max_agents": max(1, min(5, max_agents)),
            }
        )
    notifications = data.get("notifications")
    if isinstance(notifications, dict):
        target = config.setdefault("notifications", {})
        for key in ("enabled", "review_enabled"):
            if key in notifications:
                target[key] = bool(notifications[key])
    messages = data.get("messages")
    if isinstance(messages, dict):
        target = config.setdefault("messages", {"enabled": True, "live_invoke": True})
        if "enabled" in messages:
            target["enabled"] = bool(messages["enabled"])
        if "live_invoke" in messages:
            target["live_invoke"] = bool(messages["live_invoke"])
    voice = data.get("voice")
    if isinstance(voice, dict) and "mode" in voice:
        voice_mode = _optional_module("voice_mode")
        config["voice"] = {"mode": voice_mode.normalize_mode(voice.get("mode"), strict=True)}


def _voice_state(config: dict[str, Any], home: Path | None) -> dict[str, Any]:
    try:
        voice_mode = _optional_module("voice_mode")
        resolved_home = home or config_manager.codex_home()
        mode = voice_mode.normalize_mode((config.get("voice") or {}).get("mode"))
        profile_path = voice_mode.target_profile_path(resolved_home)
        saved_text = voice_mode.profile_text(resolved_home)
        try:
            candidates = voice_mode.pending_candidates(resolved_home)
        except Exception:
            candidates = []
        return {
            "mode": mode,
            "profile_path": str(profile_path),
            "profile_text": saved_text,
            "has_profile": bool(saved_text),
            "pending_candidates": candidates,
        }
    except Exception as exc:
        return {
            "mode": "normal",
            "profile_path": "",
            "profile_text": "",
            "has_profile": False,
            "pending_candidates": [],
            "error": str(exc),
        }


def _save_voice_profile(data: dict[str, Any], home: Path | None) -> dict[str, Any]:
    if not data.get("consent"):
        raise ValueError("必须先勾选“明确同意保存画像”后才能写入个人画像")
    text = str(data.get("text") or "").strip()
    if not text:
        raise ValueError("画像内容不能为空")
    voice_mode = _optional_module("voice_mode")
    resolved_home = home or config_manager.codex_home()
    path = voice_mode.target_profile_path(resolved_home)
    if not text.startswith("#"):
        text = f"{voice_mode.PROFILE_HEADER}\n\n{voice_mode.PROFILE_INTRO}\n\n## 表达风格\n{text}\n"
    else:
        text = text + "\n"
    voice_mode.backup_profile(path)
    voice_mode._atomic_write_text(path, text)
    return {"saved": True, "path": str(path)}


def _undo_voice_profile(home: Path | None) -> dict[str, Any]:
    voice_mode = _optional_module("voice_mode")
    resolved_home = home or config_manager.codex_home()
    return voice_mode.restore_profile(resolved_home)


def _decide_voice_candidate(data: dict[str, Any], home: Path | None) -> dict[str, Any]:
    action = str(data.get("action") or "").strip().lower()
    candidate_id = str(data.get("id") or "").strip()
    if not candidate_id:
        raise ValueError("缺少候选 ID")
    voice_mode = _optional_module("voice_mode")
    resolved_home = home or config_manager.codex_home()
    if action == "accept":
        return voice_mode.accept_candidate(candidate_id, home=resolved_home)
    if action == "reject":
        return voice_mode.reject_candidate(
            candidate_id,
            home=resolved_home,
            reason=str(data.get("reason") or "在配置中心拒绝"),
        )
    raise ValueError("action 必须是 accept 或 reject")
    router = data.get("api_router")
    if isinstance(router, dict) and router.get("port"):
        try:
            port = int(router["port"])
        except (TypeError, ValueError):
            raise ValueError("API 路由端口必须是整数") from None
        config["api_router"] = {"port": max(1024, min(65535, port))}


def _provider_kind(kind: str) -> str:
    value = str(kind or "").strip().lower()
    if value not in _PROVIDER_SECTIONS:
        raise ValueError("Provider 类型必须是 api、local 或 web")
    return _PROVIDER_SECTIONS[value]


def _upsert_provider(config: dict[str, Any], kind: str, value: dict[str, Any]) -> dict[str, Any]:
    section = _provider_kind(kind)
    provider_id = str(value.get("id") or "").strip().lower()
    if not _valid_provider_id(provider_id):
        raise ValueError("Provider 别名只能使用小写字母、数字和短横线")
    existing = next(
        (
            item
            for item in config.get(section) or []
            if isinstance(item, dict) and item.get("id") == provider_id
        ),
        {},
    )
    name = str(value.get("name") or provider_id)
    enabled = bool(value.get("enabled", True))
    if kind == "api":
        endpoint = str(value.get("endpoint") or "").strip()
        model = str(value.get("model") or "").strip()
        if not _valid_url(endpoint) or not model:
            raise ValueError("API 地址和模型名称不能为空")
        api_key = str(value.get("api_key") or existing.get("api_key") or "")
        fmt = str(value.get("format") or existing.get("format") or "chat")
        if fmt not in {"chat", "responses", "anthropic"}:
            fmt = "chat"
        provider = {
            **existing,
            "id": provider_id,
            "name": name,
            "endpoint": endpoint,
            "model": model,
            "api_key": api_key,
            "format": fmt,
            "vision": bool(value.get("vision", existing.get("vision", False))),
            "enabled": enabled,
        }
    elif kind == "local":
        endpoint = str(value.get("endpoint") or "").strip()
        model = str(value.get("model") or "").strip()
        if not _valid_url(endpoint) or not model:
            raise ValueError("本地接口地址和模型名称不能为空")
        provider = {
            **existing,
            "id": provider_id,
            "name": name,
            "endpoint": endpoint,
            "model": model,
            "vision": bool(value.get("vision", existing.get("vision", False))),
            "enabled": enabled,
        }
    else:
        url = str(value.get("base_url") or value.get("url") or "").strip()
        if not _valid_url(url):
            raise ValueError("网页地址必须是 HTTP(S) 地址")
        provider = {
            **existing,
            "id": provider_id,
            "name": name,
            "url": url,
            "base_url": url,
            "enabled": enabled,
            "adapter": "deepseek" if provider_id == "deepseek-web" else "generic",
        }
    provider = config_manager.normalize_provider_limits(provider, kind)
    entries = [item for item in config.get(section) or [] if not isinstance(item, dict) or item.get("id") != provider_id]
    entries.append(provider)
    config[section] = entries
    return provider


def _run_api_test(config: dict[str, Any], data: dict[str, Any]) -> dict[str, Any]:
    """Test the submitted form values, falling back to the saved key only."""
    mode = str(data.get("mode") or "chat")
    provider_id = str(data.get("id") or "").strip()
    saved = next(
        (
            item
            for item in config.get("api_providers") or []
            if isinstance(item, dict) and item.get("id") == provider_id
        ),
        {},
    )
    endpoint = str(data.get("endpoint") or saved.get("endpoint") or "").strip()
    model = str(data.get("model") or saved.get("model") or "").strip()
    api_key = str(data.get("api_key") or saved.get("api_key") or "").strip()
    fmt = str(data.get("format") or saved.get("format") or "chat")
    if not _valid_url(endpoint):
        raise ValueError("API 地址必须是 HTTP(S) 地址")
    if not model:
        raise ValueError("模型名称不能为空")
    item = {
        "id": provider_id or "test-provider",
        "endpoint": endpoint,
        "model": model,
        "api_key": api_key,
        "format": fmt,
    }
    started = time.monotonic()
    if mode == "connect":
        ok, models, message = _probe_models(endpoint, api_key)
        detail = message
        if ok and models:
            detail = f"{message}；发现 {len(models)} 个模型"
        return {
            "ok": ok,
            "message": detail,
            "detail": detail,
            "models": models,
            "elapsed_ms": round((time.monotonic() - started) * 1000),
        }
    install = _install_module()
    if install is not None and hasattr(install, "test_api_provider"):
        message = install.test_api_provider({**saved, **item})
        ok = any(token in message for token in ("接口可用", "成功"))
    else:
        ok, models, message = _probe_models(endpoint, api_key)
        if ok:
            message = f"{message}；发现 {len(models)} 个模型" if models else message
    return {
        "ok": ok,
        "message": message,
        "detail": message,
        "elapsed_ms": round((time.monotonic() - started) * 1000),
    }


def _run_provider_test(config: dict[str, Any], data: dict[str, Any]) -> dict[str, Any]:
    """Test one local/web provider using its configured transport."""
    kind = str(data.get("kind") or "api").strip().lower()
    if kind == "api":
        return _run_api_test(config, data)
    provider_id = str(data.get("id") or "").strip()
    section = _provider_kind(kind)
    saved = next(
        (
            item
            for item in config.get(section) or []
            if isinstance(item, dict) and item.get("id") == provider_id
        ),
        {},
    )
    if not saved:
        raise ValueError(f"找不到已保存的 {kind} Provider：{provider_id}")
    started = time.monotonic()
    if kind == "web":
        install = _install_module()
        if install is None or not hasattr(install, "test_web_provider"):
            return {
                "ok": False,
                "message": "当前安装缺少网页 Provider 测试模块，未自动打开浏览器。",
                "detail": "当前安装缺少网页 Provider 测试模块，未自动打开浏览器。",
                "elapsed_ms": round((time.monotonic() - started) * 1000),
            }
        message = install.test_web_provider(saved)
        ok = message.startswith("就绪检查通过") or message.startswith("对话完成")
        return {
            "ok": ok,
            "message": message,
            "detail": message,
            "elapsed_ms": round((time.monotonic() - started) * 1000),
        }
    endpoint = str(data.get("endpoint") or saved.get("endpoint") or "").strip()
    model = str(data.get("model") or saved.get("model") or "").strip()
    if not _valid_url(endpoint):
        raise ValueError("本地接口地址必须是 HTTP(S) 地址")
    if not model:
        raise ValueError("模型名称不能为空")
    ok, models, message = _probe_models(endpoint)
    detail = message
    if ok and models:
        detail = f"{message}；发现 {len(models)} 个模型"
    return {
        "ok": ok,
        "models": models,
        "message": detail,
        "detail": detail,
        "elapsed_ms": round((time.monotonic() - started) * 1000),
    }


def _agent_registry() -> dict[str, dict]:
    return _optional_module("agent_targets").agent_targets()


def _connect_agent(
    config: dict[str, Any], target_id: str, home: Path | None = None
) -> dict[str, Any]:
    """Install one agent's Skill and Hook registration from the page."""
    at = _optional_module("agent_targets")
    registry = at.agent_targets()
    meta = registry.get(target_id)
    if meta is None:
        raise ValueError(f"未知 Agent：{target_id}")
    install = _install_module()
    if install is None:
        raise RuntimeError("当前安装缺少 installer 模块，无法写入 Hook")
    if hasattr(install, "ensure_web_environment"):
        install.ensure_web_environment()
    results, errors = install.apply_agent_targets([target_id], [])
    if errors:
        raise RuntimeError(f"{meta['label']} 接入失败：{errors[target_id]}")
    targets = [item for item in config.get("install_targets") or [] if isinstance(item, str)]
    if target_id not in targets:
        targets.append(target_id)
        config["install_targets"] = targets
        target_home = Path(home).expanduser() if home is not None else config_manager.codex_home()
        config_manager.save_config(config, target_home)
    return {
        "ok": True,
        "message": f"{meta['label']} 已接入",
        "detail": f"Hook 与 Skill 已写入：{meta.get('config_path') or meta.get('skill_dir')}",
    }


def _disconnect_agent(
    config: dict[str, Any], target_id: str, home: Path | None = None
) -> dict[str, Any]:
    """Remove only AgentRelay-owned Hook registrations and files."""
    at = _optional_module("agent_targets")
    registry = at.agent_targets()
    meta = registry.get(target_id)
    if meta is None:
        raise ValueError(f"未知 Agent：{target_id}")
    if not at.relay_installed(target_id, meta):
        raise ValueError(f"{meta['label']} 当前未接入")
    changes = at.unregister_agent_relay(target_id, meta)
    targets = [
        item for item in config.get("install_targets") or []
        if isinstance(item, str) and item != target_id
    ]
    config["install_targets"] = targets
    target_home = Path(home).expanduser() if home is not None else config_manager.codex_home()
    config_manager.save_config(config, target_home)
    return {
        "ok": True,
        "message": f"{meta['label']} 已移除接入",
        "detail": f"已备份并移除 {len(changes)} 项；其他 Hook 与配置未改动。",
    }


def _register_mcp_target(target_id: str, home: Path | None = None) -> dict[str, Any]:
    """安全注册 AgentRelay 内置 MCP 服务器到指定宿主的配置文件（保留已有 MCP）。"""
    target = str(target_id or "").strip().lower()
    if target not in {"antigravity", "claude"}:
        raise ValueError("目前一键 MCP 接入支持 antigravity 或 claude")
    mcp = _optional_module("agentrelay_mcp")
    base = Path(home).expanduser() if home is not None else config_manager.codex_home()
    venv_py = base / "agentrelay-env" / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    script = base / "skills" / "agent-relay" / "scripts" / "agentrelay_mcp.py"
    entry = mcp.mcp_server_entry(
        python_path=venv_py if venv_py.is_file() else Path(sys.executable),
        script_path=script if script.is_file() else Path(mcp.__file__).resolve(),
    )
    if target == "antigravity":
        import os as _os
        ag_home = Path(_os.environ.get("ANTIGRAVITY_HOME", str(Path.home() / ".gemini" / "config"))).expanduser()
        cfg_path = ag_home / "mcp_config.json"
    else:
        cfg_path = Path.home() / ".claude.json"
    changed = mcp.register_mcp_config(cfg_path, entry)
    return {
        "ok": True,
        "changed": changed,
        "path": str(cfg_path),
        "message": f"已{'写入' if changed else '确认存在'} {target} 的 AgentRelay MCP 配置：{cfg_path}",
    }


def run_configurator(
    *, home: Path | None = None, opener=None, config_mode: str | None = None, wizard: bool = False
) -> None:
    """Serve the new console on a random loopback port until /api/close."""
    install = _install_module()
    if install is not None and hasattr(install, "ensure_web_environment"):
        install.ensure_web_environment()
    home = Path(home).expanduser() if home is not None else config_manager.codex_home()
    opener = opener or webbrowser.open
    stopped = threading.Event()
    embedded_mem: dict[str, Any] = {"server": None, "url": ""}
    embedded_lock = threading.Lock()

    def _ensure_embedded_memory() -> dict[str, Any]:
        from scripts import memory_skill_bridge

        st = memory_skill_bridge.get_skill_status()
        if not st.get("available"):
            return {"available": False, "embed_url": "", "status": st}
        with embedded_lock:
            if embedded_mem["server"] is None:
                srv, murl = memory_skill_bridge.start_embedded_memory_server()
                embedded_mem["server"] = srv
                embedded_mem["url"] = murl
            return {"available": bool(embedded_mem["url"]), "embed_url": embedded_mem["url"], "status": st}

    class Handler(BaseHTTPRequestHandler):
        server_version = "AgentRelayConfig/2"

        def log_message(self, *_args):
            return

        def _body(self) -> dict[str, Any]:
            try:
                length = max(0, min(int(self.headers.get("Content-Length") or 0), 1_000_000))
            except ValueError:
                length = 0
            raw = self.rfile.read(length).decode("utf-8", errors="replace")
            if not raw:
                return {}
            if "application/json" in (self.headers.get("Content-Type") or ""):
                value = json.loads(raw)
                return value if isinstance(value, dict) else {}
            return {key: item[0] for key, item in parse_qs(raw).items()}

        def _send(self, payload: Any, status: int = 200, content_type: str = "application/json; charset=utf-8") -> None:
            if isinstance(payload, str):
                body = payload.encode("utf-8")
            else:
                body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            parsed = urlsplit(self.path)
            try:
                if parsed.path == "/":
                    self._send(
                        _page(home, config_mode=config_mode, wizard=wizard),
                        content_type="text/html; charset=utf-8",
                    )
                elif parsed.path == "/api/config":
                    self._send({"config": public_config(home, config_mode=config_mode, wizard=wizard)})
                elif parsed.path == "/api/messages/peers":
                    agent_message_probe = _optional_module("agent_message_probe")
                    MessageBus = _optional_module("agent_message_bus").MessageBus

                    scope = parse_qs(parsed.query).get("scope", ["recent"])[0]
                    self._send({"agents": agent_message_probe.list_peers(MessageBus(), scope)})
                elif parsed.path == "/api/messages/probe":
                    agent_message_probe = _optional_module("agent_message_probe")
                    MessageBus = _optional_module("agent_message_bus").MessageBus

                    raw = parse_qs(parsed.query).get("ids", [""])[0]
                    ids = [value.strip() for value in raw.split(",") if value.strip()]
                    self._send(agent_message_probe.probe_status(MessageBus(), ids))
                elif parsed.path == "/api/environment":
                    self._send({"checks": self._environment_checks()})
                elif parsed.path == "/api/external-memory/status":
                    from scripts import memory_skill_bridge

                    self._send(memory_skill_bridge.get_skill_status())
                elif parsed.path == "/api/external-memory/embed":
                    self._send(_ensure_embedded_memory())
                else:
                    self._send({"error": "未找到"}, 404)
            except Exception as exc:
                self._send({"error": str(exc)}, 400)

        def _environment_checks(self) -> list[dict[str, Any]]:
            install = _install_module()
            config = config_manager.load_config(home)
            skill = home / "skills" / "agent-relay"
            venv = home / "agentrelay-env" / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
            terminal = str((config.get("commander") or {}).get("terminal_path") or "codex")
            if install is not None and hasattr(install, "commander_terminal_status"):
                terminal_ok, terminal_detail = install.commander_terminal_status(terminal)
            else:
                resolved = shutil.which(terminal) if not Path(terminal).is_absolute() else (
                    terminal if Path(terminal).is_file() else ""
                )
                terminal_ok, terminal_detail = bool(resolved), resolved or terminal
            checks = [
                {"name": "Python", "ok": sys.version_info >= (3, 10), "detail": sys.version.split()[0]},
                {"name": "配置存储", "ok": config_manager.config_path(home).is_file(), "detail": str(config_manager.config_path(home))},
                {"name": "AgentRelay 虚拟环境", "ok": venv.is_file(), "detail": str(venv)},
                {"name": "Skill 文件", "ok": (skill / "SKILL.md").is_file(), "detail": str(skill)},
                {"name": "Hook 配置", "ok": (home / "hooks.json").is_file(), "detail": str(home / "hooks.json")},
                {"name": "审查官终端", "ok": terminal_ok, "detail": terminal_detail},
            ]
            try:
                at = _optional_module("agent_targets")
                registry = at.agent_targets(home)
                for target_id in config.get("install_targets") or []:
                    meta = registry.get(str(target_id))
                    if not meta or meta["level"] == "skill-only":
                        continue
                    target_shim = Path(meta["skill_dir"]) / "scripts" / "agentrelay_hook_shim.py"
                    ok, detail = at.registered_in_config(str(target_id), meta, venv, target_shim)
                    checks.append({
                        "name": f"{meta['label']} Hook 注册",
                        "ok": ok,
                        "detail": detail,
                    })
            except Exception as exc:
                checks.append({
                    "name": "Hook 注册检查",
                    "ok": False,
                    "detail": f"检查未完成：{exc}",
                })
            return checks

        def do_POST(self) -> None:
            parsed = urlsplit(self.path)
            try:
                if parsed.path == "/api/close":
                    self._send({"ok": True, "closing": True})
                    threading.Thread(target=lambda: (time.sleep(0.15), stopped.set()), daemon=True).start()
                    return
                data = self._body()
                if parsed.path == "/api/config":
                    self._send({"config": public_config(home, config_mode=config_mode)})
                elif parsed.path == "/api/settings":
                    config = config_manager.load_config(home)
                    _settings(config, data)
                    config_manager.save_config(config, home)
                    self._send({"config": public_config(home, config_mode=config_mode)})
                elif parsed.path == "/api/providers":
                    config = config_manager.load_config(home)
                    _upsert_provider(config, str(data.get("kind") or ""), data.get("provider") or {})
                    config_manager.save_config(config, home)
                    self._send({"config": public_config(home, config_mode=config_mode)})
                elif parsed.path == "/api/providers/delete":
                    config = config_manager.load_config(home)
                    section = _provider_kind(str(data.get("kind") or ""))
                    provider_id = str(data.get("id") or "")
                    config[section] = [
                        item for item in config.get(section) or []
                        if not isinstance(item, dict) or item.get("id") != provider_id
                    ]
                    config_manager.save_config(config, home)
                    self._send({"config": public_config(home, config_mode=config_mode)})
                elif parsed.path == "/api/external-memory/action":
                    from scripts import memory_skill_bridge

                    action = str(data.get("action") or "").strip()
                    if action == "install":
                        targets = data.get("targets") if isinstance(data.get("targets"), list) else ["claude", "codex"]
                        res = memory_skill_bridge.install_external_skill(targets)
                    elif action == "open_web":
                        res = memory_skill_bridge.launch_external_web(detach=True)
                    elif action == "pause_write":
                        res = memory_skill_bridge.disable_external_write()
                    elif action == "remove":
                        res = memory_skill_bridge.remove_external_skill(
                            keep_read=bool(data.get("keep_read", True)),
                            purge_all=bool(data.get("purge_all", False)),
                        )
                    else:
                        raise ValueError(f"不支持的外装记忆操作：{action}")
                    res["status"] = memory_skill_bridge.get_skill_status()
                    self._send(res)
                elif parsed.path == "/api/agents/connect":
                    config = config_manager.load_config(home)
                    result = _connect_agent(config, str(data.get("id") or ""), home=home)
                    self._send({"result": result, "config": public_config(home, config_mode=config_mode)})
                elif parsed.path == "/api/agents/disconnect":
                    config = config_manager.load_config(home)
                    result = _disconnect_agent(config, str(data.get("id") or ""), home=home)
                    self._send({"result": result, "config": public_config(home, config_mode=config_mode, wizard=wizard)})
                elif parsed.path == "/api/mcp/register":
                    result = _register_mcp_target(str(data.get("target") or ""), home=home)
                    self._send({"result": result, "config": public_config(home, config_mode=config_mode, wizard=wizard)})
                elif parsed.path == "/api/voice/profile":
                    result = _save_voice_profile(data, home=home)
                    self._send({"result": result, "config": public_config(home, config_mode=config_mode, wizard=wizard)})
                elif parsed.path == "/api/voice/profile/undo":
                    result = _undo_voice_profile(home=home)
                    self._send({"result": result, "config": public_config(home, config_mode=config_mode, wizard=wizard)})
                elif parsed.path == "/api/voice/candidate":
                    result = _decide_voice_candidate(data, home=home)
                    self._send({"result": result, "config": public_config(home, config_mode=config_mode, wizard=wizard)})
                elif parsed.path == "/api/messages/probe":
                    agent_message_probe = _optional_module("agent_message_probe")
                    MessageBus = _optional_module("agent_message_bus").MessageBus

                    result = agent_message_probe.start_probe(
                        MessageBus(),
                        str(data.get("sender") or ""),
                        data.get("targets"),
                    )
                    self._send(result)
                elif parsed.path == "/api/test":
                    config = config_manager.load_config(home)
                    self._send(_run_provider_test(config, data))
                elif parsed.path == "/api/models":
                    endpoint = str(data.get("endpoint") or "")
                    if not _valid_url(endpoint):
                        raise ValueError("API 地址必须是 HTTP(S) 地址")
                    ok, models, message = _probe_models(endpoint, str(data.get("api_key") or ""))
                    self._send({"ok": ok, "models": models, "message": message})
                elif parsed.path == "/api/scan-local":
                    install = _install_module()
                    if install is not None and hasattr(install, "_scan_local_services"):
                        found = install._scan_local_services()
                    else:
                        found = []
                        for name, endpoint in (
                            ("Ollama", "http://127.0.0.1:11434/v1"),
                            ("LM Studio", "http://127.0.0.1:1234/v1"),
                            ("vLLM", "http://127.0.0.1:8000/v1"),
                        ):
                            ok, models, _message = _probe_models(endpoint)
                            if ok:
                                found.append(
                                    {"name": name, "endpoint": endpoint, "models": models}
                                )
                    self._send({"found": found})
                elif parsed.path == "/api/close-status":
                    self._send({"closing": stopped.is_set()})
                else:
                    self._send({"error": "未找到"}, 404)
            except Exception as exc:
                self._send({"error": str(exc)}, 400)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    url = f"http://{server.server_address[0]}:{server.server_address[1]}"
    print(f"新配置页：{url}")
    print("完成配置后可在页面点“完成并关闭”，或按 Ctrl+C。")
    opener(url)
    interrupted = False
    try:
        while not stopped.wait(0.2):
            server.handle_request()
    except KeyboardInterrupt:
        interrupted = True
    finally:
        if embedded_mem.get("server") is not None:
            try:
                embedded_mem["server"].shutdown()
                embedded_mem["server"].server_close()
            except Exception:
                pass
        server.server_close()
    if not interrupted:
        print("配置页已关闭，已保存的配置不受影响。")


if __name__ == "__main__":
    run_configurator()
