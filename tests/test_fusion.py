import importlib.util
import inspect
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = PROJECT_ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import agent_fusion  # noqa: E402
import api_format_router  # noqa: E402
import config_manager  # noqa: E402
import config_web  # noqa: E402
import fusion_mode  # noqa: E402
import fusion_runner  # noqa: E402
import fusion_trace  # noqa: E402
import research_commander  # noqa: E402
from orchestrator_core import Orchestrator  # noqa: E402


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FusionTestBase(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="agentrelay-fusion-test-"))
        self.lock_dir = self.home / "locks"
        self._old_codex_home = os.environ.get("CODEX_HOME")
        os.environ["CODEX_HOME"] = str(self.home)

    def tearDown(self):
        if self._old_codex_home is None:
            os.environ.pop("CODEX_HOME", None)
        else:
            os.environ["CODEX_HOME"] = self._old_codex_home
        import shutil
        shutil.rmtree(self.home, ignore_errors=True)

    def configure_ready_fusion(self):
        config_manager.save_config({
            "web_assist": {"enabled": True},
            "fusion": {
                "enabled": True,
                "provider_id": "web:deepseek-web",
                "timeout": 12,
            },
            "web_providers": [{
                "id": "deepseek-web",
                "name": "DeepSeek",
                "base_url": "https://chat.deepseek.com/",
                "enabled": True,
                "conversation": {"modes": ["hybrid"]},
            }],
        }, self.home)


class FusionConfigTests(FusionTestBase):
    def test_package_import_matches_orchestrator_runtime(self):
        subprocess.run(
            [sys.executable, "-c", "import scripts.fusion_mode; import scripts.agent_fusion"],
            cwd=PROJECT_ROOT,
            check=True,
        )

    def test_old_config_gets_default_fusion_block(self):
        config_manager.save_config({
            "web_providers": [{
                "id": "deepseek-web",
                "base_url": "https://chat.deepseek.com/",
            }],
        }, self.home)
        loaded = config_manager.load_config(self.home)
        self.assertEqual(loaded["fusion"], {
            "enabled": True,
            "provider_id": "",
            "timeout": 30,
            "tool_mode": "readonly",
            "max_steps": 8,
        })
        self.assertEqual(loaded["web_assist"], {"enabled": False})

    def test_empty_provider_is_immediately_not_delegable(self):
        state = fusion_mode.fusion_state(home=self.home, lock_dir=self.lock_dir)
        self.assertTrue(state["enabled"])
        self.assertFalse(state["delegable"])
        self.assertEqual(state["reason"], "FUSION_PROVIDER_NOT_CONFIGURED")

    def test_empty_provider_never_reaches_provider_call(self):
        with mock.patch.object(fusion_runner, "run_sidekick") as run_sidekick:
            result = agent_fusion.delegate(
                "复核这个判断", home=self.home, lock_dir=self.lock_dir,
                environ={},
            )
        self.assertEqual(result["status"], "rejected")
        self.assertEqual(result["error"], "FUSION_PROVIDER_NOT_CONFIGURED")
        run_sidekick.assert_not_called()

    def test_delegate_uses_automatic_api_provider(self):
        config_manager.save_config({
            "fusion": {"enabled": True, "provider_id": ""},
            "local_providers": [{
                "id": "local", "endpoint": "http://127.0.0.1:11434/v1",
                "model": "local-model",
            }],
            "api_providers": [{
                "id": "api", "endpoint": "https://api.example.test/v1",
                "model": "api-model",
            }],
        }, self.home)
        with mock.patch.object(
            fusion_runner, "run_sidekick",
            return_value={"status": "success", "answer": "ok"},
        ) as run_sidekick:
            result = agent_fusion.delegate(
                "复核这个判断",
                workspace=self.home,
                home=self.home,
                lock_dir=self.lock_dir,
                environ={},
            )
        self.assertEqual(result["status"], "success")
        self.assertEqual(run_sidekick.call_args.kwargs["provider_ref"], "api:api")
        self.assertEqual(result["provider"]["ref"], "api:api")
        self.assertTrue(result["state"]["provider_auto_selected"])

    def test_web_provider_is_readonly_only(self):
        self.configure_ready_fusion()
        config = config_manager.load_config(self.home)
        config["fusion"]["tool_mode"] = "coding"
        config_manager.save_config(config, self.home)

        state = fusion_mode.fusion_state(
            home=self.home,
            lock_dir=self.lock_dir,
            environ={},
        )
        self.assertFalse(state["delegable"])
        self.assertFalse(state["tool_capable"])
        self.assertEqual(state["reason"], "FUSION_TOOL_MODE_UNSUPPORTED")

    def test_commands_reject_coding_with_a_web_provider(self):
        self.configure_ready_fusion()
        mode_result, mode_code = agent_fusion._mode_command(
            "coding",
            self.home,
            confirmed=True,
        )
        self.assertEqual(mode_code, 2)
        self.assertEqual(
            mode_result["error"],
            "FUSION_TOOL_MODE_UNSUPPORTED",
        )

        config = config_manager.load_config(self.home)
        config["fusion"]["provider_id"] = ""
        config["fusion"]["tool_mode"] = "coding"
        config_manager.save_config(config, self.home)
        provider_result, provider_code = agent_fusion._provider_command(
            "web:deepseek-web",
            self.home,
        )
        self.assertEqual(provider_code, 2)
        self.assertEqual(
            provider_result["error"],
            "FUSION_TOOL_MODE_UNSUPPORTED",
        )

    def test_timeout_is_clamped(self):
        config_manager.save_config({
            "fusion": {"enabled": True, "provider_id": "", "timeout": 999},
        }, self.home)
        self.assertEqual(config_manager.load_config(self.home)["fusion"]["timeout"], 120)

    def test_provider_selection_and_clear(self):
        config_manager.save_config({
            "web_assist": {"enabled": True},
            "web_providers": [{
                "id": "deepseek-web",
                "base_url": "https://chat.deepseek.com/",
            }],
        }, self.home)
        result, code = agent_fusion._provider_command("qianwen", self.home)
        self.assertEqual(code, 2)
        self.assertEqual(result["error"], "FUSION_PROVIDER_NOT_FOUND")

        result, code = agent_fusion._provider_command("web:deepseek-web", self.home)
        self.assertEqual(code, 0)
        self.assertEqual(result["provider"]["ref"], "web:deepseek-web")

        result, code = agent_fusion._provider_command("none", self.home)
        self.assertEqual(code, 0)
        self.assertEqual(result["state"]["configured_provider_id"], "")
        self.assertTrue(result["state"]["provider_auto_selected"])
        self.assertEqual(result["state"]["provider_id"], "web:deepseek-web")

    def test_web_provider_selection_requires_beta_opt_in(self):
        config_manager.save_config({
            "web_providers": [{
                "id": "deepseek-web",
                "base_url": "https://chat.deepseek.com/",
            }],
        }, self.home)
        result, code = agent_fusion._provider_command(
            "web:deepseek-web", self.home,
        )
        self.assertEqual(code, 2)
        self.assertEqual(result["error"], "WEB_ASSIST_BETA_DISABLED")
        state = fusion_mode.fusion_state(home=self.home, environ={})
        self.assertFalse(state["delegable"])
        self.assertEqual(state["available_providers"], [])


