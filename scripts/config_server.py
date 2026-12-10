"""Local Web configurator shared by the installer and desktop launchers."""
from __future__ import annotations

import importlib
import json
import subprocess
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs

from scripts import config_manager


def _external_model_candidates(root: Path) -> list[dict]:
    """Read supported provider stores without returning any credential material."""
    import re
    import sqlite3
    from urllib.parse import quote

    candidates = []
    database = root / ".cc-switch" / "cc-switch.db"
    if database.is_file():
        connection = sqlite3.connect(
            f"file:{quote(str(database.resolve()))}?mode=ro", uri=True,
        )
        try:
            rows = connection.execute(
                "SELECT id,app_type,name,settings_config FROM providers "
                "WHERE app_type IN ('claude','codex')"
            )
            for provider_id, app_type, name, raw in rows:
                try:
                    settings = json.loads(raw)
                    if app_type == "claude":
                        env = settings.get("env") or {}
                        endpoint = env.get("ANTHROPIC_BASE_URL", "")
                        model = env.get("ANTHROPIC_MODEL") or settings.get("model", "")
                        fmt = "anthropic"
                    else:
                        text = str(settings.get("config") or "")
                        endpoint_match = re.search(r'^\s*base_url\s*=\s*["\']([^"\']+)', text, re.M)
                        model_match = re.search(r'^\s*model\s*=\s*["\']([^"\']+)', text, re.M)
                        endpoint = endpoint_match.group(1) if endpoint_match else ""
                        model = model_match.group(1) if model_match else ""
                        fmt = "responses" if 'wire_api = "responses"' in text else "chat"
                    if endpoint and model:
                        candidates.append({"id": f"cc-switch:{app_type}:{provider_id}", "source": "cc-switch", "name": name, "endpoint": endpoint, "model": model, "format": fmt})
                except (ValueError, TypeError, AttributeError):
                    continue
        finally:
            connection.close()
    path = root / ".config" / "magpie" / "providers.json"
    if path.is_file():
        try:
            values = json.loads(path.read_text(encoding="utf-8")).get("providers") or []
        except (OSError, ValueError):
            values = []
        for item in values:
            if not isinstance(item, dict):
                continue
            models = [str(value) for value in item.get("models") or [] if value]
            endpoint = str(item.get("chat") or item.get("responses") or "")
            if endpoint and models:
                candidates.append({"id": f"magpie:{item.get('id', '')}", "source": "Magpie", "name": item.get("name") or item.get("id"), "endpoint": endpoint, "model": models[0], "models": models, "format": "responses" if not item.get("chat") and item.get("responses") else "chat"})
    return candidates


