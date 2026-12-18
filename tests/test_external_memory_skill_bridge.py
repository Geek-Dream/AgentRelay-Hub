#!/usr/bin/env python3
"""验证 AgentRelay 与外部独立记忆 Skill（adaptive-voice）解耦与桥接联动。"""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import install as root_install  # noqa: E402
from scripts import memory_skill_bridge, new_config_web  # noqa: E402


class ExternalMemoryBridgeTests(unittest.TestCase):
    def test_choose_mode_shows_option_3_only_when_memory_skill_installed(self) -> None:
        # 未装记忆 Skill：输入 3 被拒绝，输入 2 返回 modify
        seq = iter(["3", "2"])
        res_without = root_install._choose_mode(True, input_fn=lambda _: next(seq), has_memory_skill=False)
        self.assertEqual(res_without, "modify")

        # 已装记忆 Skill：输入 3 返回 memory_config
        res_with = root_install._choose_mode(True, input_fn=lambda _: "3", has_memory_skill=True)
        self.assertEqual(res_with, "memory_config")

    def test_manifest_status_detection(self) -> None:
        with TemporaryDirectory() as tmp:
            fake_home = Path(tmp)
            st0 = memory_skill_bridge.get_skill_status(home=fake_home)
            self.assertFalse(st0["installed"])

            mp = fake_home / ".local-assistant" / "memory_plugin_manifest.json"
            mp.parent.mkdir(parents=True, exist_ok=True)
            mp.write_text(
                json.dumps({
                    "installed": True,
                    "write_enabled": True,
                    "read_enabled": True,
                    "storage_dir": str(fake_home / ".local-assistant" / "core"),
                    "targets": ["claude", "codex"],
                    "version": "2.0.0",
                }),
                encoding="utf-8",
            )
            st1 = memory_skill_bridge.get_skill_status(home=fake_home)
            self.assertTrue(st1["installed"])
            self.assertTrue(st1["write_enabled"])
            self.assertEqual(st1["targets"], ["claude", "codex"])

    def test_web_console_renders_external_memory_card_and_remove_modal(self) -> None:
        html = new_config_web.render({
            "config_mode": "existing",
            "wizard_enabled": False,
            "api_providers": [],
            "local_providers": [],
            "web_providers": [],
            "fusion": {},
            "commander": {},
            "messages": {},
            "peers": [],
        })
        self.assertIn("ext-mem-card", html)
        self.assertIn("ext-mem-remove-modal", html)
        self.assertIn("保留读取", html)
        self.assertIn("彻底根除", html)
        self.assertIn("view-memory", html)
        self.assertIn("ext-mem-iframe", html)
        # 确认 AgentRelay 已不包含旧的内置 memory_web 逻辑
        self.assertNotIn("/api/memory/trash/purge", html)

    def test_embedded_memory_server_starts_serves_and_shuts_down(self) -> None:
        import urllib.request

        if memory_skill_bridge.find_memory_skill_repo() is None:
            self.skipTest("local adaptive-voice repo not present")
        srv, embed_url = memory_skill_bridge.start_embedded_memory_server()
        self.assertIsNotNone(srv)
        self.assertIn("?embed=1", embed_url)
        try:
            body = urllib.request.urlopen(embed_url, timeout=5).read().decode("utf-8")
            self.assertIn("Adaptive Memory", body)
            self.assertIn("gear-btn", body)
            self.assertIn("setup-modal", body)
            self.assertIn("neural-svg", body)
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    unittest.main()