class FusionProviderResolutionTests(unittest.TestCase):
    def test_local_and_api_providers_require_a_model(self):
        for kind in ("local", "api"):
            provider = {
                "kind": kind,
                "id": "incomplete",
                "ref": f"{kind}:incomplete",
                "entry": {"endpoint": "https://example.test/v1"},
            }
            self.assertFalse(fusion_mode.provider_is_ready(provider))
            provider["entry"]["model"] = "model-name"
            self.assertTrue(fusion_mode.provider_is_ready(provider))

    def test_exact_typed_provider_ids(self):
        config = {
            "web_providers": [{"id": "shared-web", "base_url": "https://example.test/"}],
            "local_providers": [{"id": "shared", "endpoint": "http://127.0.0.1:1/v1"}],
            "api_providers": [{"id": "shared", "endpoint": "https://api.test/v1"}],
        }
        local, local_error = fusion_mode.resolve_fusion_provider(config, "local:shared")
        api, api_error = fusion_mode.resolve_fusion_provider(config, "api:shared")
        self.assertEqual((local["ref"], local_error), ("local:shared", ""))
        self.assertEqual((api["ref"], api_error), ("api:shared", ""))

    def test_bare_id_across_kinds_is_ambiguous(self):
        config = {
            "local_providers": [{"id": "shared", "endpoint": "http://127.0.0.1:1/v1"}],
            "api_providers": [{"id": "shared", "endpoint": "https://api.test/v1"}],
        }
        provider, error = fusion_mode.resolve_fusion_provider(config, "shared")
        self.assertIsNone(provider)
        self.assertEqual(error, "FUSION_PROVIDER_AMBIGUOUS")

    def test_web_short_id_is_supported(self):
        config = {
            "web_providers": [{
                "id": "qianwen-web",
                "base_url": "https://www.qianwen.com/",
            }],
        }
        provider, error = fusion_mode.resolve_fusion_provider(config, "qianwen")
        self.assertEqual(provider["ref"], "web:qianwen-web")
        self.assertEqual(error, "")