def _external_provider(candidate_id: str, root: Path) -> dict:
    """Resolve the credential only when the user explicitly imports this item."""
    import re
    import sqlite3
    from urllib.parse import quote

    parts = candidate_id.split(":", 2)
    if candidate_id.startswith("magpie:"):
        path = root / ".config" / "magpie" / "providers.json"
        values = json.loads(path.read_text(encoding="utf-8")).get("providers") or []
        item = next((value for value in values if value.get("id") == parts[-1]), None)
        if item is None:
            raise ValueError("Magpie Provider 已变化，请重新发现")
        models = [str(value) for value in item.get("models") or [] if value]
        return {"id": "magpie-" + re.sub(r"[^a-z0-9-]", "-", parts[-1].lower()).strip("-"), "name": item.get("name") or parts[-1], "endpoint": item.get("chat") or item.get("responses") or "", "model": models[0] if models else "", "api_key": item.get("key") or "", "format": "responses" if not item.get("chat") and item.get("responses") else "chat"}
    if len(parts) != 3 or parts[0] != "cc-switch":
        raise ValueError("未知模型来源")
    database = root / ".cc-switch" / "cc-switch.db"
    connection = sqlite3.connect(f"file:{quote(str(database.resolve()))}?mode=ro", uri=True)
    try:
        row = connection.execute("SELECT name,settings_config FROM providers WHERE id=? AND app_type=?", (parts[2], parts[1])).fetchone()
    finally:
        connection.close()
    if row is None:
        raise ValueError("cc-switch Provider 已变化，请重新发现")
    name, raw = row
    settings = json.loads(raw)
    if parts[1] == "claude":
        env = settings.get("env") or {}
        return {"id": "cc-switch-" + re.sub(r"[^a-z0-9-]", "-", parts[2].lower()).strip("-"), "name": name, "endpoint": env.get("ANTHROPIC_BASE_URL", ""), "model": env.get("ANTHROPIC_MODEL") or settings.get("model", ""), "api_key": env.get("ANTHROPIC_AUTH_TOKEN") or env.get("ANTHROPIC_API_KEY") or "", "format": "anthropic"}
    auth = settings.get("auth") or {}
    text = str(settings.get("config") or "")
    endpoint = re.search(r'^\s*base_url\s*=\s*["\']([^"\']+)', text, re.M)
    model = re.search(r'^\s*model\s*=\s*["\']([^"\']+)', text, re.M)
    return {"id": "cc-switch-" + re.sub(r"[^a-z0-9-]", "-", parts[2].lower()).strip("-"), "name": name, "endpoint": endpoint.group(1) if endpoint else "", "model": model.group(1) if model else "", "api_key": auth.get("OPENAI_API_KEY") or "", "format": "responses" if 'wire_api = "responses"' in text else "chat"}


def _profile_path(home: Path) -> Path:
    return home / "skills" / "adaptive-voice" / "profiles" / "default.md"


def _public_profile(home: Path) -> dict:
    path = _profile_path(home)
    try:
        content = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        content = ""
    except OSError as exc:
        raise ValueError(f"无法读取画像：{exc}") from exc
    labels = [line.lstrip("# ").strip() for line in content.splitlines() if line.startswith("## ") and line.lstrip("# ").strip() not in {"用户画像", "表达偏好"}]
    return {"content": content, "tags": labels, "saved": any(line.startswith("## ") and line.lstrip("# ").strip() not in {"用户画像", "表达偏好"} for line in content.splitlines())}


def _save_profile(home: Path, data: dict, *, revise: bool = False) -> dict:
    if data.get("consent") is not True:
        raise ValueError("保存或更新画像前必须明确同意")
    fields = (("profession", "职业"), ("age", "年龄"), ("address", "称呼"), ("personality", "性格偏好"), ("style", "表达风格"), ("prompt", "额外提示词"))
    values = [(label, str(data.get(key) or "").strip()) for key, label in fields]
    if not any(value for _, value in values):
        raise ValueError("请填写至少一项明确的画像偏好")
    path = _profile_path(home)
    if revise and not path.is_file():
        raise ValueError("没有可更新的画像")
    previous = path.read_text(encoding="utf-8") if revise else ""
    content = "# 用户明确同意保存的表达画像\n\n本画像不用于推断能力、性格或敏感属性；只使用下面明确填写的内容。\n\n"
    content += "\n".join(f"## {label}\n{value}" for label, value in values if value) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name("default.md.tmp")
    temporary.write_text(content, encoding="utf-8")
    temporary.replace(path)
    return {"profile": _public_profile(home), "previous": previous}


