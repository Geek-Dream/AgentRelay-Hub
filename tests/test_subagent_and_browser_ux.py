import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts import agentrelay_mcp, approval_policy, config_manager, installer  # noqa: E402


class AgentRelayMCPTests(unittest.TestCase):
    def test_mcp_script_is_in_install_manifest(self):
        self.assertIn("agentrelay_mcp.py", installer.SCRIPT_FILES)
        self.assertTrue((PROJECT_ROOT / "scripts" / "agentrelay_mcp.py").is_file())

    def test_initialize_and_tools_list_expose_fusion_and_commander(self):
        init_resp = agentrelay_mcp.handle_jsonrpc_message({
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {"protocolVersion": "2024-11-05"},
        })
        self.assertEqual(init_resp["id"], 1)
        self.assertEqual(init_resp["result"]["serverInfo"]["name"], "agentrelay")

        list_resp = agentrelay_mcp.handle_jsonrpc_message({
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/list",
        })
        names = {tool["name"] for tool in list_resp["result"]["tools"]}
        self.assertEqual(
            names,
            {
                "agentrelay_fusion_status",
                "agentrelay_fusion_delegate",
                "agentrelay_commander_start",
                "agentrelay_commander_merge",
                "agentrelay_peer_list",
                "agentrelay_peer_ask",
                "agentrelay_peer_reply",
            },
        )

    def test_fusion_status_and_commander_recursion_guard(self):
        with tempfile.TemporaryDirectory() as tmp:
            resp = agentrelay_mcp.handle_jsonrpc_message({
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "agentrelay_fusion_status", "arguments": {"home": tmp}},
            })
            self.assertFalse(resp["result"]["isError"])
            payload = json.loads(resp["result"]["content"][0]["text"])
            self.assertTrue(payload["ok"])
            self.assertFalse(payload["state"]["delegable"])

        with mock.patch.dict(os.environ, {"AGENTRELAY_COMMANDER_CHILD": "1"}):
            blocked = agentrelay_mcp.dispatch_tool(
                "agentrelay_commander_start",
                {"request": "并行处理", "workspace": str(PROJECT_ROOT)},
            )
            self.assertFalse(blocked["ok"])
            self.assertEqual(blocked["error"], "COMMANDER_RECURSION_DENIED")

    def test_stdio_supports_both_jsonl_and_content_length_framing(self):
        script = str(PROJECT_ROOT / "scripts" / "agentrelay_mcp.py")
        req1 = json.dumps({"jsonrpc": "2.0", "id": 10, "method": "ping"}) + "\n"
        completed = subprocess.run(
            [sys.executable, "-X", "utf8", script],
            input=req1,
            text=True,
            capture_output=True,
            timeout=15,
            check=False,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(json.loads(completed.stdout.strip())["id"], 10)

        body = json.dumps({"jsonrpc": "2.0", "id": 11, "method": "tools/list"}).encode("utf-8")
        framed = f"Content-Length: {len(body)}\r\n\r\n".encode("ascii") + body
        completed2 = subprocess.run(
            [sys.executable, "-X", "utf8", script],
            input=framed,
            capture_output=True,
            timeout=15,
            check=False,
        )
        self.assertEqual(completed2.returncode, 0, completed2.stderr)
        self.assertIn(b"Content-Length:", completed2.stdout)
        self.assertIn(b"agentrelay_fusion_delegate", completed2.stdout)

    def test_register_mcp_config_preserves_existing_servers_and_is_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "mcp_config.json"
            cfg.write_text(
                json.dumps({"mcpServers": {"other": {"command": "node", "args": ["a.js"]}}}),
                encoding="utf-8",
            )
            entry = {"command": "/venv/bin/python", "args": ["-X", "utf8", "/x/agentrelay_mcp.py"]}
            self.assertTrue(agentrelay_mcp.register_mcp_config(cfg, entry))
            self.assertFalse(agentrelay_mcp.register_mcp_config(cfg, entry))
            saved = json.loads(cfg.read_text(encoding="utf-8"))
            self.assertIn("other", saved["mcpServers"])
            self.assertEqual(saved["mcpServers"]["agentrelay"], entry)

    def test_peer_ask_live_cli_antigravity_and_claude_with_audit_and_guards(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            # 1. 关闭总开关时明确拒绝
            cfg = config_manager.default_config()
            cfg["messages"] = {"enabled": False, "live_invoke": True}
            config_manager.save_config(cfg, home)
            disabled = agentrelay_mcp.dispatch_tool("agentrelay_peer_ask", {
                "target": "antigravity",
                "goal": "复核鉴权逻辑",
                "question": "检查 token 过期判断",
                "review_reason": "需要交叉复核",
                "home": str(home),
            })
            self.assertFalse(disabled["ok"])
            self.assertEqual(disabled["error"], "MESSAGES_DISABLED")

            # 2. 开启总开关后，实时调用 agy CLI 拿回回复并归档到消息总线
            cfg["messages"] = {"enabled": True, "live_invoke": True}
            config_manager.save_config(cfg, home)
            fake_completed = subprocess.CompletedProcess(
                args=["agy", "-p", "..."],
                returncode=0,
                stdout="交叉复核结论：token 过期边界处理正确。",
                stderr="",
            )
            with mock.patch.object(agentrelay_mcp, "_available_peer_clis", return_value={"antigravity": "/usr/local/bin/agy"}), \
                    mock.patch.object(agentrelay_mcp.subprocess, "run", return_value=fake_completed) as run_mock:
                result = agentrelay_mcp.dispatch_tool("agentrelay_peer_ask", {
                    "target": "antigravity:conv-88",
                    "goal": "复核鉴权逻辑",
                    "question": "检查 token 过期判断",
                    "review_reason": "需要交叉复核",
                    "workspace": str(PROJECT_ROOT),
                    "sender": "claude:ses-1",
                    "home": str(home),
                })
            self.assertTrue(result["ok"], result)
            self.assertEqual(result["mode"], "live_cli")
            self.assertTrue(result["session_resumed"])
            self.assertIn("交叉复核结论", result["answer"])
            called_cmd = run_mock.call_args.args[0]
            self.assertEqual(called_cmd[:3], ["/usr/local/bin/agy", "-r", "conv-88"])
            self.assertEqual(run_mock.call_args.kwargs["env"]["AGENTRELAY_PEER_DEPTH"], "1")

            # 3. 递归深度超限被阻止
            with mock.patch.dict(os.environ, {"AGENTRELAY_PEER_DEPTH": "2"}):
                loop_blocked = agentrelay_mcp.dispatch_tool("agentrelay_peer_ask", {
                    "target": "claude",
                    "goal": "复核",
                    "question": "问题",
                    "review_reason": "原因",
                    "home": str(home),
                })
            self.assertFalse(loop_blocked["ok"])
            self.assertEqual(loop_blocked["error"], "PEER_RECURSION_LIMIT")

    def test_hook_fixes_skill_diet_installer_fallback_and_wizard_ui(self):
        from hooks import agent_relay_hook
        from scripts import new_config_server, new_config_web

        # SessionStart valid_hook_output 放行
        self.assertTrue(agent_relay_hook.valid_hook_output(
            json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": "hello"}}),
            event_name="SessionStart",
        ))

        # SKILL 瘦身与核心业务语义完整性检查（减负不能丢核心含义）
        relay_text = (PROJECT_ROOT / "skills" / "agent-relay" / "SKILL.md").read_text(encoding="utf-8")
        fusion_text = (PROJECT_ROOT / "skills" / "agent-fusion" / "SKILL.md").read_text(encoding="utf-8")
        relay_lines = relay_text.splitlines()
        fusion_lines = fusion_text.splitlines()
        self.assertLessEqual(len(relay_lines), 120)
        self.assertLessEqual(len(fusion_lines), 100)
        for must_have in (
            "五栏确认卡", "语义审批桥", "严格边界", "不是用户授权", "SendMessage",
            "后台无头浏览器", "RED", "GREEN", "本地归档", "Windows PowerShell",
        ):
            self.assertIn(must_have, relay_text, f"agent-relay/SKILL.md 缺少核心语义：{must_have}")
        for must_have in (
            "Commander", "FUSION_PROVIDER_BUSY", "熔断", "readonly", "coding",
            "脱敏", "handoff_path", "Windows PowerShell",
        ):
            self.assertIn(must_have, fusion_text, f"agent-fusion/SKILL.md 缺少核心语义：{must_have}")
        self.assertTrue((PROJECT_ROOT / "skills" / "agent-relay" / "references" / "advanced-rules.md").is_file())
        self.assertIn("advanced-rules.md", installer.REFERENCE_FILES)

        # Windows 跨平台 .cmd 包装器与多行 prompt 折叠兼容
        win_cmds = agentrelay_mcp._live_peer_commands(
            "claude",
            r"C:\Users\Test User\AppData\Roaming\npm\claude.cmd",
            "第一行目标\n第二行问题",
            r"C:\Users\Test User\repo",
            session_id="ses-win",
            platform_name="nt",
        )
        self.assertEqual(win_cmds[0][1:4], ["/d", "/s", "/c"])
        self.assertNotIn("\n", win_cmds[0][4])
        self.assertIn("第一行目标 | 第二行问题", win_cmds[0][4])
        # macOS 主路径保持原样多行 UTF-8 argv
        mac_cmds = agentrelay_mcp._live_peer_commands(
            "antigravity",
            "/usr/local/bin/agy",
            "第一行\n第二行",
            "/tmp/repo",
            session_id="conv-1",
            platform_name="posix",
        )
        self.assertEqual(mac_cmds[0][:3], ["/usr/local/bin/agy", "-r", "conv-1"])
        self.assertIn("第一行\n第二行", mac_cmds[0][4])

        # 安装器跳过/降级 Chromium 下载不崩
        with mock.patch.dict(os.environ, {"AGENTRELAY_SKIP_BROWSER": "1"}):
            self.assertFalse(installer.install_and_verify_chromium(optional=True))
        with mock.patch.object(installer, "run_checked", side_effect=installer.InstallError("win network blocked")):
            self.assertFalse(installer.install_and_verify_chromium(optional=True))

        # 新配置页包含分步向导（含跳过与跳出）和跨 Agent 协作开关
        with tempfile.TemporaryDirectory() as tmp:
            page = new_config_server._page(Path(tmp), wizard=True)
            for token in (
                'id="wizard-bar"',
                'id="wizard-skip-button"',
                'id="wizard-exit-button"',
                'id="messages-enabled"',
                'id="messages-live"',
                'id="register-mcp-antigravity"',
                'id="register-mcp-claude"',
            ):
                self.assertIn(token, page)
            cfg = config_manager.default_config()
            new_config_server._settings(cfg, {"messages": {"enabled": False, "live_invoke": False}})
            self.assertFalse(cfg["messages"]["enabled"])
            self.assertFalse(cfg["messages"]["live_invoke"])


class BrowserReadonlyReuseAndSubagentHintTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="agentrelay-ux-")
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)
        hooks_dir = self.home / "hooks"
        hooks_dir.mkdir(parents=True)
        for name in ("agent_relay_hook.py", "agent_relay_tracker.py"):
            shutil.copy2(PROJECT_ROOT / "hooks" / name, hooks_dir / name)
        scripts_dir = self.home / "skills" / "agent-relay" / "scripts"
        scripts_dir.mkdir(parents=True)
        for name in (
            "agent_relay_runtime.py",
            "approval_policy.py",
            "automation_consent.py",
            "browser_interaction_policy.py",
            "card_render.py",
            "change_contract.py",
            "config_manager.py",
            "deletion_policy.py",
            "delivery_audit.py",
            "desktop_notify.py",
            "fusion_assist.py",
            "fusion_mode.py",
            "fusion_trace.py",
            "json_write.py",
            "model_router.py",
            "page_verification.py",
            "profile_memory.py",
            "provider_leases.py",
            "stdio_encoding.py",
            "voice_mode.py",
            "web_session_pool.py",
        ):
            shutil.copy2(PROJECT_ROOT / "scripts" / name, scripts_dir / name)
        self.hook = hooks_dir / "agent_relay_hook.py"
        self.tracker = hooks_dir / "agent_relay_tracker.py"
        self.env = {
            **os.environ,
            "CODEX_HOME": str(self.home),
            "AGENTRELAY_SCRIPTS": str(scripts_dir),
            "AGENTRELAY_MESSAGES": "off",
        }

    def run_hook(self, payload: dict) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, "-X", "utf8", str(self.hook)],
            input=json.dumps(payload, ensure_ascii=False),
            text=True,
            encoding="utf-8",
            errors="replace",
            capture_output=True,
            timeout=15,
            check=False,
            env=self.env,
        )

    def test_background_readonly_browser_screenshot_is_reused_in_same_session(self):
        session = "browser-bg-reuse"
        shot1 = {
            "hook_event_name": "PreToolUse",
            "session_id": session,
            "cwd": str(PROJECT_ROOT),
            "tool_name": "exec_command",
            "tool_input": {"cmd": "python browse.py screenshot https://example.com/a"},
            "tool_use_id": "shot-1",
        }
        first = self.run_hook(shot1)
        self.assertEqual(first.returncode, 0, first.stderr)
        first_out = json.loads(first.stdout)["hookSpecificOutput"]
        self.assertEqual(first_out["permissionDecision"], "deny")
        self.assertIn("后台无感运行", first_out["permissionDecisionReason"])

        # User picks background mode once.
        prompt = self.run_hook({
            "hook_event_name": "UserPromptSubmit",
            "session_id": session,
            "cwd": str(PROJECT_ROOT),
            "prompt": "后台无感运行",
        })
        self.assertEqual(prompt.returncode, 0, prompt.stderr)
        ctx = json.loads(prompt.stdout)["hookSpecificOutput"]["additionalContext"]
        import re
        source_hash = re.search(r"--source-sha256\s+([0-9a-f]+)", ctx).group(1)
        request_id = re.search(r"--request-id\s+([0-9a-f]+)", ctx).group(1)
        approved = subprocess.run(
            [
                sys.executable, "-X", "utf8", str(self.tracker),
                "authorize-browser-interaction",
                "--session", session,
                "--source-sha256", source_hash,
                "--request-id", request_id,
                "--mode", "background",
            ],
            text=True, capture_output=True, timeout=15, check=False, env=self.env,
        )
        self.assertEqual(approved.returncode, 0, approved.stderr)

        # First authorized screenshot passes.
        retry1 = self.run_hook({
            **shot1,
            "tool_input": {"cmd": "python browse.py --interaction-mode background screenshot https://example.com/a"},
            "tool_use_id": "shot-1-retry",
        })
        self.assertEqual(retry1.returncode, 0, retry1.stderr)
        self.assertEqual(retry1.stdout.strip(), "")

        # Second read-only screenshot in the same session reuses background consent without re-asking!
        shot2 = self.run_hook({
            "hook_event_name": "PreToolUse",
            "session_id": session,
            "cwd": str(PROJECT_ROOT),
            "tool_name": "exec_command",
            "tool_input": {"cmd": "python browse.py screenshot https://example.com/b"},
            "tool_use_id": "shot-2",
        })
        self.assertEqual(shot2.returncode, 0, shot2.stderr)
        self.assertEqual(shot2.stdout.strip(), "", "同会话后台只读截图不应再次打断询问")

        # Subsequent background click and multi-click drilldown script also reuse session background consent.
        bg_click = self.run_hook({
            "hook_event_name": "PreToolUse",
            "session_id": session,
            "cwd": str(PROJECT_ROOT),
            "tool_name": "browser_click",
            "tool_input": {"selector": "#drill-tab-1", "interaction_mode": "background"},
            "tool_use_id": "drill-click-1",
        })
        self.assertEqual(bg_click.returncode, 0, bg_click.stderr)
        self.assertEqual(bg_click.stdout.strip(), "", "同会话已选后台后，后台点击下钻不应再次打断询问")

        bg_multi = self.run_hook({
            "hook_event_name": "PreToolUse",
            "session_id": session,
            "cwd": str(PROJECT_ROOT),
            "tool_name": "exec_command",
            "tool_input": {
                "cmd": (
                    "python3 -c \"from playwright.sync_api import sync_playwright; "
                    "page.click('#drill-1'); page.click('#drill-2')\""
                )
            },
            "tool_use_id": "drill-multi-bg",
        })
        self.assertEqual(bg_multi.returncode, 0, bg_multi.stderr)
        self.assertEqual(bg_multi.stdout.strip(), "", "同会话已选后台后，后台批量下钻脚本不应再次拦截")

        # Writing a Playwright script via heredoc does not trigger the browser gate at all.
        write_script = self.run_hook({
            "hook_event_name": "PreToolUse",
            "session_id": "brand-new-session",
            "cwd": str(PROJECT_ROOT),
            "tool_name": "exec_command",
            "tool_input": {
                "cmd": (
                    "cat > /private/tmp/shots_hz.mjs <<'EOF'\n"
                    "import { chromium } from 'playwright';\n"
                    "await chromium.launch({ headless: true });\n"
                    "await page.click('#drill-1');\n"
                    "EOF"
                )
            },
            "tool_use_id": "write-shots-script",
        })
        self.assertEqual(write_script.returncode, 0, write_script.stderr)
        self.assertEqual(write_script.stdout.strip(), "", "仅写入脚本文件不应误触浏览器门禁")

        # Switching to foreground or direct pointer still requires explicit confirmation.
        fg = self.run_hook({
            "hook_event_name": "PreToolUse",
            "session_id": session,
            "cwd": str(PROJECT_ROOT),
            "tool_name": "exec_command",
            "tool_input": {"cmd": "python browse.py --interaction-mode foreground screenshot https://example.com/b"},
            "tool_use_id": "shot-fg",
        })
        self.assertEqual(fg.returncode, 0, fg.stderr)
        self.assertEqual(
            json.loads(fg.stdout)["hookSpecificOutput"]["permissionDecision"], "deny"
        )
        pointer = self.run_hook({
            "hook_event_name": "PreToolUse",
            "session_id": session,
            "cwd": str(PROJECT_ROOT),
            "tool_name": "computer",
            "tool_input": {"action": "click", "x": 100, "y": 200},
            "tool_use_id": "direct-pointer-still-blocked",
        })
        self.assertEqual(pointer.returncode, 0, pointer.stderr)
        self.assertEqual(
            json.loads(pointer.stdout)["hookSpecificOutput"]["permissionDecision"], "deny"
        )

        # A brand-new session still asks once before reusing background mode.
        new_session = self.run_hook({
            "hook_event_name": "PreToolUse",
            "session_id": "browser-bg-new-session",
            "cwd": str(PROJECT_ROOT),
            "tool_name": "exec_command",
            "tool_input": {"cmd": "python browse.py screenshot https://example.com/c"},
            "tool_use_id": "shot-new-session",
        })
        self.assertEqual(new_session.returncode, 0, new_session.stderr)
        self.assertEqual(
            json.loads(new_session.stdout)["hookSpecificOutput"]["permissionDecision"], "deny"
        )

    def test_relaxed_mode_allows_explicit_background_readonly_screenshot(self):
        approval_policy.save_policy(self.home, "relaxed")
        res = self.run_hook({
            "hook_event_name": "PreToolUse",
            "session_id": "relaxed-bg-shot",
            "cwd": str(PROJECT_ROOT),
            "tool_name": "exec_command",
            "tool_input": {"cmd": "python browse.py --interaction-mode background screenshot https://example.com"},
            "tool_use_id": "shot-relaxed",
        })
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(res.stdout.strip(), "")

    def test_subagent_routing_hints_only_appear_when_configured_and_suitable(self):
        session = "routing-hint-test"
        # Without any configured provider or commander, stay completely quiet.
        quiet = self.run_hook({
            "hook_event_name": "UserPromptSubmit",
            "session_id": session,
            "cwd": str(PROJECT_ROOT),
            "prompt": "请跨前后端多模块做一次全面代码审查并运行全量测试",
        })
        self.assertEqual(quiet.returncode, 0, quiet.stderr)
        self.assertNotIn("AgentRelay 子模型可用", quiet.stdout)
        self.assertNotIn("AgentRelay 审查官可用", quiet.stdout)

        # Configure a real API provider + enable commander.
        cfg = config_manager.default_config()
        cfg["api_providers"] = [{
            "id": "review-api",
            "name": "Review API",
            "endpoint": "https://api.example.invalid/v1",
            "model": "review-model",
            "api_key": "dummy-test-key",
            "enabled": True,
        }]
        cfg["fusion"] = {"enabled": True, "provider_id": "api:review-api", "tool_mode": "readonly"}
        cfg["commander"] = {"enabled": True, "manual_disabled": False, "max_agents": 4}
        config_manager.save_config(cfg, self.home)

        active = self.run_hook({
            "hook_event_name": "UserPromptSubmit",
            "session_id": "routing-hint-active",
            "cwd": str(PROJECT_ROOT),
            "prompt": "请跨前后端多模块做一次全面代码审查并运行全量测试",
        })
        self.assertEqual(active.returncode, 0, active.stderr)
        self.assertIn("AgentRelay 子模型可用", active.stdout)
        self.assertIn("agentrelay_fusion_delegate", active.stdout)
        self.assertIn("AgentRelay 审查官可用", active.stdout)
        self.assertIn("agentrelay_commander_start", active.stdout)

        # Plain greeting stays quiet even when configured.
        greeting = self.run_hook({
            "hook_event_name": "UserPromptSubmit",
            "session_id": "routing-hint-greeting",
            "cwd": str(PROJECT_ROOT),
            "prompt": "你好",
        })
        self.assertNotIn("AgentRelay 子模型可用", greeting.stdout)
        self.assertNotIn("AgentRelay 审查官可用", greeting.stdout)

    def test_shared_temp_root_large_file_fingerprint_and_events_rotation(self):
        import time
        from scripts import change_contract, delivery_audit

        # 1. 系统临时根目录（如 /private/tmp 或 %TEMP%）绝不全盘递归，毫秒级返回且追踪指定文件变化
        temp_root = Path(tempfile.gettempdir()).resolve()
        self.assertTrue(delivery_audit._is_shared_non_project_root(temp_root))
        self.assertTrue(change_contract._is_shared_non_project_root(temp_root))
        self.assertEqual(change_contract._worktree_files(str(temp_root)), {})

        with tempfile.TemporaryDirectory() as sub:
            sub_root = Path(sub).resolve()
            # 临时目录下的项目子目录仍可正常追踪（不误伤单测和独立项目）
            self.assertFalse(delivery_audit._is_shared_non_project_root(sub_root))
            tracked = sub_root / "note.py"
            tracked.write_text("v1 = 1\n", encoding="utf-8")

            t0 = time.perf_counter()
            fp1 = delivery_audit.workspace_fingerprint(temp_root, [str(tracked)])
            elapsed = time.perf_counter() - t0
            self.assertLess(elapsed, 1.0, f"共享临时目录指纹耗时过长：{elapsed:.2f}s")

            tracked.write_text("v1 = 2\n", encoding="utf-8")
            fp2 = delivery_audit.workspace_fingerprint(temp_root, [str(tracked)])
            self.assertNotEqual(fp1, fp2)

            # 2. 超过 2 MiB 的大文件使用轻量元数据指纹，不整份 read_bytes() 吃光内存
            big = sub_root / "large.bin"
            with big.open("wb") as handle:
                handle.seek(delivery_audit.MAX_FULL_HASH_BYTES + 128)
                handle.write(b"x")
            big_meta = delivery_audit._file_fingerprint(big)
            self.assertTrue(big_meta["sha256"].startswith("large:"))
            cc_meta = change_contract._file_digest(big)
            self.assertTrue(str(cc_meta).startswith("large:"))

            # 3. 忽略 .venv / node_modules，但保留项目源码
            venv_file = sub_root / ".venv" / "lib.py"
            venv_file.parent.mkdir(parents=True)
            venv_file.write_text("ignored", encoding="utf-8")
            worktree = change_contract._worktree_files(str(sub_root))
            self.assertIn("note.py", worktree)
            self.assertNotIn(".venv/lib.py", worktree)

        # 4. events.jsonl 超限时自动滚动到 events.jsonl.1，不无限膨胀
        events_file = self.home / "agent_relay_tracker" / "events.jsonl"
        events_file.parent.mkdir(parents=True, exist_ok=True)
        events_file.write_text("x" * 2048 + "\n", encoding="utf-8")
        rot_env = {**self.env, "AGENTRELAY_EVENTS_MAX_BYTES": "1024"}
        res = subprocess.run(
            [sys.executable, "-X", "utf8", str(self.hook)],
            input=json.dumps({
                "hook_event_name": "UserPromptSubmit",
                "session_id": "events-rotation-test",
                "cwd": str(PROJECT_ROOT),
                "prompt": "你好",
            }, ensure_ascii=False),
            text=True, encoding="utf-8", errors="replace",
            capture_output=True, timeout=15, check=False, env=rot_env,
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        backup = self.home / "agent_relay_tracker" / "events.jsonl.1"
        self.assertTrue(backup.is_file(), "超限后应滚动生成 events.jsonl.1")
        self.assertLess(events_file.stat().st_size, 2048, "新 events.jsonl 应重新从空文件开始写入")

    def test_stale_browser_pending_expires_and_pretool_gives_unlock_command_when_agent_forgets(self):
        import re

        session = "approval-deadlock-fix"
        # 1. 提交一个需要确认卡的跨模块大修改任务
        first = self.run_hook({
            "hook_event_name": "UserPromptSubmit",
            "session_id": session,
            "cwd": str(PROJECT_ROOT),
            "prompt": "请重构整个前后端公共表格组件和动态查询模块，同时迁移历史数据并更新所有页面",
        })
        self.assertEqual(first.returncode, 0, first.stderr)

        # 2. 注入一条 3 天前的僵尸 browser_interaction_approval.pending（还原用户真实场景）
        state_file = self.home / "agent_relay_tracker" / "sessions" / f"{session}.json"
        state = json.loads(state_file.read_text(encoding="utf-8"))
        state["browser_interaction_approval"] = {
            "pending": {
                "request_id": "654021578f75fa52e405ebcd",
                "retry_request_id": "654021578f75fa52e405ebcd",
                "kind": "browser_automation",
                "mode": "",
                "background_allowed": True,
                "interaction_count": 0,
                "actions": [],
                "description": "浏览器页面操作",
                "created_at": "2026-01-01T10:00:00+08:00",
            },
            "approved_request_id": None,
            "approved_mode": None,
            "approved_source_sha256": None,
            "approved_at": None,
        }
        state_file.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")

        # 3. 用户回复“批准”：僵尸浏览器 pending 应自动过期，不再污染代码审批提示
        reply = self.run_hook({
            "hook_event_name": "UserPromptSubmit",
            "session_id": session,
            "cwd": str(PROJECT_ROOT),
            "prompt": "批准",
        })
        self.assertEqual(reply.returncode, 0, reply.stderr)
        reply_ctx = json.loads(reply.stdout)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("本终端没有可点击的“批准”按钮", reply_ctx)
        self.assertNotIn("浏览器页面操作", reply_ctx)
        self.assertNotIn("authorize-browser-interaction", reply_ctx)

        # 4. 模拟模型漏执行 resolve-intent 直接尝试写文件：PreToolUse 必须给出自救解锁命令
        write_payload = {
            "hook_event_name": "PreToolUse",
            "session_id": session,
            "cwd": str(PROJECT_ROOT),
            "tool_name": "Write",
            "tool_input": {"file_path": str(self.home / "HeaderCacheTable.vue"), "content": "<template />"},
            "tool_use_id": "write-before-unlock",
        }
        blocked = self.run_hook(write_payload)
        self.assertEqual(blocked.returncode, 0, blocked.stderr)
        blocked_json = json.loads(blocked.stdout)
        reason = blocked_json["hookSpecificOutput"]["permissionDecisionReason"]
        self.assertIn("[自救提示：用户已回复", reason)
        self.assertIn("本终端没有可点击的“批准”按钮", reason)
        self.assertIn("resolve-intent", reason)
        self.assertNotIn("systemMessage", blocked_json, "已有用户回复待写回时不应重复弹确认卡")

        # 5. 执行自救提示中给出的 resolve-intent 参数后，再次写文件应立刻放行
        source_hash = re.search(r"--source-sha256\s+([0-9a-f]{64})", reason).group(1)
        profile_match = re.search(r"--work-profile\s+([a-z_]+)", reason)
        cmd = [
            sys.executable, "-X", "utf8", str(self.tracker),
            "resolve-intent",
            "--session", session,
            "--decision", "approve",
            "--source-sha256", source_hash,
            "--reason", "用户回复批准",
        ]
        if profile_match:
            cmd.extend(["--work-profile", profile_match.group(1)])
        resolved = subprocess.run(cmd, text=True, capture_output=True, timeout=15, check=False, env=self.env)
        self.assertEqual(resolved.returncode, 0, resolved.stderr)

        allowed = self.run_hook({**write_payload, "tool_use_id": "write-after-unlock"})
        self.assertEqual(allowed.returncode, 0, allowed.stderr)
        self.assertEqual(allowed.stdout.strip(), "", "执行 resolve-intent 解锁后写入应放行")

        # 6. 安全红线：如果用户最后一句是问句/否定，绝不提供自救解锁命令，但仍提示无点击按钮防模型幻觉
        q_session = "approval-question-no-unlock"
        self.run_hook({
            "hook_event_name": "UserPromptSubmit",
            "session_id": q_session,
            "cwd": str(PROJECT_ROOT),
            "prompt": "请重构整个前后端公共表格组件和动态查询模块并迁移数据",
        })
        self.run_hook({
            "hook_event_name": "UserPromptSubmit",
            "session_id": q_session,
            "cwd": str(PROJECT_ROOT),
            "prompt": "记住密码不要删掉，只要输入框，密码和账号的",
        })
        q_blocked = self.run_hook({
            **write_payload,
            "session_id": q_session,
            "tool_use_id": "write-after-question",
        })
        q_reason = json.loads(q_blocked.stdout)["hookSpecificOutput"]["permissionDecisionReason"]
        self.assertNotIn("[自救提示：用户已回复", q_reason)
        self.assertNotIn("resolve-intent", q_reason)
        self.assertIn("没有可点击按钮", q_reason)

    def test_adaptive_voice_integration_preserves_profile_symlink_and_web_api(self):
        from scripts import agent_targets, new_config_server

        # 1. install_adaptive_voice_to 保留已有画像和共享软链
        shared = self.home / "shared-default.md"
        shared.write_text("# 用户明确同意保存的表达画像\n\n## 称呼\n测试伙伴\n", encoding="utf-8")
        claude_dir = self.home / "claude"
        av_dir = claude_dir / "skills" / "adaptive-voice"
        (av_dir / "profiles").mkdir(parents=True)
        link = av_dir / "profiles" / "default.md"
        link.symlink_to(shared)

        target_meta = {
            "id": "claude",
            "skill_dir": str(claude_dir / "skills" / "agent-relay"),
            "command_dir": str(claude_dir / "commands"),
        }
        source = PROJECT_ROOT / "skills" / "catalog" / "agentrelay" / "adaptive-voice"
        agent_targets.install_adaptive_voice_to(target_meta, source)
        self.assertTrue(link.is_symlink(), "安装更新不得破坏已有共享画像软链")
        self.assertIn("测试伙伴", shared.read_text(encoding="utf-8"))

        # 2. 新版配置页支持输出风格与画像读写/撤销 + 必须明确同意
        with self.assertRaisesRegex(ValueError, "明确同意"):
            new_config_server._save_voice_profile({"text": "## 称呼\nA", "consent": False}, self.home)
        saved = new_config_server._save_voice_profile(
            {"text": "# 用户明确同意保存的表达画像\n\n## 称呼\n初始称呼", "consent": True},
            self.home,
        )
        self.assertTrue(saved["saved"])
        new_config_server._save_voice_profile(
            {"text": "# 用户明确同意保存的表达画像\n\n## 称呼\n修改后称呼", "consent": True},
            self.home,
        )
        undone = new_config_server._undo_voice_profile(self.home)
        self.assertTrue(undone["restored"])
        self.assertIn("初始称呼", undone["profile"])

        page = new_config_server._page(self.home)
        for token in (
            'id="view-voice"',
            'id="voice-mode-select"',
            'id="voice-profile-editor"',
            'id="voice-profile-consent"',
            'id="save-voice-profile-button"',
            'id="undo-voice-profile-button"',
        ):
            self.assertIn(token, page)


if __name__ == "__main__":
    unittest.main()