class FusionSettingsValidationTests(unittest.TestCase):
    def base_config(self):
        return {
            "fusion": {
                "enabled": True,
                "provider_id": "",
                "tool_mode": "readonly",
                "timeout": 30,
                "max_steps": 8,
            },
            "web_providers": [{
                "id": "deepseek-web",
                "name": "DeepSeek",
                "base_url": "https://chat.deepseek.com/",
                "enabled": True,
            }],
            "local_providers": [{
                "id": "qwen-local",
                "name": "Qwen",
                "endpoint": "http://127.0.0.1:11434/v1",
                "model": "qwen",
                "enabled": True,
            }],
            "api_providers": [{
                "id": "kimi-api",
                "name": "Kimi",
                "endpoint": "https://api.example.test/v1",
                "model": "kimi",
                "enabled": True,
            }],
        }

    def test_empty_provider_automatically_prefers_api(self):
        config = self.base_config()
        result = fusion_mode.validated_fusion_config(
            config,
            {"enabled": True, "provider_id": "", "tool_mode": "readonly"},
        )
        config["fusion"] = result
        state = fusion_mode.fusion_state(config=config, environ={})
        self.assertEqual(result["provider_id"], "")
        self.assertTrue(state["delegable"])
        self.assertTrue(state["provider_auto_selected"])
        self.assertEqual(state["provider_id"], "api:kimi-api")
        self.assertEqual(state["configured_provider_id"], "")
        self.assertEqual(state["reason"], "READY")
        self.assertNotIn(
            "web:deepseek-web",
            {item["ref"] for item in state["available_providers"]},
        )

    def test_automatic_provider_uses_local_then_beta_web_as_last_resort(self):
        config = self.base_config()
        config["api_providers"] = []
        state = fusion_mode.fusion_state(config=config, environ={})
        self.assertEqual(state["provider_id"], "local:qwen-local")
        self.assertTrue(state["tool_capable"])

        config["local_providers"] = []
        state = fusion_mode.fusion_state(config=config, environ={})
        self.assertFalse(state["delegable"])
        self.assertEqual(state["reason"], "FUSION_PROVIDER_NOT_CONFIGURED")

        config["web_assist"] = {"enabled": True}
        state = fusion_mode.fusion_state(config=config, environ={})
        self.assertTrue(state["delegable"])
        self.assertEqual(state["provider_id"], "web:deepseek-web")
        self.assertEqual(state["capability_role"], "advisory")

        config["fusion"]["tool_mode"] = "coding"
        state = fusion_mode.fusion_state(config=config, environ={})
        self.assertFalse(state["delegable"])
        self.assertEqual(state["reason"], "FUSION_PROVIDER_NOT_CONFIGURED")

    def test_saved_web_provider_is_blocked_while_beta_is_off(self):
        config = self.base_config()
        config["fusion"]["provider_id"] = "web:deepseek-web"
        state = fusion_mode.fusion_state(config=config, environ={})
        self.assertFalse(state["delegable"])
        self.assertEqual(state["reason"], "WEB_ASSIST_BETA_DISABLED")
        self.assertEqual(state["provider_id"], "web:deepseek-web")

    def test_exact_provider_reference_is_canonicalized(self):
        config = self.base_config()
        result = fusion_mode.validated_fusion_config(
            config,
            {"provider_id": "api:kimi-api", "tool_mode": "readonly"},
        )
        self.assertEqual(result["provider_id"], "api:kimi-api")

    def test_missing_disabled_and_incomplete_providers_are_rejected(self):
        config = self.base_config()
        with self.assertRaisesRegex(fusion_mode.FusionSettingsError, "找不到"):
            fusion_mode.validated_fusion_config(
                config,
                {"provider_id": "local:missing"},
            )
        config["local_providers"][0]["enabled"] = False
        with self.assertRaisesRegex(fusion_mode.FusionSettingsError, "已停用"):
            fusion_mode.validated_fusion_config(
                config,
                {"provider_id": "local:qwen-local"},
            )
        config["local_providers"][0]["enabled"] = True
        config["local_providers"][0]["model"] = ""
        with self.assertRaisesRegex(fusion_mode.FusionSettingsError, "缺少"):
            fusion_mode.validated_fusion_config(
                config,
                {"provider_id": "local:qwen-local"},
            )

    def test_coding_requires_confirmation_and_a_tool_capable_provider(self):
        config = self.base_config()
        with self.assertRaises(fusion_mode.FusionSettingsError) as missing_confirmation:
            fusion_mode.validated_fusion_config(
                config,
                {"provider_id": "api:kimi-api", "tool_mode": "coding"},
            )
        self.assertEqual(
            missing_confirmation.exception.code,
            "FUSION_CODING_CONFIRMATION_REQUIRED",
        )

        result = fusion_mode.validated_fusion_config(
            config,
            {"provider_id": "local:qwen-local", "tool_mode": "coding"},
            confirm_coding=True,
        )
        self.assertEqual(result["tool_mode"], "coding")
        self.assertEqual(result["provider_id"], "local:qwen-local")

        with self.assertRaises(fusion_mode.FusionSettingsError) as web_coding:
            config["web_assist"] = {"enabled": True}
            fusion_mode.validated_fusion_config(
                config,
                {"provider_id": "web:deepseek-web", "tool_mode": "coding"},
                confirm_coding=True,
            )
        self.assertEqual(
            web_coding.exception.code,
            "FUSION_TOOL_MODE_UNSUPPORTED",
        )

    def test_disabling_can_keep_a_now_invalid_saved_provider(self):
        current = {
            "enabled": True,
            "provider_id": "local:removed",
            "tool_mode": "readonly",
        }
        config = self.base_config()
        result = fusion_mode.validated_fusion_config(
            config,
            {"enabled": False, "provider_id": "local:removed"},
            current=current,
        )
        self.assertFalse(result["enabled"])
        self.assertEqual(result["provider_id"], "local:removed")