def run_web_configurator(*, home=None, opener=None) -> None:
    """Run the loopback-only configurator without duplicating persistence logic."""
    home = Path(home).expanduser() if home is not None else config_manager.codex_home()
    opener = opener or webbrowser.open
    try:
        install = importlib.import_module("scripts.installer")
    except ImportError:
        install = importlib.import_module("installer")
    config = config_manager.load_config(home)
    def save_config(value, target_home):
        config_manager.save_config(value, target_home)
    target_skill = home / "skills" / "agent-relay"
    hooks_json = home / "hooks.json"
    venv_python = home / "agentrelay-env" / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    stopped = threading.Event()

    def adapter_flag(provider_id: str) -> str:
        # deepseek-web 有专属适配器；其余已保存登录的网站走通用兜底。
        return "deepseek" if provider_id == "deepseek-web" else "generic"

    def public_config() -> dict:
        from scripts import agent_targets as at
        from scripts import fusion_mode
        from scripts import skill_catalog
        result = json.loads(json.dumps(config, ensure_ascii=False))
        result["config_path"] = str(target_skill / "config" / "agentrelay-config.json.enc")
        result["fusion_state"] = fusion_mode.fusion_state(
            config=config,
            home=home,
        )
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
        result["unsupported_agents"] = list(at.UNSUPPORTED_AGENTS)
        try:
            result["executables"] = install.detected_executables()
        except (OSError, ValueError, TypeError):
            result["executables"] = []
        result["notifications"] = {"enabled": False, **(config.get("notifications") or {})}
        from scripts import voice_mode
        result["voice"] = voice_mode.normalize_config(config.get("voice"))
        result["voice_profile"] = _public_profile(home)
        result["install_targets"] = config.get("install_targets") if config.get("install_targets") is not None else []
        try:
            from scripts import agent_message_probe
            from scripts.agent_message_bus import MessageBus
            result["message_agents"] = agent_message_probe.list_peers(MessageBus())
            result["message_agents_error"] = ""
        except Exception as exc:
            result["message_agents"] = []
            result["message_agents_error"] = str(exc)
        catalog = install.load_install_skill_catalog(list(registry))
        result["skill_catalog"] = skill_catalog.public_catalog(catalog)
        stored_skills = config.get("install_skills")
        if stored_skills is None:
            result["install_skills"] = skill_catalog.default_skill_ids(catalog)
        else:
            if isinstance(stored_skills, str):
                stored_skills = [stored_skills]
            if not isinstance(stored_skills, list):
                raise ValueError("install_skills 必须是 Skill ID 数组")
            result["install_skills"] = skill_catalog.reconcile_skill_ids(
                catalog, stored_skills
            )
        for item in result.get("web_providers", []):
            if isinstance(item, dict) and item.get("id"):
                item["adapter"] = adapter_flag(str(item["id"]))
        for item in result.get("api_providers", []):
            if isinstance(item, dict):
                item["api_key_configured"] = bool(item.get("api_key"))
                item.pop("api_key", None)
        return result

    def provider_kind(kind: str) -> str:
        if kind not in {"web", "local", "api"}:
            raise ValueError("Provider 类型必须是 web、local 或 api")
        return f"{kind}_providers"

    def upsert_provider(kind: str, value: dict) -> dict:
        from scripts.config_manager import normalize_provider_limits

        section = provider_kind(kind)
        provider_id = str(value.get("id", "")).strip().lower()
        if not install._valid_provider_id(provider_id):
            raise ValueError("别名只能使用小写字母、数字和短横线")
        if kind == "web":
            url = str(value.get("base_url") or value.get("url") or "").strip()
            if not install._valid_url(url):
                raise ValueError("网页地址必须是 HTTP(S) 地址")
            conversation = value.get("conversation") if isinstance(value.get("conversation"), dict) else {}
            old = next((x for x in config.get(section, []) if isinstance(x, dict) and x.get("id") == provider_id), {})
            value = {"id": provider_id, "name": str(value.get("name") or provider_id),
                     "url": url, "base_url": url, "enabled": bool(value.get("enabled", True)),
                     "adapter": "deepseek" if provider_id == "deepseek-web" else "generic",
                     # 表单保存不带 state_file；必须保留旧值，否则登录状态指针会被清空
                     "state_file": str(value.get("state_file") or old.get("state_file") or ""),
                     "max_concurrency": value.get("max_concurrency", old.get("max_concurrency")),
                     "queue_timeout": value.get("queue_timeout", old.get("queue_timeout")),
                     "lease_ttl": value.get("lease_ttl", old.get("lease_ttl")),
                     "conversation": conversation}
        elif kind == "local":
            endpoint = str(value.get("endpoint", "")).strip()
            if not install._valid_url(endpoint) or not value.get("model"):
                raise ValueError("本地接口地址和模型名称不能为空")
            old = next((x for x in config.get(section, []) if isinstance(x, dict) and x.get("id") == provider_id), {})
            value = {"id": provider_id, "name": str(value.get("name") or provider_id), "endpoint": endpoint,
                     "model": str(value["model"]), "enabled": bool(value.get("enabled", True)),
                     # 配置页面不回显运行时探测结果；编辑文字配置时保留识图能力。
                     "vision": bool(value.get("vision", old.get("vision", False))),
                     "max_concurrency": value.get("max_concurrency", old.get("max_concurrency")),
                     "queue_timeout": value.get("queue_timeout", old.get("queue_timeout")),
                     "lease_ttl": value.get("lease_ttl", old.get("lease_ttl"))}
        else:
            endpoint = str(value.get("endpoint", "")).strip()
            if not install._valid_url(endpoint) or not value.get("model"):
                raise ValueError("API 地址和模型名称不能为空")
            old = next((x for x in config.get(section, []) if isinstance(x, dict) and x.get("id") == provider_id), {})
            api_key = str(value.get("api_key") or old.get("api_key") or "")
            fmt = str(value.get("format") or "chat")
            if fmt not in ("chat", "responses", "anthropic"):
                fmt = "chat"
            value = {"id": provider_id, "name": str(value.get("name") or provider_id), "endpoint": endpoint,
                     "model": str(value["model"]), "api_key": api_key, "request_type": str(value.get("request_type", "openai-compatible")),
                     "format": fmt,
                     "vision": bool(value.get("vision", old.get("vision", False))),
                     "enabled": bool(value.get("enabled", True)), "timeout": max(5, min(600, int(value.get("timeout", 60)))),
                     "max_concurrency": value.get("max_concurrency", old.get("max_concurrency")),
                     "queue_timeout": value.get("queue_timeout", old.get("queue_timeout")),
                     "lease_ttl": value.get("lease_ttl", old.get("lease_ttl"))}
        value = normalize_provider_limits(value, kind)
        entries = config.setdefault(section, [])
        entries[:] = [item for item in entries if not isinstance(item, dict) or item.get("id") != provider_id]
        entries.append(value)
        save_config(config, home)
        return value

    def remove_provider(kind: str, provider_id: str) -> None:
        section = provider_kind(kind)
        removed = [item for item in config.get(section, []) if isinstance(item, dict) and item.get("id") == provider_id]
        config[section] = [item for item in config.get(section, []) if not isinstance(item, dict) or item.get("id") != provider_id]
        if config.get("default_provider") == provider_id:
            config["default_provider"] = next((item.get("id") for item in config.get("web_providers", []) if isinstance(item, dict) and item.get("enabled", True)), "")
        save_config(config, home)
        # 手动删除条目时，它的登录状态文件和会话绑定也必须从磁盘消失
        if kind == "web":
            for item in removed:
                state_file = str(item.get("state_file") or "")
                if not state_file:
                    continue
                try:
                    path = Path(state_file).expanduser()
                    config_dir = (target_skill / "config").resolve()
                    if path.resolve().is_relative_to(config_dir) and path.exists():
                        path.unlink()
                except OSError:
                    pass
            try:
                bindings_path = target_skill / "agent_relay_session_bindings.json"
                if bindings_path.is_file():
                    data = json.loads(bindings_path.read_text(encoding="utf-8"))
                    providers_data = data.get("providers")
                    if isinstance(providers_data, dict):
                        dropped = providers_data.pop(provider_id, None)
                        dropped = providers_data.pop(provider_id.removesuffix("-web"), None) or dropped
                        if dropped is not None:
                            bindings_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            except (OSError, json.JSONDecodeError):
                pass

    def html_page() -> str:
        try:
            from scripts.config_web import build_config_page
        except ImportError as exc:
            raise RuntimeError(f"无法加载网页配置中心：{exc}") from exc
        return build_config_page(public_config())

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            return
        def _body(self):
            length = min(int(self.headers.get("Content-Length", "0")), 1_000_000)
            raw = self.rfile.read(length).decode("utf-8")
            if self.headers.get("Content-Type", "").startswith("application/json"):
                return json.loads(raw or "{}")
            return {key: item[0] for key, item in parse_qs(raw).items()}
        def _send(self, payload, status=200, content_type="application/json; charset=utf-8"):
            body = payload.encode("utf-8") if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status);self.send_header("Content-Type",content_type);self.send_header("Content-Length",str(len(body)));self.end_headers();self.wfile.write(body)
        def do_GET(self):
            from urllib.parse import parse_qs as parse_query, urlsplit
            parsed = urlsplit(self.path)
            if parsed.path == "/api/config": self._send({"config":public_config()});return
            if parsed.path == "/api/model-import/discover":
                self._send({"candidates": _external_model_candidates(Path.home())});return
            if parsed.path == "/api/voice-profile":
                self._send({"profile": _public_profile(home)});return
            if parsed.path == "/api/messages/peers":
                from scripts import agent_message_probe
                from scripts.agent_message_bus import MessageBus
                scope = parse_query(parsed.query).get("scope", ["recent"])[0]
                self._send({"agents": agent_message_probe.list_peers(MessageBus(), scope)});return
            if parsed.path == "/api/messages/probe":
                from scripts import agent_message_probe
                from scripts.agent_message_bus import MessageBus
                raw_ids = parse_query(parsed.query).get("ids", [""])[0]
                ids = [value.strip() for value in raw_ids.split(",") if value.strip()]
                self._send(agent_message_probe.probe_status(MessageBus(), ids));return
            if parsed.path == "/api/login-status":
                provider_id = parse_query(parsed.query).get("id", [""])[0]
                item = next((x for x in config.get("web_providers", []) if isinstance(x, dict) and x.get("id") == provider_id), {})
                self._send({"saved": bool(item.get("state_file") and Path(item["state_file"]).is_file())});return
            if parsed.path == "/": self._send(html_page(),content_type="text/html; charset=utf-8");return
            self._send({"error":"未找到"},404)
        def do_DELETE(self):
            try:
                from urllib.parse import parse_qs as parse_query, urlsplit
                query=parse_query(urlsplit(self.path).query);remove_provider(query.get("kind",[""])[0],query.get("id",[""])[0]);self._send({"config":public_config()})
            except Exception as exc:self._send({"error":str(exc)},400)
        def do_POST(self):
            try:
                if self.path == "/api/close": stopped.set();self._send({"ok":True});return
                data=self._body()
                if self.path == "/api/model-import":
                    candidate_id = str(data.get("id") or "")
                    provider = _external_provider(candidate_id, Path.home())
                    if not provider["id"] or not provider["api_key"]:
                        raise ValueError("来源缺少可用别名或密钥，未导入")
                    upsert_provider("api", provider)
                    self._send({"config": public_config()});return
                if self.path == "/api/voice-profile/save":
                    _save_profile(home, data)
                    self._send({"config": public_config()});return
                if self.path == "/api/voice-profile/revise":
                    if not isinstance(data.get("base_content"), str):
                        raise ValueError("更新画像必须基于当前已审查的内容")
                    if data["base_content"] != _public_profile(home)["content"]:
                        raise ValueError("画像已被其他操作修改，请重新审查后再保存")
                    _save_profile(home, data, revise=True)
                    self._send({"config": public_config()});return
                if self.path == "/api/voice-profile/restore":
                    if data.get("consent") is not True or not isinstance(data.get("content"), str):
                        raise ValueError("撤销需要明确同意和上一份已审查画像")
                    path = _profile_path(home)
                    path.parent.mkdir(parents=True, exist_ok=True)
                    temporary = path.with_name("default.md.tmp")
                    temporary.write_text(data["content"], encoding="utf-8")
                    temporary.replace(path)
                    self._send({"config": public_config()});return
                if self.path == "/api/messages/probe":
                    from scripts import agent_message_probe
                    from scripts.agent_message_bus import MessageBus
                    self._send(agent_message_probe.start_probe(
                        MessageBus(), str(data.get("sender") or ""), data.get("targets")
                    ));return
                if self.path == "/api/environment":
                    configured_path = str((config.get("commander") or {}).get("terminal_path") or "").strip()
                    terminal_ok, terminal_detail = install.commander_terminal_status(configured_path)
                    checks = [
                        {"name": "Python", "ok": sys.version_info >= (3, 10), "detail": sys.version.split()[0], "reason": "需要 Python 3.10 或更高版本"},
                        {"name": "Codex CLI", "ok": terminal_ok, "detail": terminal_detail if terminal_ok else configured_path or "PATH 中未找到", "reason": "Commander 需要它启动隔离子 Agent；路径不存在时无法开启 Commander"},
                        {"name": "AgentRelay 虚拟环境", "ok": venv_python.is_file(), "detail": str(venv_python), "reason": "网页配置和 Playwright 使用独立环境"},
                        {"name": "Skill 文件", "ok": (target_skill / "SKILL.md").is_file(), "detail": str(target_skill), "reason": "缺少它时 Agent 不会加载工作流"},
                        {"name": "Hook 配置", "ok": hooks_json.is_file(), "detail": str(hooks_json), "reason": "缺少它时重试、计时和提醒不会运行"},
                    ]
                    try:
                        from scripts import agent_targets as at
                        registry = at.agent_targets(home)
                        for target_id in config.get("install_targets") or []:
                            meta = registry.get(str(target_id))
                            if not meta or meta["level"] == "skill-only":
                                continue
                            target_shim = Path(meta["skill_dir"]) / "scripts" / "agentrelay_hook_shim.py"
                            ok, detail = at.registered_in_config(str(target_id), meta, venv_python, target_shim)
                            checks.append({
                                "name": f"{meta['label']} Hook 注册",
                                "ok": ok,
                                "detail": detail,
                                "reason": "未注册时该 Agent 不会收到计时和候选提醒",
                            })
                    except Exception as exc:
                        # An empty check list would read as "all clear" when the
                        # probe itself broke, so report the failure instead.
                        checks.append({
                            "name": "Hook 注册检查",
                            "ok": False,
                            "detail": f"检查未完成：{exc}",
                            "reason": "检查脚本本身失败，不能据此判断注册状态",
                        })
                    self._send({"checks": checks});return
                if self.path == "/api/initialize":
                    install.install_files();install.merge_hooks_json();self._send({"message":"基础 Skill、Hook 和脚本已重新安装"});return
                if self.path == "/api/targets":
                    ids=data.get("targets")
                    if not isinstance(ids,list): raise ValueError("targets 必须是 Agent ID 数组")
                    from scripts import agent_targets as at
                    from scripts import skill_catalog
                    registry=at.agent_targets()
                    invalid=[x for x in ids if not isinstance(x,str) or x not in registry]
                    if invalid: raise ValueError("未知目标："+", ".join(map(str,invalid)))
                    ids=[str(x) for x in ids]
                    catalog=install.load_install_skill_catalog(ids or ["codex"])
                    raw_skills=data.get("skills", config.get("install_skills"))
                    if raw_skills is None:
                        skill_ids=skill_catalog.default_skill_ids(catalog)
                    else:
                        if not isinstance(raw_skills,list):
                            raise ValueError("skills 必须是 Skill ID 数组")
                        skill_ids=skill_catalog.normalize_skill_ids(catalog,raw_skills)
                    results,errors=install.apply_target_selection(
                        ids,skill_ids,
                        **({"voice_source":install.adaptive_voice_source()} if install.adaptive_voice_source() else {}),
                    )
                    config["install_targets"]=ids
                    config["install_skills"]=skill_ids
                    save_config(config,home)
                    self._send({"results":results,"errors":errors,"config":public_config()});return
                if self.path == "/api/scan-local": self._send({"found":install._scan_local_services()});return
                if self.path == "/api/pick-executable":
                    self._send(install.pick_executable(str(data.get("initial") or "")));return
                if self.path == "/api/models":
                    endpoint=str(data.get("endpoint") or "").strip()
                    if not install._valid_url(endpoint):
                        raise ValueError("API 地址必须是 HTTP(S) 地址")
                    ok,models,message=install._probe_models(endpoint,str(data.get("api_key") or ""))
                    self._send({
                        "ok": ok,
                        "models": models,
                        "message": (
                            f"获取到 {len(models)} 个模型" if ok and models
                            else "接口连通但没有返回模型列表，请手动填写模型名称"
                            if ok else f"{message}；请检查地址和密钥格式"
                        ),
                    });return
                if self.path == "/api/messages/send":
                    from scripts.agent_message_bus import MessageBus, MessageBusError
                    from scripts.agent_message_probe import list_peers
                    bus=MessageBus()
                    sender=str(data.get("sender") or "").strip()
                    targets=data.get("targets")
                    if not isinstance(targets,list) or not 1<=len(targets)<=8:
                        raise ValueError("接收会话必须是 1–8 个地址")
                    body=str(data.get("body") or "").strip()
                    if not body:
                        raise ValueError("要对方做什么不能为空")
                    review_action=str(data.get("review_action") or "new")
                    review_reason=str(data.get("review_reason") or "").strip()
                    if not review_reason:
                        raise ValueError("必须填写这次指派的原因")
                    live={peer["address"] for peer in list_peers(bus, "live")}
                    sent=[];failed=[];skipped=[]
                    related_task_id=str(data.get("related_task_id") or "").strip()
                    if review_action not in {"new", "follow_up", "skip"}:
                        raise ValueError("review_action 必须是 new、follow_up 或 skip")
                    if review_action == "follow_up" and not related_task_id:
                        raise ValueError("延续任务必须填写关联任务 ID")
                    for target in targets:
                        address=str(target).strip()
                        if address not in live:
                            failed.append({"to":address,"error":"该会话当前不在线"})
                            continue
                        try:
                            message=bus.send(
                                sender=sender,
                                recipient=address,
                                body=body,
                                kind="task",
                                delivery="safe_boundary",
                                context_mode="current",
                                review_action=review_action,
                                review_reason=review_reason,
                                related_task_id=related_task_id or None,
                                ttl=3600,
                                max_hops=4,
                            )
                        except MessageBusError as exc:
                            failed.append({"to":address,"error":str(exc)})
                            continue
                        if message.get("status") == "skipped":
                            skipped.append({"to":address,"task_id":message.get("task_id","")})
                        else:
                            sent.append({"to":address,"message_id":message["message_id"],"task_id":message["task_id"]})
                    self._send({"sent":sent,"failed":failed,"skipped":skipped});return
                if self.path == "/api/settings":
                    voice_incoming=data.get("voice",{})
                    if isinstance(voice_incoming,dict) and "mode" in voice_incoming:
                        from scripts import voice_mode
                        config["voice"]={"mode":voice_mode.normalize_mode(voice_incoming.get("mode"),strict=True)}
                    notifications_incoming=data.get("notifications",{})
                    if isinstance(notifications_incoming,dict):
                        notifications = config.setdefault("notifications", {})
                        for key in ("enabled", "review_enabled"):
                            if key in notifications_incoming:
                                notifications[key] = bool(notifications_incoming[key])
                    web_assist_incoming=data.get("web_assist",{})
                    if isinstance(web_assist_incoming,dict) and "enabled" in web_assist_incoming:
                        config["web_assist"]={
                            "enabled":bool(web_assist_incoming.get("enabled")),
                        }
                    fusion_incoming=data.get("fusion",{})
                    if isinstance(fusion_incoming,dict):
                        from scripts import fusion_mode
                        changes={}
                        if "enabled" in fusion_incoming:
                            changes["enabled"]=bool(fusion_incoming.get("enabled"))
                        if "provider_id" in fusion_incoming:
                            changes["provider_id"]=str(fusion_incoming.get("provider_id") or "").strip()
                        if "tool_mode" in fusion_incoming:
                            changes["tool_mode"]=str(fusion_incoming.get("tool_mode") or "readonly").strip().lower()
                        config["fusion"]=fusion_mode.validated_fusion_config(
                            config,
                            changes,
                            confirm_coding=bool(fusion_incoming.get("confirm_coding")),
                        )
                    incoming=data.get("commander",{})
                    if isinstance(incoming,dict):
                        enabled=bool(incoming.get("enabled",False))
                        terminal_path=str(incoming.get("terminal_path") or incoming.get("terminal") or "codex").strip() or "codex"
                        config.setdefault("commander",{}).update({"enabled":enabled,"manual_disabled":not enabled,"terminal":terminal_path,"terminal_path":terminal_path,"max_agents":max(1,min(5,int(incoming.get("max_agents",5))))})
                    router_incoming=data.get("api_router",{})
                    if isinstance(router_incoming,dict) and router_incoming.get("port"):
                        config["api_router"]={"port":max(1024,min(65535,int(router_incoming["port"])))}
                    save_config(config,home);self._send({"config":public_config()});return
                if self.path == "/api/providers":
                    upsert_provider(str(data.get("kind")),data.get("provider") or {})
                    self._send({"config":public_config()});return
                if self.path == "/api/providers/action":
                    kind=str(data.get("kind"));section=provider_kind(kind);item=next(x for x in config.get(section,[]) if isinstance(x,dict) and x.get("id")==data.get("id"));action=data.get("action")
                    if action == "toggle": item["enabled"]=not bool(item.get("enabled",True))
                    elif action == "default" and kind == "web": config["default_provider"]=item["id"]
                    else: raise ValueError("不支持的操作")
                    save_config(config,home);self._send({"config":public_config()});return
                if self.path == "/api/test":
                    kind=str(data.get("kind"));item=data
                    if data.get("id"): item=next(x for x in config.get(provider_kind(kind),[]) if isinstance(x,dict) and x.get("id")==data.get("id"))
                    if kind == "web":
                        self._send({"message":install.test_web_provider(item)});return
                    if kind == "api":
                        self._send({"message":install.test_api_provider(item)});return
                    ok,models,msg=install._probe_models(item.get("endpoint",""),item.get("api_key","") if kind=="api" else "");self._send({"ok":ok,"models":models,"message":msg});return
                if self.path == "/api/login":
                    p=data.get("provider") or {};provider_id=str(p.get("id","")).strip().lower();url=str(p.get("base_url") or "").strip()
                    if not install._valid_provider_id(provider_id) or not install._valid_url(url): raise ValueError("Provider 别名或网址无效")
                    state_target=target_skill/"config"/f"{provider_id}.storage-state.json";entry={**p,"id":provider_id,"base_url":url,"url":url,"state_file":str(state_target.with_suffix(state_target.suffix+".enc")),"enabled":True};upsert_provider("web",entry)
                    command=[
                        str(venv_python),
                        *install.PYTHON_UTF8_ARGS,
                        str(target_skill/"scripts"/"agent_relay_login.py"),
                        "--provider",
                        provider_id.removesuffix("-web"),
                        "--url",
                        url,
                        "--state-file",
                        str(state_target),
                        "--save-on-close",
                    ]
                    subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    self._send({"config":public_config(),"message":"网页登录窗口已打开；登录完成后关闭对话标签页即可自动保存"});return
                self._send({"error":"未找到"},404)
            except Exception as exc:self._send({"error":str(exc)},400)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    url = f"http://{server.server_address[0]}:{server.server_address[1]}"
    print(f"正在打开本地配置页：{url}")
    print("配置页运行中；在页面点击“完成并关闭”或按 Ctrl+C 结束。")
    opener(url)
    interrupted = False
    try:
        while not stopped.wait(0.2):
            server.handle_request()
    except KeyboardInterrupt:
        interrupted = True
        print("\n已结束：本地服务已关闭，已保存的配置不受影响。")
    finally:
        server.server_close()
    if not interrupted:
        print("网页配置已完成，本地服务已关闭。")

