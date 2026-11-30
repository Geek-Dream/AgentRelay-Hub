import importlib.util
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch


TRACKER_PATH = Path(__file__).resolve().parents[1] / "hooks" / "agent_relay_tracker.py"


def load_tracker(codex_home):
    with patch.dict(os.environ, {"CODEX_HOME": str(codex_home)}):
        spec = importlib.util.spec_from_file_location(
            f"agent_relay_tracker_escalation_{id(codex_home)}",
            TRACKER_PATH,
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module


class RelayEscalationTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.tracker = load_tracker(self.root)

    def tearDown(self):
        self.temporary.cleanup()

    def make_state(self, **overrides):
        state = self.tracker.default_state(
            session_id="escalation-test",
            agent_id="default",
        )
        state.update({
            "problem_active": True,
            "problem_id": "problem-1",
            "initial_prompt": "问题A",
            "last_prompt": "问题A",
            "retry_count": 3,
            "failed_tool_call_count": 3,
            "effective_time_seconds": 300.0,
            "relay_signal_count": 0,
        })
        state.update(overrides)
        return state

    def emit(self, state, hook_event_name="PostToolUse", now=1000):
        output = io.StringIO()
        with patch.object(self.tracker, "now_ts", return_value=now), redirect_stdout(output):
            emitted = self.tracker.emit_relay_trigger(
                state,
                hook_event_name=hook_event_name,
            )
        return emitted, output.getvalue()

    def configure_web_provider(self, enable_beta=True):
        manager = self.tracker.load_forced_relay_config_manager()
        self.assertIsNotNone(manager)
        manager.save_config({
            "web_assist": {"enabled": enable_beta},
            "default_provider": "deepseek-web",
            "web_providers": [{
                "id": "deepseek-web",
                "base_url": "https://chat.deepseek.com/",
                "enabled": True,
            }],
        }, self.root)

    def test_first_signal_emitted_at_threshold(self):
        state = self.make_state()
        emitted, raw = self.emit(state, now=1000)
        self.assertTrue(emitted)
        self.assertEqual(state["relay_signal_count"], 1)
        self.assertEqual(state["relay_last_signal_at"], 1000)
        self.assertEqual(state["relay_signal_retry_count"], 3)
        payload = json.loads(raw)
        self.assertIn("候选求援提醒", payload["hookSpecificOutput"]["additionalContext"])

    def test_second_signal_waits_ten_minutes(self):
        # 只过了 599 秒：不升级
        state = self.make_state(
            relay_signal_count=1,
            relay_last_signal_at=1000 - 599,
            relay_signal_retry_count=3,
        )
        with patch.object(self.tracker, "now_ts", return_value=1000):
            conditions = self.tracker.get_trigger_conditions(state)
        self.assertFalse(conditions["should_trigger"])

        # 满 600 秒且 retry 仍在涨：发出第 2 次
        state["retry_count"] = 5
        state["relay_last_signal_at"] = 1000 - 600
        with patch.object(self.tracker, "now_ts", return_value=1000):
            conditions = self.tracker.get_trigger_conditions(state)
        self.assertTrue(conditions["should_trigger"])
        self.assertTrue(conditions["escalation_due"])

        emitted, raw = self.emit(state, now=1000)
        self.assertTrue(emitted)
        self.assertEqual(state["relay_signal_count"], 2)
        self.assertIn("第 2 次求援提醒", raw)

    def test_escalation_skipped_when_retry_regressed(self):
        # retry 从提醒时的 5 回落到 2，说明模型已经换方向取得进展，不打扰
        state = self.make_state(
            retry_count=2,
            relay_signal_count=1,
            relay_last_signal_at=1000 - 700,
            relay_signal_retry_count=5,
        )
        with patch.object(self.tracker, "now_ts", return_value=1000):
            conditions = self.tracker.get_trigger_conditions(state)
        self.assertFalse(conditions["should_trigger"])
        self.assertFalse(conditions["escalation_due"])

    def test_third_signal_after_five_minutes(self):
        state = self.make_state(
            retry_count=8,
            relay_signal_count=2,
            relay_last_signal_at=1000 - 300,
            relay_signal_retry_count=5,
        )
        emitted, raw = self.emit(state, now=1000)
        self.assertTrue(emitted)
        self.assertEqual(state["relay_signal_count"], 3)
        self.assertIn("第 3 次求援提醒", raw)
        self.assertIn("强制执行", raw)

    def test_force_after_third_signal_plus_five_minutes(self):
        state = self.make_state(
            retry_count=12,
            relay_signal_count=3,
            relay_last_signal_at=1000 - 300,
            relay_signal_retry_count=8,
        )
        self.configure_web_provider()

        script = (
            self.root
            / "skills" / "agent-relay" / "scripts" / "agent_relay.py"
        )
        script.parent.mkdir(parents=True, exist_ok=True)
        script.write_text("# fake relay script\n", encoding="utf-8")
        python = self.root / "agentrelay-env" / "bin" / "python"
        python.parent.mkdir(parents=True, exist_ok=True)
        python.write_text("# fake python\n", encoding="utf-8")

        process = unittest.mock.Mock()
        process.pid = 4242
        with patch.object(self.tracker.subprocess, "Popen", return_value=process) as popen:
            emitted, raw = self.emit(state, now=1000)

        self.assertTrue(emitted)
        self.assertFalse(popen.called, "Hook 不得自动调用外部模型")
        self.assertEqual(state["relay_force_state"], "handed_to_agent")
        self.assertNotIn("强制执行已启动", raw)
        self.assertIn("不会代为调用外部模型", raw)

    def test_force_handed_to_agent_only_once(self):
        state = self.make_state(
            retry_count=12,
            relay_signal_count=3,
            relay_last_signal_at=1000 - 900,
            relay_signal_retry_count=8,
            relay_force_state="handed_to_agent",
        )
        with patch.object(self.tracker.subprocess, "Popen") as popen:
            with patch.object(self.tracker, "now_ts", return_value=1000):
                conditions = self.tracker.get_trigger_conditions(state)
            self.assertFalse(conditions["force_due"])
            emitted, _ = self.emit(state, now=1000)
        self.assertFalse(popen.called)
        self.assertFalse(emitted)

    def test_delivery_injects_result_and_stops_escalation(self):
        state = self.make_state(
            retry_count=12,
            relay_signal_count=3,
            relay_last_signal_at=1000 - 900,
            relay_signal_retry_count=8,
            relay_force_state="launched",
        )
        out_file, pid_file = self.tracker.forced_relay_artifacts("problem-1")
        out_file.parent.mkdir(parents=True, exist_ok=True)
        out_file.write_text("建议：改用 applypatch 写入文件。\n", encoding="utf-8")
        pid_file.write_text("4242", encoding="utf-8")

        with patch.object(self.tracker, "pid_alive", return_value=False):
            emitted, raw = self.emit(state, now=1000)

        self.assertTrue(emitted)
        self.assertIn("强制执行结果", raw)
        self.assertIn("改用 applypatch", raw)
        self.assertEqual(state["relay_force_state"], "delivered")
        self.assertTrue(state["relay_triggered"])
        self.assertEqual(state["relay_last_reason"], "forced")

        # 只投递一次：再次调用不再输出
        with patch.object(self.tracker, "pid_alive", return_value=False):
            emitted_again, _ = self.emit(state, now=1001)
        self.assertFalse(emitted_again)

    def test_no_escalation_after_relay_triggered(self):
        state = self.make_state(
            retry_count=12,
            relay_triggered=True,
            relay_signal_count=1,
            relay_last_signal_at=1000 - 900,
            relay_signal_retry_count=3,
        )
        with patch.object(self.tracker, "now_ts", return_value=1000):
            conditions = self.tracker.get_trigger_conditions(state)
        self.assertFalse(conditions["should_trigger"])
        self.assertFalse(conditions["force_due"])

    def test_no_escalation_when_problem_inactive(self):
        state = self.make_state(
            problem_active=False,
            relay_signal_count=2,
            relay_last_signal_at=1000 - 900,
            relay_signal_retry_count=3,
        )
        with patch.object(self.tracker, "now_ts", return_value=1000):
            conditions = self.tracker.get_trigger_conditions(state)
        self.assertFalse(conditions["should_trigger"])
        self.assertFalse(conditions["force_due"])

    def test_stop_event_blocks_with_a_hands_off_notice(self):
        state = self.make_state(
            retry_count=12,
            relay_signal_count=3,
            relay_last_signal_at=1000 - 300,
            relay_signal_retry_count=8,
        )
        self.configure_web_provider()
        script = (
            self.root
            / "skills" / "agent-relay" / "scripts" / "agent_relay.py"
        )
        script.parent.mkdir(parents=True, exist_ok=True)
        script.write_text("# fake relay script\n", encoding="utf-8")

        process = unittest.mock.Mock()
        process.pid = 4343
        with patch.object(self.tracker.subprocess, "Popen", return_value=process) as popen:
            emitted, raw = self.emit(state, hook_event_name="Stop", now=1000)

        self.assertTrue(emitted)
        self.assertFalse(popen.called)
        payload = json.loads(raw)
        self.assertEqual(payload["decision"], "block")
        self.assertIn("不会代为调用外部模型", payload["reason"])

    def test_force_hands_off_once_and_stops_asking(self):
        """Repeated escalation must not nag: one hands-off notice, then quiet."""
        state = self.make_state(
            retry_count=12,
            relay_signal_count=3,
            relay_last_signal_at=1000 - 300,
            relay_signal_retry_count=8,
        )
        with patch.object(self.tracker.subprocess, "Popen") as popen:
            emitted, raw = self.emit(state, now=1000)
            self.assertTrue(emitted)
            self.assertIn("不会代为调用外部模型", raw)
            self.assertEqual(state["relay_force_state"], "handed_to_agent")
            self.assertFalse(popen.called)

            emitted_again, _ = self.emit(state, now=1001)
            self.assertFalse(emitted_again, "交接后不再重复催办")
            self.assertFalse(popen.called)

            self.configure_web_provider()
            emitted_after_config, _ = self.emit(state, now=1002)
        self.assertFalse(emitted_after_config)
        self.assertFalse(popen.called, "配好 Provider 也不得自动外发")

    def test_force_never_opens_a_browser_regardless_of_beta(self):
        """Beta opt-in is irrelevant now: the Hook never sends anything out."""
        for beta in (False, True):
            with self.subTest(beta=beta):
                self.configure_web_provider(enable_beta=beta)
                state = self.make_state(
                    retry_count=12,
                    relay_signal_count=3,
                    relay_last_signal_at=1000 - 300,
                    relay_signal_retry_count=8,
                )
                with patch.object(self.tracker.subprocess, "Popen") as popen:
                    emitted, raw = self.emit(state, now=1000)
                self.assertTrue(emitted)
                self.assertFalse(popen.called)
                self.assertIn("不会代为调用外部模型", raw)
                self.assertEqual(state["relay_force_state"], "handed_to_agent")

    def test_forced_relay_config_manager_loads_without_a_preseeded_sys_path(self):
        """The loader must work on its own, not because another test ran first.

        config_manager imports its siblings by bare name (voice_mode), so
        loading it as a standalone module only worked when some earlier test
        had already put ``scripts/`` on sys.path. Running this file alone
        proved it: every forced-relay test failed before.
        """
        import sys

        saved = list(sys.path)
        try:
            sys.path[:] = [p for p in sys.path if not p.rstrip("/").endswith("/scripts")]
            manager = self.tracker.load_forced_relay_config_manager()
            self.assertIsNotNone(manager, "独立加载 config_manager 失败")
            manager.save_config({"web_assist": {"enabled": True}}, self.root)
        finally:
            sys.path[:] = saved
        self.assertTrue(manager.config_path(self.root).is_file())

    def test_force_never_sends_the_prompt_to_an_external_model(self):
        """The third reminder may ask, but must not upload the user's prompt.

        Auto-escalation used to spawn agent_relay.py with the raw prompt as an
        argument, publishing it without the user or the agent agreeing.
        """
        state = self.make_state(
            retry_count=12,
            relay_signal_count=3,
            relay_last_signal_at=1000 - 300,
            relay_signal_retry_count=8,
        )
        self.configure_web_provider()
        script = self.root / "skills" / "agent-relay" / "scripts" / "agent_relay.py"
        script.parent.mkdir(parents=True, exist_ok=True)
        script.write_text("# fake relay script\n", encoding="utf-8")

        with patch.object(self.tracker.subprocess, "Popen") as popen:
            popen.return_value.pid = 4242
            emitted, raw = self.emit(state, now=1000)
        self.assertTrue(emitted, "提醒本身仍应发出")
        self.assertFalse(popen.called, "不得自动调用外部模型")
        self.assertNotIn("强制执行已启动", raw)
        self.assertNotEqual(state.get("relay_force_state"), "launched")


if __name__ == "__main__":
    unittest.main()
