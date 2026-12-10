import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock


PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from scripts import new_config_web  # noqa: E402


class InstallManifestTests(unittest.TestCase):
    def test_new_console_is_installed_with_the_shared_runtime(self):
        from scripts import installer as install

        for name in ("new_config_server.py", "new_config_web.py"):
            self.assertIn(name, install.SCRIPT_FILES)
            self.assertTrue((PROJECT_ROOT / "scripts" / name).is_file())

    def test_installed_console_does_not_require_the_source_tree(self):
        from scripts import new_config_server

        with mock.patch.object(new_config_server, "_install_module", return_value=None):
            self.assertTrue(new_config_server._valid_provider_id("api-one"))
            self.assertTrue(new_config_server._valid_url("https://example.test/v1"))
            with mock.patch.object(
                new_config_server,
                "_probe_models",
                return_value=(True, ["m"], "ok"),
            ):
                result = new_config_server._run_api_test(
                    {},
                    {
                        "mode": "chat",
                        "id": "api-one",
                        "endpoint": "https://example.test/v1",
                        "model": "m",
                    },
                )
        self.assertTrue(result["ok"])

    def test_installed_installer_runs_without_the_source_package(self):
        source = PROJECT_ROOT / "scripts" / "installer.py"
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "installer.py"
            shutil.copy2(source, target)
            for name in (
                "config_manager.py",
                "agent_targets.py",
                "skill_catalog.py",
                "stdio_encoding.py",
            ):
                shutil.copy2(PROJECT_ROOT / "scripts" / name, Path(tmp) / name)
            completed = subprocess.run(
                [sys.executable, "-c", "import installer; print(installer.PROJECT_ROOT)"],
                cwd=tmp,
                text=True,
                capture_output=True,
                check=False,
            )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertTrue(completed.stdout.strip())

    def test_installed_server_can_import_sibling_scripts_directly(self):
        source = PROJECT_ROOT / "scripts" / "new_config_server.py"
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "new_config_server.py"
            shutil.copy2(source, target)
            shutil.copy2(PROJECT_ROOT / "scripts" / "config_manager.py", Path(tmp) / "config_manager.py")
            completed = subprocess.run(
                [sys.executable, "-c", "import new_config_server; print(new_config_server._valid_url('https://example.test'))"],
                cwd=tmp,
                text=True,
                capture_output=True,
                check=False,
            )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIn("True", completed.stdout)


def sample_config():
    return {
        "fusion": {
            "enabled": True,
            "provider_id": "",
            "tool_mode": "readonly",
            "max_steps": 8,
        },
        "fusion_state": {
            "delegable": False,
            "reason": "FUSION_PROVIDER_NOT_CONFIGURED",
        },
        "commander": {
            "enabled": False,
            "terminal_path": "codex",
            "max_agents": 5,
        },
        "api_providers": [
            {
                "id": "api-one",
                "name": "API One",
                "endpoint": "https://example.test/v1",
                "model": "model-a",
                "enabled": True,
            }
        ],
        "local_providers": [],
        "web_providers": [],
        "message_agents": [
            {
                "address": "codex:abc",
                "host": "codex",
                "name": "Codex",
                "workspace": "/tmp/project",
                "state": "idle",
                "live": True,
                "age_seconds": 12,
            }
        ],
        "evidence": {
            "fusion": {"count": 2, "recent": [{"event": "assist.invoke.end", "status": "success"}]},
            "commander": {"count": 0, "recent": []},
        },
    }


