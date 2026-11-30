"""并发写入：同一份状态被多个 Hook / 线程同时写时不得丢文件。"""

import importlib
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

CONCURRENCY = 40


class ConcurrentWriteTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)

    def race(self, writer):
        """Run the same writer from many threads and report every exception."""
        errors = []

        def run(index):
            try:
                writer(index)
            except BaseException as exc:  # noqa: BLE001 - the test reports it
                errors.append(f"{type(exc).__name__}: {exc}")

        threads = [threading.Thread(target=run, args=(i,)) for i in range(CONCURRENCY)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(30)
        return errors

    def assert_written(self, path, errors):
        self.assertEqual(errors, [], f"并发写入失败 {len(errors)}/{CONCURRENCY}")
        value = json.loads(path.read_text(encoding="utf-8"))
        self.assertIsInstance(value, dict)
        self.assertFalse(list(path.parent.glob("*.tmp")), "临时文件必须清理干净")

    # ---- 每处状态写入各一条，失败即证明仍在用固定临时文件名 ----

    def test_tracker_state_write_survives_concurrency(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "concurrent_tracker", PROJECT_ROOT / "hooks" / "agent_relay_tracker.py",
        )
        tracker = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(tracker)
        path = self.root / "tracker" / "state.json"
        errors = self.race(lambda i: tracker.atomic_write_json(path, {"n": i}))
        self.assert_written(path, errors)

    def test_voice_mode_write_survives_concurrency(self):
        from scripts import voice_mode
        home = self.root / "voice"
        errors = self.race(lambda i: voice_mode._standalone_write("normal", home=home))
        self.assert_written(home / "voice_mode.json", errors)

    def test_approval_policy_write_survives_concurrency(self):
        from scripts import approval_policy
        home = self.root / "policy"
        errors = self.race(lambda i: approval_policy.save_policy(home, "standard"))
        self.assert_written(approval_policy.policy_path(home), errors)

    def test_app_close_policy_write_survives_concurrency(self):
        from scripts import app_close_policy
        home = self.root / "appclose"
        errors = self.race(
            lambda i: app_close_policy._save_permissions(home, {"apps": [str(i)]})
        )
        self.assert_written(app_close_policy.permission_path(home), errors)

    def test_fusion_assist_write_survives_concurrency(self):
        from scripts import fusion_assist
        home = self.root / "fusion"
        errors = self.race(
            lambda i: fusion_assist.write_state(home, "session", {"n": i})
        )
        self.assert_written(fusion_assist.session_path(home, "session"), errors)

    def test_model_router_write_survives_concurrency(self):
        from scripts.model_router import ProviderRouteMemory
        path = self.root / "router" / "routes.json"
        errors = self.race(lambda i: ProviderRouteMemory(path)._write({"n": i}))
        self.assert_written(path, errors)

    def test_orchestrator_card_write_survives_concurrency(self):
        from scripts import orchestrator_core
        directory = self.root / "cards"
        store = orchestrator_core.ConfirmationStore(directory)
        card = orchestrator_core.ConfirmationCard(
            task_id="task", action="edit", scope="single", acceptance_criteria=[],
        )
        errors = self.race(lambda i: store._persist(card))
        path = directory / orchestrator_core.task_filename("task")
        self.assert_written(path, errors)

    def test_shared_writer_rejects_a_bad_value_without_leaving_temp_files(self):
        from scripts import json_write
        path = self.root / "shared" / "value.json"
        with self.assertRaises(TypeError):
            json_write.atomic_write_json(path, {"bad": object()})
        self.assertFalse(path.exists())
        self.assertFalse(list(path.parent.glob("*.tmp")))