class FusionCommanderMutualExclusionTests(FusionTestBase):
    def test_commander_lock_temporarily_blocks_fusion(self):
        self.configure_ready_fusion()
        self.assertTrue(fusion_mode.fusion_state(
            home=self.home, lock_dir=self.lock_dir, environ={}
        )["delegable"])

        with fusion_mode.fusion_commander_lock(
            "commander-task", home=self.home, lock_dir=self.lock_dir
        ):
            active = fusion_mode.fusion_state(
                home=self.home, lock_dir=self.lock_dir, environ={}
            )
            self.assertFalse(active["delegable"])
            self.assertEqual(active["reason"], "COMMANDER_ACTIVE")
            self.assertTrue(active["commander_active"])

        restored = fusion_mode.fusion_state(
            home=self.home, lock_dir=self.lock_dir, environ={}
        )
        self.assertTrue(restored["delegable"])
        self.assertTrue(config_manager.load_config(self.home)["fusion"]["enabled"])

    def test_enable_during_commander_does_not_bypass_lock(self):
        self.configure_ready_fusion()
        with fusion_mode.fusion_commander_lock(
            "commander-task", home=self.home, lock_dir=self.lock_dir
        ):
            config = config_manager.load_config(self.home)
            config["fusion"]["enabled"] = True
            config_manager.save_config(config, self.home)
            state = fusion_mode.fusion_state(
                home=self.home, lock_dir=self.lock_dir, environ={}
            )
        self.assertFalse(state["delegable"])
        self.assertEqual(state["reason"], "COMMANDER_ACTIVE")

    def test_commander_priority_overrides_saved_disabled_state(self):
        self.configure_ready_fusion()
        config = config_manager.load_config(self.home)
        config["fusion"]["enabled"] = False
        config_manager.save_config(config, self.home)
        with fusion_mode.fusion_commander_lock(
            "commander-task", home=self.home, lock_dir=self.lock_dir
        ):
            state = fusion_mode.fusion_state(
                home=self.home, lock_dir=self.lock_dir, environ={}
            )
        self.assertFalse(state["enabled"])
        self.assertFalse(state["delegable"])
        self.assertEqual(state["reason"], "COMMANDER_ACTIVE")

    def test_commander_child_is_always_blocked(self):
        self.configure_ready_fusion()
        for enabled in (True, False):
            with self.subTest(enabled=enabled):
                config = config_manager.load_config(self.home)
                config["fusion"]["enabled"] = enabled
                config_manager.save_config(config, self.home)
                state = fusion_mode.fusion_state(
                    home=self.home,
                    lock_dir=self.lock_dir,
                    environ={"AGENTRELAY_COMMANDER_CHILD": "1"},
                )
                self.assertFalse(state["delegable"])
                self.assertEqual(state["reason"], "COMMANDER_CHILD")

    def test_commander_process_marks_child_environment(self):
        self.configure_ready_fusion()
        agent = research_commander.CommanderAgent(
            "agent-1", "backend-code", self.home, model_config={"task_id": "task-1"}
        )

        class FakeProcess:
            pid = 12345
            returncode = 0

            def communicate(self, timeout=None):
                return "ok", ""

        with mock.patch.object(
            research_commander.subprocess, "Popen", return_value=FakeProcess()
        ) as popen:
            result = research_commander.CommanderProcess().run(
                agent, [sys.executable, "-c", "print('ok')"], timeout=1
            )

        child_env = popen.call_args.kwargs["env"]
        command = popen.call_args.args[0]
        self.assertEqual(command[0], sys.executable)
        self.assertEqual(popen.call_args.kwargs["encoding"], "utf-8")
        self.assertEqual(result["status"], "SUCCESS")
        self.assertEqual(child_env["AGENTRELAY_COMMANDER_CHILD"], "1")
        state = fusion_mode.fusion_state(
            home=self.home, lock_dir=self.lock_dir, environ=child_env
        )
        self.assertFalse(state["delegable"])
        self.assertEqual(state["reason"], "COMMANDER_CHILD")

    def test_multiple_commander_tasks_can_run_in_parallel(self):
        self.configure_ready_fusion()
        with fusion_mode.fusion_commander_lock(
            "task-a", home=self.home, lock_dir=self.lock_dir
        ), fusion_mode.fusion_commander_lock(
            "task-b", home=self.home, lock_dir=self.lock_dir
        ):
            state = fusion_mode.fusion_state(
                home=self.home, lock_dir=self.lock_dir, environ={}
            )
        self.assertEqual(
            {item["task_id"] for item in state["active_commander_tasks"]},
            {"task-a", "task-b"},
        )

    def test_commander_result_receipts_are_scoped_to_preempted_sessions(self):
        self.configure_ready_fusion()
        run_a = fusion_mode.start_fusion_run(
            session_id="session-a",
            workspace=self.home,
            task="task a",
            tool_mode="readonly",
            home=self.home,
        )
        run_b = fusion_mode.start_fusion_run(
            session_id="session-b",
            workspace=self.home,
            task="task b",
            tool_mode="readonly",
            home=self.home,
        )
        try:
            with fusion_mode.fusion_commander_lock(
                "scoped-task",
                home=self.home,
                lock_dir=self.lock_dir,
            ):
                pass
        finally:
            fusion_mode.finish_fusion_run(run_a["run_id"], home=self.home)
            fusion_mode.finish_fusion_run(run_b["run_id"], home=self.home)

        receipt_a = fusion_mode.commander_results(
            home=self.home,
            session_id="session-a",
        )
        receipt_b = fusion_mode.commander_results(
            home=self.home,
            session_id="session-b",
        )
        unrelated = fusion_mode.commander_results(
            home=self.home,
            session_id="session-c",
        )
        self.assertEqual(len(receipt_a), 1)
        self.assertEqual(len(receipt_b), 1)
        self.assertEqual(receipt_a[0]["task_id"], "scoped-task")
        self.assertEqual(
            set(receipt_a[0]["affected_sessions"]),
            {"session-a", "session-b"},
        )
        self.assertEqual(unrelated, [])

    def test_takeover_completion_requires_and_carries_agent_evidence(self):
        self.configure_ready_fusion()
        run_a = fusion_mode.start_fusion_run(
            session_id="session-a",
            workspace=self.home,
            task="finish task a",
            tool_mode="readonly",
            home=self.home,
        )
        run_b = fusion_mode.start_fusion_run(
            session_id="session-b",
            workspace=self.home,
            task="finish task b",
            tool_mode="coding",
            home=self.home,
        )
        try:
            with fusion_mode.fusion_commander_lock(
                "takeover-task",
                home=self.home,
                lock_dir=self.lock_dir,
            ):
                manifest = fusion_mode.prepare_fusion_takeover(
                    "takeover-task",
                    home=self.home,
                    wait_timeout=0,
                )
                items = {
                    item["session_id"]: item["item_id"]
                    for item in manifest["items"]
                }
                fusion_mode.assign_fusion_takeover(
                    "takeover-task",
                    {
                        "agent-a": [items["session-a"]],
                        "agent-b": [items["session-b"]],
                    },
                    agent_roles={
                        "agent-a": "backend-code",
                        "agent-b": "git-audit",
                    },
                    home=self.home,
                )
                for agent_id, session_id in (
                    ("agent-a", "session-a"),
                    ("agent-b", "session-b"),
                ):
                    fusion_mode.record_fusion_takeover_result(
                        "takeover-task",
                        agent_id,
                        succeeded=True,
                        report=f"finished {session_id}",
                        changed_files=("result.txt",),
                        verification=("python3 -m unittest",),
                        home=self.home,
                    )
                closed = fusion_mode.finalize_fusion_takeover(
                    "takeover-task",
                    reason="all evidence recorded",
                    home=self.home,
                )
                self.assertEqual(closed["result_status"], "completed")
                self.assertEqual(
                    {item["session_id"] for item in closed["items"]},
                    {"session-a", "session-b"},
                )
        finally:
            fusion_mode.finish_fusion_run(run_a["run_id"], home=self.home)
            fusion_mode.finish_fusion_run(run_b["run_id"], home=self.home)

        receipt_a = fusion_mode.commander_results(
            home=self.home,
            session_id="session-a",
        )
        receipt_b = fusion_mode.commander_results(
            home=self.home,
            session_id="session-b",
        )
        unrelated = fusion_mode.commander_results(
            home=self.home,
            session_id="session-c",
        )
        self.assertEqual(len(receipt_a), 1)
        self.assertEqual(len(receipt_b), 1)
        self.assertEqual(receipt_a[0]["takeover"]["status"], "completed")
        reports = {
            item["session_id"]: item["report"]
            for item in receipt_a[0]["takeover"]["items"]
        }
        self.assertEqual(reports["session-a"], "finished session-a")
        self.assertEqual(reports["session-b"], "finished session-b")
        self.assertEqual(unrelated, [])

    def test_unfinished_takeover_item_cannot_be_reported_completed(self):
        self.configure_ready_fusion()
        run = fusion_mode.start_fusion_run(
            session_id="unfinished-session",
            workspace=self.home,
            task="unfinished takeover",
            tool_mode="readonly",
            home=self.home,
        )
        try:
            with fusion_mode.fusion_commander_lock(
                "unfinished-commander",
                home=self.home,
                lock_dir=self.lock_dir,
            ):
                manifest = fusion_mode.prepare_fusion_takeover(
                    "unfinished-commander",
                    home=self.home,
                    wait_timeout=0,
                )
                item_id = manifest["items"][0]["item_id"]
                fusion_mode.assign_fusion_takeover(
                    "unfinished-commander",
                    {"agent-a": [item_id]},
                    home=self.home,
                )
                closed = fusion_mode.finalize_fusion_takeover(
                    "unfinished-commander",
                    reason="child did not return evidence",
                    home=self.home,
                )
        finally:
            fusion_mode.finish_fusion_run(run["run_id"], home=self.home)

        self.assertEqual(closed["result_status"], "failed")
        self.assertEqual(closed["items"][0]["status"], "failed")
        self.assertIn(
            "child did not return evidence",
            closed["items"][0]["resolution"]["error"],
        )
        receipt = fusion_mode.commander_results(
            home=self.home,
            session_id="unfinished-session",
        )
        self.assertEqual(receipt[0]["takeover"]["status"], "failed")

    def test_commander_without_active_fusion_needs_no_takeover(self):
        manifest = fusion_mode.prepare_fusion_takeover(
            "no-fusion-commander",
            home=self.home,
            wait_timeout=0,
        )
        closed = fusion_mode.finalize_fusion_takeover(
            "no-fusion-commander",
            reason="no active Fusion run",
            home=self.home,
        )
        receipt = fusion_mode.takeover_receipt(closed, home=self.home)

        self.assertEqual(manifest["items"], [])
        self.assertEqual(closed["result_status"], "not_required")
        self.assertEqual(receipt["status"], "not_required")
        self.assertEqual(receipt["items"], [])

    def test_commander_processes_take_over_fusion_before_main_work(self):
        self.configure_ready_fusion()
        project = self.home / "project"
        project.mkdir()
        run = fusion_mode.start_fusion_run(
            session_id="process-session",
            workspace=project,
            task="finish delegated cleanup",
            tool_mode="readonly",
            home=self.home,
        )

        def command_factory(agent):
            takeover = bool(agent.model_config.get("fusion_takeover_phase"))
            marker = "takeover.txt" if takeover else "main.txt"
            script = (
                "from pathlib import Path; "
                f"Path({marker!r}).write_text('ok', encoding='utf-8'); "
                f"print({'takeover complete' if takeover else 'main complete'!r})"
            )
            return [sys.executable, "-c", script]

        try:
            result = Orchestrator().run_commander_processes(
                "process-commander",
                "finish delegated cleanup and main task",
                self.home / "commander-runtime",
                command_factory,
                roles=("git-audit",),
                max_agents=1,
                timeout=5,
            )
        finally:
            fusion_mode.finish_fusion_run(run["run_id"], home=self.home)

        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["takeover"]["status"], "completed")
        self.assertEqual(
            result["takeover"]["items"][0]["status"],
            "completed",
        )
        self.assertEqual(
            result["takeover"]["items"][0]["changed_files"],
            ["takeover.txt"],
        )
        self.assertEqual(
            result["takeover"]["items"][0]["verification"],
            ["Commander 子 Agent 进程退出码 0"],
        )
        receipts = fusion_mode.commander_results(
            home=self.home,
            session_id="process-session",
        )
        self.assertEqual(len(receipts), 1)
        self.assertEqual(receipts[0]["takeover"]["status"], "completed")

    def test_stale_commander_lock_is_removed(self):
        self.lock_dir.mkdir(parents=True)
        stale = self.lock_dir / "commander-stale.json"
        stale.write_text(json.dumps({
            "task_id": "dead-task",
            "pid": 2147483647,
        }), encoding="utf-8")
        state = fusion_mode.fusion_state(
            home=self.home, lock_dir=self.lock_dir, environ={}
        )
        self.assertFalse(state["commander_active"])
        self.assertFalse(stale.exists())

    def test_offline_commander_plan_holds_fusion_lock(self):
        self.configure_ready_fusion()
        observed = {}

        def fake_run_commander(orchestrator, task_id, request, **_kwargs):
            state = fusion_mode.fusion_state(home=self.home)
            observed.update(state)
            return ()

        with mock.patch.object(Orchestrator, "run_commander", new=fake_run_commander):
            result = Orchestrator().run_commander_auto(
                "offline-task", "检查前端和后端", self.home, native=False
            )

        self.assertEqual(result["mode"], "offline-plan")
        self.assertFalse(observed["delegable"])
        self.assertEqual(observed["reason"], "COMMANDER_ACTIVE")