class PageTests(unittest.TestCase):
    def test_page_renders_navigation_and_key_controls(self):
        page = new_config_web.render(sample_config())
        self.assertIn("<html", page)
        self.assertIn('data-goto="overview"', page)
        self.assertIn('data-goto="agents"', page)
        self.assertIn('data-goto="models"', page)
        self.assertIn('data-goto="fusion"', page)
        self.assertIn('data-goto="commander"', page)
        self.assertIn('data-goto="sessions"', page)
        self.assertIn('id="fusion-enabled"', page)
        self.assertIn('id="commander-enabled"', page)
        self.assertIn('id="probe-button"', page)
        self.assertIn('id="close-button"', page)
        self.assertIn('id="provider-modal"', page)
        self.assertIn('id="agent-list"', page)

    def test_no_template_markers_remain(self):
        page = new_config_web.render(sample_config())
        for marker in ("__SNAPSHOT__", "__NAV__", "__PEER_ROWS__", "__API_ROWS__"):
            self.assertNotIn(marker, page)

    def test_agent_page_can_connect_and_disconnect_from_the_ui(self):
        page = new_config_web.render(sample_config())
        self.assertIn("/api/agents/", page)
        self.assertIn('action==="disconnect"', page)
        self.assertIn("async function changeAgent(", page)
        self.assertIn('data-agent-action="connect"', page)
        self.assertIn('data-agent-action="disconnect"', page)
        self.assertNotIn("本页只读展示", page)

    def test_snapshot_is_script_safe_and_escaped(self):
        config = sample_config()
        config["api_providers"][0]["name"] = "</script><script>alert(1)</script>"
        page = new_config_web.render(config)
        self.assertNotIn("</script><script>alert(1)</script>", page)
        self.assertIn("<\\/script>", page)

    def test_online_sessions_are_visible_by_default(self):
        page = new_config_web.render(sample_config())
        self.assertIn("Codex", page)
        self.assertIn('id="peer-rows"', page)
        self.assertIn("refreshPeers(\"recent\")", page)
        self.assertIn("startCountdown()", page)
        self.assertIn("setInterval", page)

    def test_probe_only_claims_connected_after_a_reply(self):
        page = new_config_web.render(sample_config())
        self.assertIn("function renderProbe(data)", page)
        self.assertIn('tag.textContent="等待回复"', page)
        self.assertIn("if(connected){tag.className=\"tag green\";tag.textContent=\"已连通\"}", page)
        self.assertIn("pollProbe(ids", page)
        self.assertIn("投递不等于连通", page)

    def test_recent_evidence_is_rendered_as_text(self):
        page = new_config_web.render(sample_config())
        self.assertIn("assist.invoke.end", page)
        self.assertIn("commander", page)
        self.assertIn('id="fusion-evidence"', page)
        self.assertIn('id="commander-check"', page)

    def test_initial_refresh_does_not_show_a_toast(self):
        page = new_config_web.render(sample_config())
        self.assertIn("refreshConfig(false)", page)
        self.assertIn("async function refreshConfig(notify=true)", page)

    def test_every_select_uses_the_custom_dropdown(self):
        page = new_config_web.render(sample_config())
        import re

        ids = re.findall(r'<select id="([^"]+)"', page)
        self.assertTrue(ids)
        for select_id in ids:
            self.assertIn(f'data-select-for="{select_id}"', page)
        self.assertIn("function setupSelects(", page)
        self.assertIn('trigger.className="select-trigger"', page)
        self.assertIn('menu.className="select-menu"', page)
        self.assertIn("select-option", page)

    def test_custom_dropdown_stays_in_sync_after_render(self):
        page = new_config_web.render(sample_config())
        self.assertIn("function syncSelects(", page)
        self.assertIn("renderModelsOverview();syncSelects();", page)
        self.assertIn("syncSelects();const fs=", page)

    def test_layout_has_readable_vertical_rhythm(self):
        page = new_config_web.render(sample_config())
        self.assertIn("Layout polish", page)
        self.assertIn("padding:34px 40px 112px", page)
        self.assertIn(".preview-box{min-width:0", page)

    def test_first_run_page_has_clear_initialization_state(self):
        config = sample_config()
        config.update({"config_mode": "first_run", "config_saved": False})
        page = new_config_web.render(config)
        self.assertIn('id="mode-bar"', page)
        self.assertIn("首次初始化", page)
        self.assertIn("保存后才会写入本机", page)
        self.assertIn("function renderMode()", page)

    def test_existing_config_page_shows_saved_commander_and_fusion(self):
        config = sample_config()
        config.update({"config_mode": "existing", "config_saved": True})
        config["commander"].update(
            {"enabled": True, "terminal_path": "claude", "max_agents": 3}
        )
        config["fusion"].update(
            {"enabled": True, "provider_id": "api:one", "tool_mode": "coding"}
        )
        page = new_config_web.render(config)
        self.assertIn("现有配置 · 正在修改", page)
        self.assertIn("不会重置审查官或 Fusion", page)
        self.assertIn("审查官：开启 · 终端 claude · 最多 3 个子 Agent", page)
        self.assertIn("Fusion：启用 · Provider api:one · 可修改", page)

    def test_evidence_reads_workspace_and_installed_runtime_locations(self):
        from scripts import new_config_server

        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            workspace = Path(tmp) / "workspace"
            workspace.mkdir()
            target = workspace / ".agentrelay" / "commander" / "commander-events.jsonl"
            target.parent.mkdir(parents=True)
            target.write_text(
                json.dumps({"type": "TASK_STARTED", "task_id": "t1", "message": "real"}) + "\n",
                encoding="utf-8",
            )
            with mock.patch("scripts.new_config_server.Path.cwd", return_value=workspace):
                evidence = new_config_server._activity_evidence({}, home)
        self.assertEqual(evidence["commander"]["count"], 1)
        self.assertEqual(evidence["commander"]["trace_path"], str(target))

    def test_api_test_uses_current_form_values(self):
        page = new_config_web.render(sample_config())
        self.assertIn("/api/test", page)
        self.assertIn("endpoint:$(\"#test-endpoint\").value.trim()", page)
        self.assertIn("api_key:$(\"#test-key\").value.trim()", page)
        self.assertIn("留空时由服务端读取已保存密钥", page)
        self.assertNotIn("kimi-2-7-code-boss", page)
        self.assertNotIn("https://cch.qcode.top:8443/v1", page)

    def test_rendered_dom_has_unique_ids_and_typed_buttons(self):
        from html.parser import HTMLParser

        class Inspector(HTMLParser):
            def __init__(self):
                super().__init__()
                self.ids = []
                self.untyped_buttons = []

            def handle_starttag(self, tag, attrs):
                values = dict(attrs)
                if "id" in values:
                    self.ids.append(values["id"])
                if tag == "button" and "type" not in values:
                    self.untyped_buttons.append(self.get_starttag_text())

        page = new_config_web.render(sample_config())
        inspector = Inspector()
        inspector.feed(page)
        duplicates = sorted({value for value in inspector.ids if inspector.ids.count(value) > 1})
        self.assertEqual(duplicates, [])
        self.assertEqual(inspector.untyped_buttons, [])

    def test_close_flow_has_terminal_state(self):
        page = new_config_web.render(sample_config())
        self.assertIn("/api/close", page)
        self.assertIn('id="close-overlay"', page)
        self.assertIn('id="view-closed"', page)
        self.assertIn("配置服务已安全关闭", page)

    def test_discard_restores_last_saved_snapshot(self):
        page = new_config_web.render(sample_config())
        self.assertIn("let savedState=INITIAL.config", page)
        self.assertIn("state=savedState", page)
        self.assertIn("savedState=data.config", page)

    @unittest.skipUnless(shutil.which("node"), "node is required to validate embedded JavaScript")
    def test_embedded_javascript_parses(self):
        page = new_config_web.render(sample_config())
        script = page.split("<script>", 1)[1].split("</script>", 1)[0]
        completed = subprocess.run(
            ["node", "--check"],
            input=script,
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)


