import sys
import json
import os
import threading
import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch
from urllib.request import Request, urlopen


PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))


class SharedConfigServerTests(unittest.TestCase):
    def run_server(self, home, requests):
        from scripts import config_server

        opened = threading.Event()
        location = []
        failures = []

        def serve():
            try:
                config_server.run_web_configurator(
                    home=home, opener=lambda url: (location.append(url), opened.set()),
                )
            except Exception as exc:
                failures.append(exc)

        thread = threading.Thread(target=serve, daemon=True)
        with patch.dict(os.environ, {"CODEX_HOME": str(home)}):
            thread.start()
            self.assertTrue(opened.wait(5), "config server did not start")
            try:
                for path, payload in requests:
                    request = Request(
                        location[0] + path,
                        data=json.dumps(payload).encode("utf-8"),
                        headers={"Content-Type": "application/json"}, method="POST",
                    )
                    with urlopen(request, timeout=5) as response:
                        yield json.loads(response.read().decode("utf-8"))
            finally:
                urlopen(Request(location[0] + "/api/close", data=b"{}", method="POST"), timeout=5).close()
                thread.join(5)
        self.assertFalse(thread.is_alive())
        self.assertEqual(failures, [])
    def test_shared_config_server_is_part_of_the_install_manifest(self):
        """A launcher entry the installer never copies breaks on a fresh machine."""
        from scripts import installer as install
        for name in ("config_server.py", "config_manager.py", "config_web.py"):
            with self.subTest(name=name):
                self.assertIn(name, install.SCRIPT_FILES)
                self.assertTrue((PROJECT_ROOT / "scripts" / name).is_file())

    def test_environment_check_reports_a_broken_probe_instead_of_omitting_it(self):
        """A failing Hook probe must not leave the check list looking all-clear."""
        from scripts import config_server

        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)

            def serve_and_probe():
                results = self.run_server(home, [("/api/environment", {})])
                return list(results)

            from unittest.mock import patch as _patch
            with _patch("scripts.agent_targets.registered_in_config",
                        side_effect=RuntimeError("probe broke")):
                from scripts import config_manager
                config_manager.save_config(
                    {**config_manager.default_config(), "install_targets": ["claude"]}, home,
                )
                checks = serve_and_probe()[0]["checks"]

        failed = [c for c in checks if not c["ok"]]
        self.assertTrue(failed)
        self.assertTrue(any("probe broke" in str(c["detail"]) for c in failed))

    def test_install_compatibility_entry_delegates_to_shared_server(self):
        from scripts import installer as install

        with patch("scripts.config_server.run_web_configurator") as run:
            install.run_web_configurator()
        run.assert_called_once_with(home=install.CODEX_HOME, opener=install.webbrowser.open)

    def test_python_launcher_delegates_to_shared_server(self):
        import runpy

        with patch("scripts.installer.ensure_web_environment") as prepare, \
                patch("scripts.config_server.run_web_configurator") as run:
            runpy.run_path(str(PROJECT_ROOT / "run" / "run.py"), run_name="__main__")
        prepare.assert_called_once_with()
        run.assert_called_once_with()

    def test_desktop_launchers_locate_the_same_python_entry(self):
        for name in ("run.sh", "run.command"):
            self.assertTrue((PROJECT_ROOT / "run" / name).stat().st_mode & 0o111, name)
        for name in ("run.sh", "run.command", "run.bat"):
            with self.subTest(name=name):
                content = (PROJECT_ROOT / "run" / name).read_text(encoding="utf-8")
                self.assertIn("run.py", content)
                if name.endswith(".bat"):
                    self.assertIn("%~dp0", content)
                    self.assertIn("py -3", content)
                else:
                    self.assertIn('dirname', content)
                    self.assertIn('python3', content)

    def test_launchers_are_not_hidden_by_a_global_ignore_rule(self):
        """A global "run" ignore rule must not keep the entry points out of Git."""
        import subprocess
        for name in ("run.py", "run.sh", "run.bat", "run.command"):
            with self.subTest(name=name):
                path = f"run/{name}"
                ignored = subprocess.run(
                    ["git", "check-ignore", "-q", path],
                    cwd=PROJECT_ROOT, check=False,
                )
                self.assertNotEqual(ignored.returncode, 0, f"{path} 仍被忽略规则挡住")
                tracked = subprocess.run(
                    ["git", "ls-files", "--error-unmatch", path],
                    cwd=PROJECT_ROOT, check=False, capture_output=True,
                )
                self.assertEqual(
                    tracked.returncode, 0, f"{path} 未纳入版本库：{tracked.stderr.decode()[:200]}",
                )

    def test_new_api_provider_never_echoes_key_in_http_response(self):
        from scripts import installer as install
        from scripts import config_manager, config_server

        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            opened = threading.Event()
            location = []
            failures = []

            def serve():
                try:
                    config_server.run_web_configurator(
                        home=home, opener=lambda url: (location.append(url), opened.set()),
                    )
                except Exception as exc:  # surfaced by the assertion below
                    failures.append(exc)

            thread = threading.Thread(target=serve, daemon=True)
            with patch.dict(os.environ, {"CODEX_HOME": str(home)}):
                thread.start()
                self.assertTrue(opened.wait(5), "config server did not start")
                try:
                    request = Request(
                        location[0] + "/api/providers",
                        data=json.dumps({"kind": "api", "provider": {
                            "id": "test-api", "name": "Test",
                            "endpoint": "http://127.0.0.1:9/v1", "model": "test",
                            "api_key": "not-a-real-test-secret",
                        }}).encode("utf-8"),
                        headers={"Content-Type": "application/json"}, method="POST",
                    )
                    with urlopen(request, timeout=5) as response:
                        raw = response.read().decode("utf-8")
                    self.assertNotIn("not-a-real-test-secret", raw)
                    payload = json.loads(raw)
                    self.assertTrue(payload["config"]["api_providers"][0]["api_key_configured"])
                    saved = config_manager.load_config(home)
                    self.assertEqual(saved["api_providers"][0]["api_key"], "not-a-real-test-secret")
                    self.assertNotIn(b"not-a-real-test-secret", config_manager.config_path(home).read_bytes())
                finally:
                    urlopen(Request(location[0] + "/api/close", data=b"{}", method="POST"), timeout=5).close()
                    thread.join(5)
            self.assertFalse(thread.is_alive())
            self.assertEqual(failures, [])
    def test_external_model_discovery_redacts_keys_and_import_is_explicit(self):
        import json
        import sqlite3
        from scripts import config_server

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            cc = root / ".cc-switch"
            cc.mkdir()
            connection = sqlite3.connect(cc / "cc-switch.db")
            connection.execute("CREATE TABLE providers (id TEXT,app_type TEXT,name TEXT,settings_config TEXT)")
            connection.execute("INSERT INTO providers VALUES (?,?,?,?)", (
                "fixture", "claude", "Fixture", json.dumps({"env": {
                    "ANTHROPIC_BASE_URL": "https://example.invalid",
                    "ANTHROPIC_MODEL": "fixture-model",
                    "ANTHROPIC_AUTH_TOKEN": "fixture-credential-not-real",
                }}),
            ))
            connection.commit()
            connection.close()
            candidates = config_server._external_model_candidates(root)
            serialized = json.dumps(candidates)
            self.assertEqual(len(candidates), 1)
            self.assertNotIn("fixture-credential-not-real", serialized)
            self.assertNotIn("api_key", serialized)
            provider = config_server._external_provider(candidates[0]["id"], root)
            self.assertEqual(provider["api_key"], "fixture-credential-not-real")
            self.assertEqual(provider["format"], "anthropic")

    def test_profile_requires_consent_and_supports_reviewed_undo(self):
        from scripts import config_server

        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            self.assertFalse(config_server._public_profile(home)["saved"])
            with self.assertRaises(ValueError):
                config_server._save_profile(home, {"address": "测试", "consent": False})
            self.assertFalse(config_server._profile_path(home).exists())
            saved = config_server._save_profile(
                home, {"address": "测试", "style": "简洁", "consent": True},
            )
            self.assertEqual(saved["profile"]["tags"], ["称呼", "表达风格"])
            revised = config_server._save_profile(
                home, {"address": "更新", "style": "简洁", "consent": True}, revise=True,
            )
            self.assertEqual(revised["previous"], saved["profile"]["content"])

    def test_settings_merge_review_notification_and_preserve_profile(self):
        from scripts import config_manager, config_server

        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            config = config_manager.default_config()
            config["notifications"] = {"enabled": True, "review_enabled": False}
            config["voice"] = {"mode": "normal"}
            config_manager.save_config(config, home)
            config_server._save_profile(home, {"address": "测试", "consent": True})
            # Exercise the actual HTTP merge path, including two independent settings.
            results = self.run_server(home, [
                ("/api/settings", {"notifications": {"review_enabled": True}}),
                ("/api/settings", {"notifications": {"enabled": False}, "voice": {"mode": "expert"}}),
            ])
            list(results)
            saved = config_manager.load_config(home)
            self.assertEqual(saved["notifications"], {"enabled": False, "review_enabled": True})
            self.assertEqual(saved["voice"]["mode"], "expert")
            self.assertIn("测试", config_server._profile_path(home).read_text(encoding="utf-8"))
    def test_posix_launcher_from_unicode_space_path_and_other_cwd(self):
        import shutil
        import subprocess

        with tempfile.TemporaryDirectory(prefix="AgentRelay 中文 ") as directory:
            root = Path(directory) / "项目 copy"
            (root / "run").mkdir(parents=True)
            shutil.copyfile(PROJECT_ROOT / "run" / "run.sh", root / "run" / "run.sh")
            (root / "run" / "run.sh").chmod(0o755)
            output = Path(directory) / "result.json"
            (root / "run" / "run.py").write_text(
                "import json, os, sys\nfrom pathlib import Path\n"
                f"Path({str(output)!r}).write_text(json.dumps({{'root':str(Path(__file__).resolve().parents[1]),'cwd':os.getcwd()}}))\n",
                encoding="utf-8",
            )
            result = subprocess.run(
                [str(root / "run" / "run.sh")], cwd=Path(directory),
                text=True, capture_output=True, timeout=30, check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            resolved = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(Path(resolved["root"]), root.resolve())
            self.assertEqual(Path(resolved["cwd"]), Path(directory).resolve())


if __name__ == "__main__":
    unittest.main()
