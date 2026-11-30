import sys
import unittest
from pathlib import Path
from unittest import mock


PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from scripts import desktop_notify  # noqa: E402
from scripts import orchestrator_core  # noqa: E402
from scripts.orchestrator_core import ConfirmationCard, Orchestrator  # noqa: E402


class CommanderNotificationTests(unittest.TestCase):
    def exercise_native_review(self, config, *, failure=None):
        orchestrator = Orchestrator()
        orchestrator.confirmations.create(ConfirmationCard(
            "review-42", "enable_commander", (), (), "approved",
        ))
        with mock.patch.object(orchestrator_core, "load_config", return_value=config), \
             mock.patch.dict(orchestrator_core.os.environ, {"AGENTRELAY_COMMANDER_ENABLED": "1"}), \
             mock.patch("scripts.config_manager.apply_config_to_environment"), \
             mock.patch("scripts.research_commander.codex_cli_available", return_value=True), \
             mock.patch("scripts.commander_provider_call._profiles", return_value={}), \
             mock.patch("scripts.research_commander.CommanderRuntime") as runtime_type, \
             mock.patch.object(desktop_notify.subprocess, "run",
                               return_value=mock.Mock(returncode=0)) as run:
            runtime = runtime_type.return_value
            agent = mock.Mock(model_config={}, context=None, status="SUCCESS")
            runtime.create.return_value = agent
            runtime.merge_results.return_value = {"summary": {"status": "completed"}}
            runtime.summarize.return_value = {"status": "completed"}
            runtime.build_merge_plan.return_value = {}
            if failure is not None:
                runtime.run_processes.side_effect = failure
            with mock.patch.object(orchestrator, "_assign_fusion_takeover", return_value={}), \
                 mock.patch.object(orchestrator, "_finalize_fusion_takeover",
                                   return_value={"status": "not_required"}):
                if failure is not None:
                    with self.assertRaises(RuntimeError):
                        orchestrator.run_commander_auto("review-42", "检查改动", "/tmp")
                    return run
                result = orchestrator.run_commander_auto("review-42", "检查改动", "/tmp")
        self.assertEqual(result["status"], "completed")
        return run

    def test_notifications_default_to_disabled(self):
        for config in ({}, {"notifications": {}}, {"notifications": {"review_enabled": False}},
                       {"notifications": None}, None):
            with self.subTest(config=config):
                run = self.exercise_native_review(config)
                run.assert_not_called()

    def test_enabled_review_sends_exactly_one_start_and_one_finish(self):
        run = self.exercise_native_review({"notifications": {"review_enabled": True}})
        self.assertEqual(run.call_count, 2)
        messages = [call.args[0][-1] for call in run.call_args_list]
        self.assertTrue(all("review-42" in message for message in messages))
        self.assertIn("开始", messages[0])
        self.assertIn("完成", messages[1])
        for call in run.call_args_list:
            self.assertEqual(call.kwargs["timeout"], 8)

    def test_needs_review_is_not_reported_as_success(self):
        orchestrator = Orchestrator()
        with mock.patch.object(orchestrator_core, "load_config",
                               return_value={"notifications": {"review_enabled": True}}), \
             mock.patch.object(desktop_notify.subprocess, "run",
                               return_value=mock.Mock(returncode=0)) as run, \
             mock.patch("scripts.research_commander.CommanderRuntime") as runtime_type:
            runtime = runtime_type.return_value
            runtime.create.return_value = mock.Mock(model_config={}, context=None, status="FAILED")
            runtime.merge_results.return_value = {"summary": {"status": "needs_review"}}
            with mock.patch.object(orchestrator, "_assign_fusion_takeover", return_value={}), \
                 mock.patch.object(orchestrator, "_finalize_fusion_takeover",
                                   return_value={"status": "not_required"}):
                result = orchestrator.run_commander_processes(
                    "review-needs-work", "检查改动", "/tmp/runtime", lambda _agent: [], roles=("git-audit",),
                )
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["merged"]["summary"]["status"], "needs_review")
        self.assertIn("需处理", run.call_args_list[-1].args[0][-1])

    def test_failure_has_one_terminal_notification_and_preserves_exception(self):
        run = self.exercise_native_review(
            {"notifications": {"review_enabled": True}}, failure=RuntimeError("review exploded"),
        )
        self.assertEqual(run.call_count, 2)
        self.assertIn("失败", run.call_args_list[-1].args[0][-1])
        self.assertIn("review exploded", run.call_args_list[-1].args[0][-1])

    def test_merge_has_its_own_start_and_finish(self):
        orchestrator = Orchestrator()
        orchestrator.confirmations.create(ConfirmationCard(
            "review-42:merge", "execute", (), (), "approved",
        ))
        with mock.patch.object(orchestrator_core, "load_config",
                               return_value={"notifications": {"review_enabled": True}}), \
             mock.patch.object(desktop_notify.subprocess, "run",
                               return_value=mock.Mock(returncode=0)) as run, \
             mock.patch("scripts.research_commander.CommanderRuntime") as runtime_type:
            runtime = runtime_type.return_value
            runtime.merge_plan_path.read_text.return_value = "{}"
            runtime.apply_merge_plan.return_value = {"status": "merged", "merged_files": []}
            runtime.summarize.return_value = {}
            result = orchestrator.merge_commander_results(
                "review-42", "/tmp", "/tmp/runtime", confirmed=True,
            )
        self.assertEqual(result["status"], "completed")
        self.assertEqual(run.call_count, 2)

    def test_child_completion_cannot_emit_another_notification(self):
        from scripts.research_commander import CommanderRuntime

        runtime = CommanderRuntime(self.id())
        with mock.patch.object(desktop_notify.subprocess, "run") as run:
            runtime.run(mock.Mock(status="PLANNED", result=None), lambda _workspace: "done")
        run.assert_not_called()

    def test_desktop_failure_does_not_change_review_result(self):
        orchestrator = Orchestrator()
        orchestrator.confirmations.create(ConfirmationCard(
            "review-silent", "enable_commander", (), (), "approved",
        ))
        with mock.patch.object(orchestrator_core, "load_config",
                               return_value={"notifications": {"review_enabled": True}}), \
             mock.patch.dict(orchestrator_core.os.environ, {"AGENTRELAY_COMMANDER_ENABLED": "1"}), \
             mock.patch.object(desktop_notify.subprocess, "run", side_effect=OSError("unavailable")), \
             mock.patch("scripts.config_manager.apply_config_to_environment"), \
             mock.patch("scripts.research_commander.codex_cli_available", return_value=True), \
             mock.patch("scripts.commander_provider_call._profiles", return_value={}), \
             mock.patch("scripts.research_commander.CommanderRuntime") as runtime_type:
            runtime = runtime_type.return_value
            runtime.create.return_value = mock.Mock(model_config={}, context=None, status="SUCCESS")
            runtime.merge_results.return_value = {"summary": {"status": "completed"}}
            runtime.summarize.return_value = {"status": "completed"}
            runtime.build_merge_plan.return_value = {}
            with mock.patch.object(orchestrator, "_assign_fusion_takeover", return_value={}), \
                 mock.patch.object(orchestrator, "_finalize_fusion_takeover",
                                   return_value={"status": "not_required"}):
                result = orchestrator.run_commander_auto("review-silent", "检查改动", "/tmp")
        self.assertEqual(result["status"], "completed")


if __name__ == "__main__":
    unittest.main()