class ServerHelperTests(unittest.TestCase):
    def test_connect_agent_redirects_through_installer(self):
        from scripts import new_config_server

        fake_install = mock.MagicMock()
        fake_install.apply_agent_targets.return_value = ({}, {})
        config = {"install_targets": []}
        with mock.patch.object(new_config_server, "_install_module", return_value=fake_install):
            with mock.patch.object(
                new_config_server.config_manager, "save_config"
            ) as save:
                result = new_config_server._connect_agent(config, "claude")
        fake_install.apply_agent_targets.assert_called_once_with(["claude"], [])
        save.assert_called_once()
        self.assertTrue(result["ok"])
        self.assertIn("claude", config["install_targets"])

    def test_disconnect_agent_uses_registration_cleanup(self):
        from scripts import new_config_server

        fake_at = mock.MagicMock()
        fake_at.agent_targets.return_value = {"claude": {"label": "Claude Code", "config_path": "/tmp/x"}}
        fake_at.relay_installed.return_value = True
        fake_at.unregister_agent_relay.return_value = ["/tmp/x"]
        config = {"install_targets": ["claude", "codex"]}
        with mock.patch.object(new_config_server, "_optional_module", return_value=fake_at):
            with mock.patch.object(new_config_server, "_install_module", return_value=None):
                with mock.patch.object(new_config_server.config_manager, "save_config"):
                    result = new_config_server._disconnect_agent(config, "claude")
        fake_at.unregister_agent_relay.assert_called_once()
        self.assertEqual(config["install_targets"], ["codex"])
        self.assertTrue(result["ok"])

    def test_disconnect_refuses_when_not_connected(self):
        from scripts import new_config_server

        fake_at = mock.MagicMock()
        fake_at.agent_targets.return_value = {"claude": {"label": "Claude Code"}}
        fake_at.relay_installed.return_value = False
        with mock.patch.object(new_config_server, "_optional_module", return_value=fake_at):
            with self.assertRaises(ValueError):
                new_config_server._disconnect_agent({"install_targets": []}, "claude")
        fake_at.unregister_agent_relay.assert_not_called()

    def test_page_uses_requested_home_snapshot(self):
        from scripts import new_config_server

        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "custom-home"
            page = new_config_server._page(home)
        self.assertIn(str(home), page)

    def test_public_config_isolates_optional_sections(self):
        from scripts import new_config_server

        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            with mock.patch.object(new_config_server.config_manager, "load_config", return_value=sample_config()):
                with mock.patch.object(new_config_server, "_activity_evidence", return_value={}):
                    config = new_config_server.public_config(home)
        self.assertIn("fusion_state", config)
        self.assertIn("message_agents", config)
        self.assertNotIn('"api_key":', json.dumps(config))

    def test_public_config_distinguishes_first_run_from_existing(self):
        from scripts import config_manager, new_config_server

        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            first = new_config_server.public_config(home)
            config_manager.save_config(config_manager.default_config(), home)
            existing = new_config_server.public_config(home)
        self.assertEqual(first["config_mode"], "first_run")
        self.assertFalse(first["config_saved"])
        self.assertEqual(existing["config_mode"], "existing")
        self.assertTrue(existing["config_saved"])

    def test_api_test_uses_form_key_without_saving(self):
        from scripts import new_config_server

        calls = []
        with mock.patch("scripts.installer._probe_models", side_effect=lambda endpoint, key: calls.append((endpoint, key)) or (True, ["m"], "ok")):
            result = new_config_server._run_api_test(
                {"api_providers": [{"id": "saved", "endpoint": "https://saved.test/v1", "model": "saved", "api_key": "saved-key"}]},
                {"mode": "connect", "id": "saved", "endpoint": "https://form.test/v1", "model": "form-model", "api_key": "form-key"},
            )
        self.assertTrue(result["ok"])
        self.assertEqual(calls, [("https://form.test/v1", "form-key")])
        self.assertNotIn("form-key", json.dumps(result))

    def test_blank_form_key_falls_back_to_saved_key(self):
        from scripts import new_config_server

        calls = []
        with mock.patch("scripts.installer._probe_models", side_effect=lambda endpoint, key: calls.append((endpoint, key)) or (False, [], "bad")):
            new_config_server._run_api_test(
                {"api_providers": [{"id": "saved", "endpoint": "https://saved.test/v1", "model": "saved", "api_key": "saved-key"}]},
                {"mode": "connect", "id": "saved", "endpoint": "", "model": "", "api_key": ""},
            )
        self.assertEqual(calls, [("https://saved.test/v1", "saved-key")])

    def test_local_provider_test_does_not_treat_key_as_api(self):
        from scripts import new_config_server

        calls = []
        config = {
            "local_providers": [
                {"id": "local-one", "endpoint": "http://127.0.0.1:11434/v1", "model": "qwen"}
            ]
        }
        with mock.patch("scripts.installer._probe_models", side_effect=lambda endpoint, key="": calls.append((endpoint, key)) or (True, ["qwen"], "ok")):
            result = new_config_server._run_provider_test(config, {"kind": "local", "id": "local-one"})
        self.assertTrue(result["ok"])
        self.assertEqual(calls, [("http://127.0.0.1:11434/v1", "")])

    def test_local_provider_test_uses_current_form_values(self):
        from scripts import new_config_server

        calls = []
        config = {
            "local_providers": [
                {"id": "local-one", "endpoint": "http://127.0.0.1:11434/v1", "model": "saved"}
            ]
        }
        with mock.patch("scripts.installer._probe_models", side_effect=lambda endpoint, key="": calls.append((endpoint, key)) or (True, ["form"], "ok")):
            result = new_config_server._run_provider_test(
                config,
                {
                    "kind": "local",
                    "id": "local-one",
                    "endpoint": "http://127.0.0.1:9999/v1",
                    "model": "form",
                },
            )
        self.assertTrue(result["ok"])
        self.assertEqual(calls, [("http://127.0.0.1:9999/v1", "")])

    def test_web_provider_test_is_explicitly_marked_unavailable(self):
        from scripts import new_config_server

        config = {"web_providers": [{"id": "web-one", "url": "https://example.test/"}]}
        with mock.patch("scripts.installer.test_web_provider", return_value="尚未保存登录状态，请点击“打开网页登录”") as probe:
            result = new_config_server._run_provider_test(config, {"kind": "web", "id": "web-one"})
        probe.assert_called_once()
        self.assertFalse(result["ok"])
        self.assertIn("尚未保存登录状态", result["detail"])

    def test_invalid_api_url_is_rejected(self):
        from scripts import new_config_server

        with self.assertRaises(ValueError):
            new_config_server._run_api_test({}, {"mode": "connect", "endpoint": "file:///tmp/x", "model": "m"})

    def test_settings_reject_invalid_commander_max(self):
        from scripts import new_config_server

        config = {"commander": {}}
        new_config_server._settings(config, {"commander": {"enabled": True, "terminal_path": "codex", "max_agents": 99}})
        self.assertEqual(config["commander"]["max_agents"], 5)