class FusionProviderCallTests(unittest.TestCase):
    def test_non_chat_api_uses_existing_format_router(self):
        response = {
            "id": "resp-1",
            "status": "completed",
            "output": [{
                "type": "message",
                "role": "assistant",
                "content": [{"type": "output_text", "text": "router answer"}],
            }],
        }
        entry = {
            "id": "responses-api",
            "endpoint": "https://api.example/v1",
            "format": "responses",
            "model": "fusion-model",
        }
        with mock.patch.object(
            api_format_router,
            "call_upstream",
            return_value=(200, "application/json", json.dumps(response).encode("utf-8")),
        ) as call_upstream:
            answer = agent_fusion._call_formatted_api(entry, "question", 9)
        self.assertEqual(answer, "router answer")
        payload = call_upstream.call_args.args[1]
        self.assertEqual(payload["model"], "fusion-model")
        self.assertIn("input", payload)
        self.assertNotIn("messages", payload)

    def test_provider_trace_distinguishes_queue_and_request_stages(self):
        temp = tempfile.TemporaryDirectory(prefix="agentrelay-fusion-provider-trace-")
        self.addCleanup(temp.cleanup)
        trace_path = Path(temp.name) / "fusion-trace.jsonl"
        environ = {
            fusion_trace.TRACE_PATH_ENV: str(trace_path),
            fusion_trace.TRACE_ID_ENV: "provider-trace",
            fusion_trace.TRACE_SESSION_ENV: "provider-session",
        }
        manager = mock.MagicMock()
        manager.queue_timeout = 3
        manager.lease.return_value.__enter__.return_value.slot = 2
        provider = {
            "kind": "api",
            "id": "test-api",
            "ref": "api:test-api",
            "entry": {
                "id": "test-api",
                "endpoint": "https://api.example/v1",
                "model": "fusion-model",
            },
        }
        response = {
            "choices": [{
                "message": {"role": "assistant", "content": "trace answer"},
            }],
        }

        with mock.patch.dict(os.environ, environ, clear=False), \
                mock.patch.object(
                    agent_fusion.config_manager,
                    "apply_config_to_environment",
                ), \
                mock.patch.object(
                    fusion_mode,
                    "provider_lease_manager",
                    return_value=manager,
                ), \
                mock.patch.object(
                    agent_fusion,
                    "_call_formatted_model",
                    return_value=response,
                ):
            result = agent_fusion._call_provider_model(
                provider,
                [{"role": "user", "content": "trace me"}],
                [],
                5,
                None,
            )

        self.assertEqual(result, response)
        events = fusion_trace.recent_events(trace_path, "provider-trace")
        stages = [item["stage"] for item in events]
        self.assertIn("provider_queue_wait", stages)
        self.assertIn("provider_ready", stages)
        self.assertIn("provider_request", stages)
        self.assertIn("provider_response_received", stages)
        self.assertIn("provider_call_finished", stages)