class ConfigPersistenceTests(unittest.TestCase):
    def test_commander_explicit_enable_survives_reload_without_providers(self):
        from scripts import config_manager

        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            config = config_manager.default_config()
            config["commander"].update(
                {"enabled": True, "manual_disabled": False, "terminal_path": "codex"}
            )
            config_manager.save_config(config, home)
            loaded = config_manager.load_config(home)
        self.assertTrue(loaded["commander"]["enabled"])

    def test_commander_default_stays_disabled_without_providers(self):
        from scripts import config_manager

        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            config = config_manager.default_config()
            config_manager.save_config(config, home)
            loaded = config_manager.load_config(home)
        self.assertFalse(loaded["commander"]["enabled"])

    def test_saved_api_key_is_not_public_but_is_retained(self):
        from scripts import config_manager, new_config_server

        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            config = config_manager.default_config()
            config["api_providers"] = [
                {
                    "id": "saved-api",
                    "name": "Saved",
                    "endpoint": "https://example.test/v1",
                    "model": "m",
                    "api_key": "top-secret",
                }
            ]
            config_manager.save_config(config, home)
            public = new_config_server.public_config(home)
            loaded = config_manager.load_config(home)
        self.assertNotIn("top-secret", json.dumps(public))
        self.assertEqual(loaded["api_providers"][0]["api_key"], "top-secret")