class ConfigWebTests(unittest.TestCase):
    def test_local_and_api_forms_warn_against_using_the_main_model(self):
        page = config_web.build_config_page({})

        self.assertIn("这里只配置独立的协作模型", page)
        self.assertIn("这里配置的是协作模型，不是当前 Codex 主会话的主模型", page)
        self.assertIn("请求只能排队或串行执行", page)
        self.assertIn("可能出现超时", page)
        self.assertGreaterEqual(page.count("仅填写协作模型"), 2)


class FusionInstallTests(unittest.TestCase):
    def test_pi_extension_registers_command_and_gates_context(self):
        targets = load_module("fusion_agent_targets", SCRIPTS_DIR / "agent_targets.py")
        tmp = Path(tempfile.mkdtemp(prefix="agentrelay-fusion-pi-"))
        self.addCleanup(__import__("shutil").rmtree, tmp, True)
        extension = tmp / "extensions" / "agent-relay.ts"
        fusion = tmp / "skills" / "agent-fusion" / "scripts" / "agent_fusion.py"
        self.assertTrue(targets.write_pi_extension(
            extension,
            Path("/venv/bin/python"),
            tmp / "skills" / "agent-relay" / "scripts" / "agentrelay_hook_shim.py",
            fusion,
        ))
        content = extension.read_text(encoding="utf-8")
        self.assertIn('registerCommand("agent-fusion"', content)
        self.assertIn('fusion(["status", "--json"])', content)
        self.assertIn("state?.delegable", content)
        self.assertIn("return item.label + \" - \" + item.description;", content)
        self.assertIn("查看当前状态", content)
        self.assertIn("检查开关、Commander 最高优先级互斥", content)
        self.assertIn("选择 Provider", content)
        self.assertIn("API、本地或已开启 Beta", content)
        self.assertIn("恢复自动 Provider", content)
        self.assertIn("await ctx.ui.select", content)
        self.assertNotIn(str(fusion), content)
        self.assertIn("AGENTRELAY_FUSION", content)
        self.assertIn('join(VENV, "Scripts", "python.exe")', content)

    def test_installer_manifest_includes_fusion_skill_and_scripts(self):
        installer = load_module("fusion_install_module", PROJECT_ROOT / "scripts" / "installer.py")
        self.assertIn("agent_fusion.py", installer.SCRIPT_FILES)
        self.assertIn("fusion_mode.py", installer.SCRIPT_FILES)
        self.assertIn("api_format_router.py", installer.SCRIPT_FILES)
        self.assertEqual(
            set(installer.FUSION_SCRIPT_FILES),
            {
                "agent_fusion.py",
                "fusion_mode.py",
                "fusion_assist.py",
                "fusion_runner.py",
                "fusion_trace.py",
                "stdio_encoding.py",
            },
        )
        self.assertEqual(installer.FUSION_SKILL_FILES, ("SKILL.md",))

    def test_fusion_installed_scripts_run_outside_the_source_tree(self):
        import shutil

        installer = load_module("fusion_standalone_install", PROJECT_ROOT / "scripts" / "installer.py")
        tmp = Path(tempfile.mkdtemp(prefix="agentrelay-fusion-standalone-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        fusion_scripts = tmp / "skills" / "agent-fusion" / "scripts"
        relay_scripts = tmp / "skills" / "agent-relay" / "scripts"
        fusion_scripts.mkdir(parents=True)
        relay_scripts.mkdir(parents=True)
        for filename in installer.FUSION_SCRIPT_FILES:
            shutil.copy2(PROJECT_ROOT / "scripts" / filename, fusion_scripts / filename)
        for filename in (*installer.SCRIPT_FILES, *installer.CONFIG_FILES):
            source = PROJECT_ROOT / "scripts" / filename
            if source.is_file():
                shutil.copy2(source, relay_scripts / filename)

        env = os.environ.copy()
        env["CODEX_HOME"] = str(tmp)
        env.pop("PYTHONPATH", None)
        result = subprocess.run(
            [
                sys.executable,
                str(fusion_scripts / "agent_fusion.py"),
                "status",
                "--json",
            ],
            cwd=tmp,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        line = next(
            item for item in result.stdout.splitlines()
            if item.startswith("AGENT_FUSION_RESULT=")
        )
        payload = json.loads(line.removeprefix("AGENT_FUSION_RESULT="))
        self.assertEqual(payload["status"], "success")
        self.assertEqual(payload["state"]["reason"], "FUSION_PROVIDER_NOT_CONFIGURED")

    def test_orchestrator_guards_both_commander_entry_points(self):
        auto_source = inspect.getsource(Orchestrator.run_commander_auto)
        process_source = inspect.getsource(Orchestrator.run_commander_processes)
        self.assertIn("with fusion_commander_lock(task_id):", auto_source)
        self.assertIn("with fusion_commander_lock(task_id):", process_source)
        for source in (auto_source, process_source):
            assign = source.index("self._assign_fusion_takeover(task_id, agents)")
            takeover_run = source.index("runtime.run_processes(\n                        takeover_agents")
            main_run = source.index("runtime.run_processes(agents, command_factory")
            finalize = source.index(
                "takeover = self._finalize_fusion_takeover(",
                main_run,
            )
            self.assertLess(assign, takeover_run)
            self.assertLess(takeover_run, main_run)
            self.assertLess(main_run, finalize)


if __name__ == "__main__":
    unittest.main()