class NewInstallEntrypointTests(unittest.TestCase):
    def test_launch_collapses_duplicate_hook_registrations(self):
        import install

        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            hooks_json = home / "hooks.json"
            hooks_json.write_text(json.dumps({"hooks": {
                "PreToolUse": [
                    {"hooks": [{"type": "command", "command": "/py .codex/hooks/agent_relay_hook.py"}]},
                    {"hooks": [{"type": "command", "command": "/py .claude/skills/agent-relay/scripts/agentrelay_hook_shim.py --target claude"}]},
                ]
            }}), encoding="utf-8")
            fake = mock.MagicMock()
            fake.CODEX_HOME = home
            fake.HOOKS_JSON = hooks_json
            fake.VENV_PYTHON = home / "missing-python"
            fake.configure_utf8_output = mock.Mock()
            fake.ensure_web_environment = mock.Mock()
            fake.merge_hooks_json.side_effect = lambda: hooks_json.write_text(
                json.dumps({"hooks": {"PreToolUse": [
                    {"hooks": [{"type": "command", "command": "/py .codex/hooks/agent_relay_hook.py"}]},
                ]}}), encoding="utf-8",
            )
            with mock.patch.dict(sys.modules, {"scripts.installer": fake, "installer": fake}):
                with mock.patch("scripts.new_config_server.run_configurator"):
                    result = install.main(["--skips-install", "--no-browser"])
            repaired = json.loads(hooks_json.read_text(encoding="utf-8"))
        self.assertEqual(result, 0)
        fake.merge_hooks_json.assert_called_once()
        self.assertEqual(len(repaired["hooks"]["PreToolUse"]), 1)

    def test_launch_skips_hook_rewrite_when_registration_is_clean(self):
        import install

        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            hooks_json = home / "hooks.json"
            hooks_json.write_text(json.dumps({"hooks": {"PreToolUse": [
                {"hooks": [{"type": "command", "command": "/py .codex/hooks/agent_relay_hook.py"}]},
            ]}}), encoding="utf-8")
            fake = mock.MagicMock()
            fake.CODEX_HOME = home
            fake.HOOKS_JSON = hooks_json
            fake.VENV_PYTHON = home / "missing-python"
            fake.configure_utf8_output = mock.Mock()
            fake.ensure_web_environment = mock.Mock()
            with mock.patch.dict(sys.modules, {"scripts.installer": fake, "installer": fake}):
                with mock.patch("scripts.new_config_server.run_configurator"):
                    result = install.main(["--skips-install", "--no-browser"])
        self.assertEqual(result, 0)
        fake.merge_hooks_json.assert_not_called()

    def test_hook_repair_failure_does_not_block_the_page(self):
        import install

        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            hooks_json = home / "hooks.json"
            hooks_json.write_text(json.dumps({"hooks": {"PreToolUse": [
                {"hooks": [{"type": "command", "command": "/py .codex/hooks/agent_relay_hook.py"}]},
                {"hooks": [{"type": "command", "command": "/py .claude/skills/agent-relay/scripts/agentrelay_hook_shim.py --target claude"}]},
            ]}}), encoding="utf-8")
            fake = mock.MagicMock()
            fake.CODEX_HOME = home
            fake.HOOKS_JSON = hooks_json
            fake.VENV_PYTHON = home / "missing-python"
            fake.configure_utf8_output = mock.Mock()
            fake.ensure_web_environment = mock.Mock()
            fake.merge_hooks_json.side_effect = RuntimeError("bad json")
            with mock.patch.dict(sys.modules, {"scripts.installer": fake, "installer": fake}):
                with mock.patch("scripts.new_config_server.run_configurator") as run:
                    result = install.main(["--skips-install", "--no-browser"])
        self.assertEqual(result, 0)
        run.assert_called_once()

    def test_interactive_menu_can_choose_modify_and_confirm(self):
        import install
        from scripts import config_manager

        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            config_manager.save_config(config_manager.default_config(), home)
            fake = mock.MagicMock()
            fake.CODEX_HOME = home
            fake.configure_utf8_output = mock.Mock()
            fake.ensure_web_environment = mock.Mock()
            with mock.patch.dict(sys.modules, {"scripts.installer": fake, "installer": fake}):
                with mock.patch("scripts.new_config_server.run_configurator") as run:
                    with mock.patch("sys.stdin") as stdin:
                        stdin.isatty.return_value = True
                        with mock.patch("builtins.input", side_effect=["2", "Y"]):
                            result = install.main(["--no-browser"])
            run.assert_called_once()
            fake.install_files.assert_not_called()
            self.assertEqual(result, 0)

    def test_interactive_menu_can_choose_initialize(self):
        import install

        with tempfile.TemporaryDirectory() as tmp:
            fake = mock.MagicMock()
            fake.CODEX_HOME = Path(tmp)
            fake.configure_utf8_output = mock.Mock()
            fake.ensure_web_environment = mock.Mock()
            fake.validate_publish_tree = mock.Mock()
            fake.check_base_environment = mock.Mock()
            fake.ensure_virtualenv = mock.Mock()
            fake.install_dependencies = mock.Mock()
            fake.install_and_verify_chromium = mock.Mock()
            fake.install_files = mock.Mock()
            fake.merge_hooks_json = mock.Mock()
            fake.apply_agent_targets = mock.Mock(return_value=({}, {}))
            fake.print_verify_results = mock.Mock()
            fake.load_install_skill_catalog = mock.Mock(return_value={"skills": []})
            fake._load_local_config = mock.Mock(
                return_value=({}, mock.Mock())
            )
            with mock.patch.dict(sys.modules, {"scripts.installer": fake, "installer": fake}):
                with mock.patch("scripts.skill_catalog.selection_from_cli", return_value=[]):
                    with mock.patch("scripts.new_config_server.run_configurator"):
                        with mock.patch("sys.stdin") as stdin:
                            stdin.isatty.return_value = True
                            with mock.patch("builtins.input", side_effect=["1", "y"]):
                                result = install.main(["--no-browser"])
            fake.install_files.assert_called_once()
            self.assertEqual(result, 0)

    def test_interactive_cancel_stops_before_install(self):
        import install

        with tempfile.TemporaryDirectory() as tmp:
            fake = mock.MagicMock()
            fake.CODEX_HOME = Path(tmp)
            fake.configure_utf8_output = mock.Mock()
            with mock.patch.dict(sys.modules, {"scripts.installer": fake, "installer": fake}):
                with mock.patch("scripts.new_config_server.run_configurator") as run:
                    with mock.patch("sys.stdin") as stdin:
                        stdin.isatty.return_value = True
                        with mock.patch("builtins.input", side_effect=["1", "n"]):
                            result = install.main(["--no-browser"])
            fake.ensure_web_environment.assert_not_called()
            run.assert_not_called()
            self.assertEqual(result, 0)

    def test_explicit_modify_without_config_fails_cleanly(self):
        import install

        with tempfile.TemporaryDirectory() as tmp:
            fake = mock.MagicMock()
            fake.CODEX_HOME = Path(tmp)
            fake.configure_utf8_output = mock.Mock()
            with mock.patch.dict(sys.modules, {"scripts.installer": fake, "installer": fake}):
                with mock.patch("scripts.new_config_server.run_configurator") as run:
                    result = install.main(["--modify", "--no-browser"])
            run.assert_not_called()
            self.assertEqual(result, 1)

    def test_existing_config_prints_modify_mode_and_preserves_settings(self):
        import install
        from scripts import config_manager

        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            config = config_manager.default_config()
            config["commander"].update(
                {"enabled": True, "manual_disabled": False, "terminal_path": "claude"}
            )
            config["fusion"].update(
                {"enabled": True, "provider_id": "api:keep", "tool_mode": "coding"}
            )
            config_manager.save_config(config, home)
            fake = mock.MagicMock()
            fake.CODEX_HOME = home
            fake.configure_utf8_output = mock.Mock()
            fake.ensure_web_environment = mock.Mock()
            fake.validate_publish_tree = mock.Mock()
            fake.check_base_environment = mock.Mock()
            fake.ensure_virtualenv = mock.Mock()
            fake.install_dependencies = mock.Mock()
            fake.install_and_verify_chromium = mock.Mock()
            fake.install_files = mock.Mock()
            fake.merge_hooks_json = mock.Mock()
            fake.apply_agent_targets = mock.Mock(return_value=({}, {}))
            fake.print_verify_results = mock.Mock()
            fake.load_install_skill_catalog = mock.Mock(return_value={"skills": []})
            fake._load_local_config = lambda: (
                config_manager.load_config(home),
                config_manager.save_config,
            )
            output = mock.patch("sys.stdout").start()
            self.addCleanup(mock.patch.stopall)
            with mock.patch.dict(sys.modules, {"scripts.installer": fake, "installer": fake}):
                with mock.patch("scripts.skill_catalog.selection_from_cli", return_value=[]):
                    with mock.patch("scripts.new_config_server.run_configurator") as run:
                        result = install.main(["--no-browser"])
            loaded = config_manager.load_config(home)
            printed = "".join(call.args[0] for call in output.write.call_args_list if call.args)
        self.assertEqual(result, 0)
        self.assertIn("[修改] 检测到现有配置", printed)
        run.assert_called_once()
        self.assertEqual(run.call_args.kwargs["config_mode"], "existing")
        self.assertTrue(loaded["commander"]["enabled"])
        self.assertEqual(loaded["commander"]["terminal_path"], "claude")
        self.assertEqual(loaded["fusion"]["provider_id"], "api:keep")
        self.assertEqual(loaded["fusion"]["tool_mode"], "coding")

    def test_skip_install_without_config_reports_first_run(self):
        import install

        with tempfile.TemporaryDirectory() as tmp:
            fake = mock.MagicMock()
            fake.CODEX_HOME = Path(tmp)
            fake.ensure_web_environment = mock.Mock()
            fake.configure_utf8_output = mock.Mock()
            with mock.patch.dict(sys.modules, {"scripts.installer": fake, "installer": fake}):
                with mock.patch("scripts.new_config_server.run_configurator") as run:
                    with mock.patch("sys.stdout") as output:
                        result = install.main(["--skips-install", "--no-browser"])
            printed = "".join(call.args[0] for call in output.write.call_args_list if call.args)
        self.assertEqual(result, 0)
        self.assertIn("[初始化] 尚无配置，按“首次初始化”打开", printed)
        self.assertEqual(run.call_args.kwargs["config_mode"], "first_run")

    def test_skill_errors_do_not_block_the_configuration_page(self):
        import install

        config = {"install_targets": [], "install_skills": []}
        fake = mock.MagicMock()
        fake.CODEX_HOME = Path("/tmp/agentrelay-test-home")
        fake._load_local_config.return_value = (config, mock.Mock())
        fake.load_install_skill_catalog.return_value = {"skills": []}
        fake.apply_agent_targets.return_value = ({}, {"codex": "拒绝安装到符号链接目标"})
        fake.ensure_web_environment = mock.Mock()
        fake.configure_utf8_output = mock.Mock()
        with mock.patch.dict(sys.modules, {"scripts.installer": fake, "installer": fake}):
            with mock.patch("scripts.skill_catalog.selection_from_cli", return_value=[]):
                with mock.patch("scripts.new_config_server.run_configurator") as run:
                    result = install.main(["--no-browser"])
        self.assertEqual(result, 0)
        run.assert_called_once()

    def test_targets_honor_skill_flags_and_skip_agent_install(self):
        import install

        config = {"install_targets": [], "install_skills": []}
        fake = mock.MagicMock()
        fake.CODEX_HOME = Path("/tmp/agentrelay-test-home")
        fake._load_local_config.return_value = (config, mock.Mock())
        fake.load_install_skill_catalog.return_value = {"skills": []}
        fake.install_files = mock.Mock()
        fake.merge_hooks_json = mock.Mock()
        fake.apply_agent_targets = mock.Mock()
        fake.validate_publish_tree = mock.Mock()
        fake.check_base_environment = mock.Mock()
        fake.ensure_virtualenv = mock.Mock()
        fake.install_dependencies = mock.Mock()
        fake.install_and_verify_chromium = mock.Mock()
        fake.ensure_web_environment = mock.Mock()
        fake.configure_utf8_output = mock.Mock()
        fake.print_verify_results = mock.Mock()
        save_config = mock.Mock()
        fake._load_local_config.return_value = (config, save_config)
        with mock.patch.dict(sys.modules, {"scripts.installer": fake, "installer": fake}):
            with mock.patch("scripts.skill_catalog.selection_from_cli", return_value=["explicit-skill"]):
                with mock.patch("scripts.new_config_server.run_configurator"):
                    result = install.main(
                        ["--targets", "claude", "--skills", "explicit-skill", "--skip-agent-install"]
                    )
        self.assertEqual(result, 0)
        fake.apply_agent_targets.assert_not_called()
        self.assertEqual(config["install_targets"], ["claude"])
        self.assertEqual(config["install_skills"], ["explicit-skill"])
        save_config.assert_called_once_with(config, fake.CODEX_HOME)

    def test_no_browser_disables_automatic_opening(self):
        import install

        fake = mock.MagicMock()
        fake.CODEX_HOME = Path("/tmp/agentrelay-test-home")
        fake.ensure_web_environment = mock.Mock()
        fake.configure_utf8_output = mock.Mock()
        with mock.patch.dict(sys.modules, {"scripts.installer": fake, "installer": fake}):
            with mock.patch("scripts.new_config_server.run_configurator") as run:
                result = install.main(["--skips-install", "--no-browser"])
        self.assertEqual(result, 0)
        self.assertIsNotNone(run.call_args.kwargs["opener"])
        self.assertIsNone(run.call_args.kwargs["opener"]("http://example.test"))

    def test_default_init_preserves_previously_saved_install_targets(self):
        import install

        config = {"install_targets": ["codex", "claude", "antigravity"], "install_skills": []}
        save_config = mock.Mock()
        fake = mock.MagicMock()
        fake.CODEX_HOME = Path("/tmp/agentrelay-test-home")
        fake._load_local_config.return_value = (config, save_config)
        fake.load_install_skill_catalog.return_value = {"skills": []}
        fake.apply_agent_targets.return_value = ({}, {})
        fake.ensure_web_environment = mock.Mock()
        fake.configure_utf8_output = mock.Mock()
        with mock.patch.dict(sys.modules, {"scripts.installer": fake, "installer": fake}):
            with mock.patch("scripts.skill_catalog.selection_from_cli", return_value=[]):
                with mock.patch("scripts.new_config_server.run_configurator"):
                    result = install.main(["--init", "--no-browser"])
        self.assertEqual(result, 0)
        fake.apply_agent_targets.assert_called_once_with(
            ["codex", "claude", "antigravity"], []
        )
        self.assertEqual(config["install_targets"], ["codex", "claude", "antigravity"])
        save_config.assert_called_once_with(config, fake.CODEX_HOME)


class LiveServerTests(unittest.TestCase):
    def test_public_probe_status_never_invents_replies(self):
        from scripts import agent_message_probe

        class FakeBus:
            def get(self, _message_id):
                return {
                    "message_id": "one",
                    "task_id": "probe",
                    "from": "codex:a",
                    "to": "claude:b",
                    "status": "queued",
                }

        status = agent_message_probe.probe_status(FakeBus(), ["one"])
        self.assertEqual(status["summary"]["connected"], 0)
        self.assertEqual(status["summary"]["pending"], 1)


if __name__ == "__main__":
    unittest.main()
