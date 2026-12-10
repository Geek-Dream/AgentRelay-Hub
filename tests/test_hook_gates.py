import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
HOOK = PROJECT_ROOT / "hooks" / "agent_relay_hook.py"
HOOK_SH = PROJECT_ROOT / "hooks" / "agent_relay_hook.sh"
TRACKER = PROJECT_ROOT / "hooks" / "agent_relay_tracker.py"


class HookGateTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.codex_home = Path(self.temporary.name)
        self.env = {
            **os.environ,
            "CODEX_HOME": str(self.codex_home),
            "PYTHON": sys.executable,
            "ORCA_HOOK_PATH": str(self.codex_home / "missing-orca-hook"),
        }

    def run_hook(self, payload, shell_wrapper=False):
        command = (
            ["/bin/sh", str(HOOK_SH)]
            if shell_wrapper
            else [sys.executable, str(HOOK)]
        )
        return subprocess.run(
            command,
            input=json.dumps(payload, ensure_ascii=False),
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=30,
            check=False,
            env=self.env,
        )

    @staticmethod
    def payload(session_id, event, **values):
        return {
            "hook_event_name": event,
            "session_id": session_id,
            "cwd": "/tmp",
            **values,
        }

    def assert_hook_ok(self, result):
        self.assertEqual(result.returncode, 0, result.stderr)

    def run_tracker(self, *args):
        return subprocess.run(
            [sys.executable, str(TRACKER), *args],
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=30,
            check=False,
            env=self.env,
        )

    def semantic_source_hash(self, result):
        self.assert_hook_ok(result)
        context = json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("[AgentRelay 语义审批桥]", context)
        match = re.search(r"--source-sha256 ([0-9a-f]{64})", context)
        self.assertIsNotNone(match, context)
        return match.group(1)

    def browser_authorization_context(self, result):
        self.assert_hook_ok(result)
        context = json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("[AgentRelay 浏览器交互门禁]", context)
        source = re.search(r"--source-sha256 ([0-9a-f]{64})", context)
        request = re.search(r"请求指纹：([0-9a-f]{24})", context)
        self.assertIsNotNone(source, context)
        self.assertIsNotNone(request, context)
        return source.group(1), request.group(1), context

    def authorize_browser(self, session_id, source_hash, request_id, mode):
        return self.run_tracker(
            "authorize-browser-interaction",
            "--session", session_id,
            "--request-id", request_id,
            "--source-sha256", source_hash,
            "--mode", mode,
            "--reason", "测试用户明确选择本次运行模式",
        )

    def cancel_browser(self, session_id, source_hash, request_id):
        return self.run_tracker(
            "authorize-browser-interaction",
            "--session", session_id,
            "--request-id", request_id,
            "--source-sha256", source_hash,
            "--reason", "用户明确拒绝本次浏览器操作",
            "--cancel",
        )

    def resolve_intent(self, session_id, source_hash, decision="approve",
                       work_profile=None, remember_app=False):
        if decision == "approve" and work_profile is None:
            work_profile = self.minimum_work_profile(session_id)
        args = [
            "resolve-intent",
            "--session", session_id,
            "--decision", decision,
            "--source-sha256", source_hash,
            "--reason", "测试主 Agent 已结合上下文判断用户意图",
        ]
        if decision == "approve" and work_profile:
            args.extend(["--work-profile", work_profile])
        if remember_app:
            args.append("--remember-app")
        return self.run_tracker(*args)

    def minimum_work_profile(self, session_id):
        state = json.loads(
            (
                self.codex_home / "agent_relay_tracker" / "sessions"
                / f"{session_id}.json"
            ).read_text(encoding="utf-8")
        )
        return (
            ((state.get("task_gate") or {}).get("work_profile") or {})
            .get("minimum")
            or "light"
        )

    def test_large_task_injects_confirmation_context(self):
        result = self.run_hook(self.payload(
            "large-task",
            "UserPromptSubmit",
            prompt="请重构整个项目的前端、后端和数据库，并补充测试和部署文档",
        ))

        self.assert_hook_ok(result)
        output = json.loads(result.stdout)
        context = output["hookSpecificOutput"]
        self.assertEqual(context["hookEventName"], "UserPromptSubmit")
        self.assertIn("需求卡/确认卡", context["additionalContext"])
        self.assertIn("不得写入", context["additionalContext"])
        self.assertIn("request_user_input", context["additionalContext"])
        self.assertIn("(Recommended)", context["additionalContext"])
        system_message = output["systemMessage"]
        self.assertIn("╭─ ◎  「需求确认」", system_message)
        self.assertIn("任务", system_message)
        self.assertIn("影响范围", system_message)
        self.assertIn("尚未修改文件", system_message)
        self.assertIn("◇ 等待确认 · 尚未修改文件", system_message)
        self.assertNotIn("任务ID", system_message)
        self.assertNotIn("waiting_for_approval", system_message)
        self.assertNotIn("exec_command", system_message)
        self.assertIn("主要风险", system_message)
        self.assertIn("将修改工作区文件", system_message)
        self.assertNotIn("1. 确认审批", system_message)
        self.assertNotIn("2. 修改需求", system_message)
        self.assertNotIn("3. 拒绝审批", system_message)
        self.assertNotIn("\x1b[", system_message)
        self.assertNotIn("```", system_message)
        self.assertNotIn("<div", system_message)
        self.assertNotIn("[AgentRelay 语义审批桥]", context["additionalContext"])
        state = json.loads(
            (self.codex_home / "agent_relay_tracker/sessions/large-task.json").read_text(
                encoding="utf-8"
            )
        )
        self.assertNotIn("semantic_approval_candidate", state)

    def test_card_fields_match_the_user_specified_symbol_template(self):
        from hooks import agent_relay_tracker as tracker

        card = tracker.render_task_gate_card("完整实现前后端和数据库功能", {})
        self.assertIn("│  -| 任务：", card)
        self.assertIn("│  ┄ 修改范围 ▼", card)
        self.assertIn("│     - 影响范围： 模块：", card)
        self.assertIn("│     - 文件：     待读取相关代码后确认；未明确前不得写入", card)
        self.assertIn("│  ┄ 安全边界 ▼", card)
        self.assertIn("│     - 目标外边界：", card)
        self.assertIn("│  ┄ 主要风险 ▼", card)
        self.assertIn("│  ┄ 验证与回滚 ▼", card)
        self.assertTrue(card.startswith("\n╭─ ◎  「需求确认」"))
        self.assertIn("│  ◇ 等待确认 · 尚未修改文件", card)
        self.assertTrue(card.endswith("╰" + "─" * 87 + " §"))
        self.assertNotIn("\x1b[", card)

    def test_card_preserves_multiline_indent_and_wraps_long_values(self):
        from hooks import agent_relay_tracker as tracker

        field_lines = tracker._card_field("任务", "第一行\n第二行")
        self.assertEqual(field_lines[0], "│  -| 任务：第一行")
        self.assertEqual(field_lines[1], "│" + " " * 11 + "第二行")

        prompt = (
            "你修改一下\n\n"
            "https://mail.sparkspace.huaweicloud.com/webmail/index.html#/mail  "
            "你看看，我已经打开这个页面了，然后呢，你自己上下滚动看一下，"
            "是配置有问题，还是哪里有问题"
        )
        card = tracker.render_task_gate_card(prompt, {})
        lines = card.splitlines()
        self.assertTrue(all(line.startswith("│") for line in lines[2:-1]))
        self.assertTrue(all(
            tracker._card_label_width(line) <= tracker._CARD_LINE_WIDTH
            for line in lines
            if line.startswith("│")
        ))
        self.assertIn("https://", card)

    def test_tool_cards_use_the_same_symbol_frame(self):
        from hooks import agent_relay_tracker as tracker

        for reason, title in (
            ("[AgentRelay 任务门禁] 写入前需要确认", "「写入确认」"),
            ("[AgentRelay 安全门禁] 删除前需要确认", "「危险操作确认」"),
        ):
            card = tracker.render_tool_gate_card(
                "exec_command", {"cmd": "example"}, reason,
            )
            self.assertTrue(card.startswith(f"\n╭─ ◎  {title}"))
            self.assertIn("│  -| 操作内容：", card)
            self.assertIn("│  ┄ 批准边界 ▼", card)
            self.assertIn("│  ┄ 验证与回滚 ▼", card)
            self.assertIn("│  ◇ 等待确认 · 当前操作已阻断", card)
            self.assertNotIn("任务ID", card)
            self.assertTrue(card.endswith("╰" + "─" * 87 + " §"))
            self.assertNotIn("\x1b[", card)

    def test_complex_write_card_exposes_work_profile_and_five_columns(self):
        result = self.run_hook(self.payload(
            "complex-five-column",
            "UserPromptSubmit",
            prompt="同时修改前端和后端，并更新数据库迁移",
        ))

        self.assert_hook_ok(result)
        output = json.loads(result.stdout)
        system_message = output["systemMessage"]
        self.assertIn("-| 工作档：", system_message)
        self.assertIn("strict", system_message)
        for label in ("现象", "期望", "定位", "边界", "疑点"):
            self.assertIn(f"-| {label}：", system_message)
        self.assertIn("推荐方案", system_message)
        state = json.loads(
            (self.codex_home / "agent_relay_tracker/sessions/complex-five-column.json").read_text(
                encoding="utf-8"
            )
        )
        self.assertEqual(state["task_gate"]["work_profile"]["profile"], "strict")

    def test_task_approval_requires_an_explicit_non_downgraded_work_profile(self):
        session = "explicit-work-profile"
        request = "同时修改前端和后端，并更新数据库迁移"
        initial = self.run_hook(self.payload(
            session, "UserPromptSubmit", prompt=request,
        ))
        self.assert_hook_ok(initial)
        candidate = self.run_hook(self.payload(
            session, "UserPromptSubmit", prompt="批准执行",
        ))
        source_hash = self.semantic_source_hash(candidate)

        missing = self.run_tracker(
            "resolve-intent",
            "--session", session,
            "--decision", "approve",
            "--source-sha256", source_hash,
            "--reason", "用户明确批准当前范围",
        )
        self.assertEqual(missing.returncode, 2)
        self.assertIn("工作档", missing.stderr)

        downgraded = self.resolve_intent(
            session, source_hash, work_profile="light",
        )
        self.assertEqual(downgraded.returncode, 2)
        self.assertIn("不能降档", downgraded.stderr)

        approved = self.resolve_intent(
            session, source_hash, work_profile="user_required",
        )
        self.assert_hook_ok(approved)
        state = json.loads(
            (
                self.codex_home / "agent_relay_tracker" / "sessions"
                / f"{session}.json"
            ).read_text(encoding="utf-8")
        )
        self.assertEqual(
            state["task_gate"]["work_profile"]["profile"],
            "user_required",
        )
        self.assertEqual(
            state["task_gate"]["work_profile"]["selection_source"],
            "agent",
        )

    def test_classification_fallback_cannot_downgrade_explicit_full_review(self):
        from hooks import agent_relay_tracker as tracker

        with mock.patch.object(
            tracker,
            "_shared_script_module",
            side_effect=ValueError("policy unavailable"),
        ):
            classification = tracker.classify_task_request(
                "修复 app.py 的 bug，必须完整审查并运行全量测试，不能只看 diff"
            )

        work_profile = classification["work_profile"]
        self.assertTrue(classification["requires_confirmation"])
        self.assertTrue(work_profile["required"])
        self.assertEqual(work_profile["minimum"], "user_required")
        self.assertEqual(work_profile["profile"], "user_required")
        self.assertTrue(work_profile["card_required"])

    def test_simple_write_auto_records_light_and_allows_first_write(self):
        result = self.run_hook(self.payload(
            "simple-light",
            "UserPromptSubmit",
            prompt="修改按钮颜色",
        ))

        self.assert_hook_ok(result)
        output = json.loads(result.stdout)
        self.assertNotIn("systemMessage", output)
        self.assertNotIn(
            "[AgentRelay 工作档]",
            output["hookSpecificOutput"]["additionalContext"],
        )
        state = json.loads(
            (self.codex_home / "agent_relay_tracker/sessions/simple-light.json").read_text(
                encoding="utf-8"
            )
        )
        work_profile = state["task_gate"]["work_profile"]
        self.assertEqual(work_profile["profile"], "light")
        self.assertEqual(work_profile["minimum"], "light")
        self.assertFalse(work_profile["card_required"])
        self.assertEqual(work_profile["selection_source"], "hook_auto_light")
        events = [
            json.loads(line)
            for line in (
                self.codex_home / "agent_relay_tracker/events.jsonl"
            ).read_text(encoding="utf-8").splitlines()
        ]
        selection_event = next(
            event for event in events
            if event.get("event") == "work_profile_selected"
            and event.get("data", {}).get("session_id") == "simple-light"
        )
        self.assertEqual(selection_event["data"]["minimum"], "light")
        self.assertEqual(selection_event["data"]["profile"], "light")
        self.assertEqual(
            selection_event["data"]["selection_source"],
            "hook_auto_light",
        )

        allowed = self.run_hook(self.payload(
            "simple-light",
            "PreToolUse",
            tool_name="apply_patch",
            tool_input={"input": "*** Begin Patch"},
            tool_use_id="simple-light-before-selection",
        ))
        self.assert_hook_ok(allowed)
        self.assertEqual(allowed.stdout, "")

    def test_actual_simple_write_auto_records_light_when_prompt_verb_is_not_detected(self):
        session = "write-profile-runtime-fallback"
        initial = self.run_hook(self.payload(
            session,
            "UserPromptSubmit",
            prompt="把按钮弄成蓝色",
        ))
        self.assert_hook_ok(initial)
        self.assertEqual(initial.stdout, "")

        allowed = self.run_hook(self.payload(
            session,
            "PreToolUse",
            tool_name="apply_patch",
            tool_input={"input": "*** Begin Patch"},
            tool_use_id="runtime-profile-before-selection",
        ))
        self.assert_hook_ok(allowed)
        self.assertEqual(allowed.stdout, "")
        state = json.loads(
            (
                self.codex_home / "agent_relay_tracker" / "sessions"
                / f"{session}.json"
            ).read_text(encoding="utf-8")
        )
        work_profile = state["task_gate"]["work_profile"]
        self.assertEqual(work_profile["profile"], "light")
        self.assertEqual(work_profile["minimum"], "light")
        self.assertEqual(work_profile["selection_source"], "hook_auto_light")

    def test_agent_upgrade_from_light_to_standard_requires_a_five_column_card(self):
        session = "light-to-standard"
        initial = self.run_hook(self.payload(
            session,
            "UserPromptSubmit",
            prompt="修改按钮颜色",
        ))
        self.assert_hook_ok(initial)

        selected = self.run_tracker(
            "select-work-profile",
            "--session", session,
            "--profile", "standard",
            "--reason", "主 Agent 判断需要标准证据链",
        )
        self.assert_hook_ok(selected)
        selection = json.loads(selected.stdout)
        self.assertEqual(selection["profile"], "standard")
        self.assertTrue(selection["card_required"])
        self.assertEqual(selection["status"], "awaiting_confirmation")
        for label in ("现象", "期望", "定位", "边界", "疑点"):
            self.assertIn(f"-| {label}：", selection["card"])

        state = json.loads(
            (
                self.codex_home / "agent_relay_tracker" / "sessions"
                / f"{session}.json"
            ).read_text(encoding="utf-8")
        )
        self.assertEqual(
            state["task_gate"]["status"],
            "awaiting_confirmation",
        )
        self.assertEqual(
            state["task_gate"]["work_profile"]["profile"],
            "standard",
        )

        blocked = self.run_hook(self.payload(
            session,
            "PreToolUse",
            tool_name="apply_patch",
            tool_input={"input": "*** Begin Patch"},
            tool_use_id="light-to-standard-write",
        ))
        self.assert_hook_ok(blocked)
        decision = json.loads(blocked.stdout)["hookSpecificOutput"]
        self.assertEqual(decision["permissionDecision"], "deny")
        self.assertIn("尚未获得用户批准", decision["permissionDecisionReason"])

    def test_natural_short_replies_require_agent_semantic_resolution(self):
        for index, reply in enumerate(("好的", "ok", "没问题", "执行吧", "行吧", "1", "[1]")):
            with self.subTest(reply=reply):
                session_id = f"semantic-approval-{index}"
                self.run_hook(self.payload(
                    session_id, "UserPromptSubmit",
                    prompt="完整实现前后端和数据库功能，并补充部署文档",
                ))
                patch = self.payload(
                    session_id, "PreToolUse", tool_name="apply_patch",
                    tool_input={"input": "*** Begin Patch"},
                    tool_use_id=f"semantic-approval-patch-{index}",
                )
                denied = self.run_hook(patch)
                self.assertEqual(
                    json.loads(denied.stdout)["hookSpecificOutput"]["permissionDecision"],
                    "deny",
                )

                candidate = self.run_hook(self.payload(
                    session_id, "UserPromptSubmit", prompt=reply,
                ))
                source_hash = self.semantic_source_hash(candidate)
                self.assertNotIn("审批已记录", candidate.stdout)
                still_denied = self.run_hook(patch)
                self.assertEqual(
                    json.loads(still_denied.stdout)["hookSpecificOutput"]["permissionDecision"],
                    "deny",
                )

                resolved = self.resolve_intent(session_id, source_hash)
                self.assertEqual(resolved.returncode, 0, resolved.stderr)
                self.assertEqual(json.loads(resolved.stdout)["decision"], "approve")
                allowed = self.run_hook(patch)
                self.assert_hook_ok(allowed)
                self.assertEqual(allowed.stdout, "")

    def test_questions_negations_and_hypotheticals_cannot_write_approval(self):
        for index, prompt in enumerate((
            "确认执行吗？", "先别确认执行", "不要执行", "如果确认执行会怎么样",
        )):
            with self.subTest(prompt=prompt):
                session_id = f"blocked-semantic-approval-{index}"
                self.run_hook(self.payload(
                    session_id, "UserPromptSubmit",
                    prompt="完整实现前后端和数据库功能，并补充部署文档",
                ))
                candidate = self.run_hook(self.payload(
                    session_id, "UserPromptSubmit", prompt=prompt,
                ))
                source_hash = self.semantic_source_hash(candidate)
                rejected = self.resolve_intent(session_id, source_hash)
                self.assertNotEqual(rejected.returncode, 0)
                self.assertIn("不能写回批准", rejected.stderr)

                patch = self.run_hook(self.payload(
                    session_id, "PreToolUse", tool_name="apply_patch",
                    tool_input={"input": "*** Begin Patch"},
                    tool_use_id=f"blocked-semantic-patch-{index}",
                ))
                self.assertEqual(
                    json.loads(patch.stdout)["hookSpecificOutput"]["permissionDecision"],
                    "deny",
                )

    def test_semantic_resolution_rejects_stale_hash_and_repeated_writeback(self):
        session_id = "semantic-stale-hash"
        initial = self.run_hook(self.payload(
            session_id, "UserPromptSubmit",
            prompt="完整实现前后端和数据库功能，并补充部署文档",
        ))
        self.assert_hook_ok(initial)
        candidate = self.run_hook(self.payload(
            session_id, "UserPromptSubmit", prompt="可以",
        ))
        source_hash = self.semantic_source_hash(candidate)
        stale_hash = hashlib.sha256(b"an older user message").hexdigest()

        stale = self.resolve_intent(session_id, stale_hash)
        self.assertNotEqual(stale.returncode, 0)
        self.assertIn("最后一条用户消息不一致", stale.stderr)

        resolved = self.resolve_intent(session_id, source_hash)
        self.assertEqual(resolved.returncode, 0, resolved.stderr)
        repeated = self.resolve_intent(session_id, source_hash)
        self.assertNotEqual(repeated.returncode, 0)
        self.assertIn("没有有效的语义审批候选", repeated.stderr)

    def test_semantic_rejection_keeps_pending_writes_blocked(self):
        session_id = "semantic-reject"
        self.run_hook(self.payload(
            session_id, "UserPromptSubmit",
            prompt="完整实现前后端和数据库功能，并补充部署文档",
        ))
        candidate = self.run_hook(self.payload(
            session_id, "UserPromptSubmit", prompt="算了，先不做",
        ))
        source_hash = self.semantic_source_hash(candidate)
        resolved = self.resolve_intent(session_id, source_hash, decision="reject")
        self.assertEqual(resolved.returncode, 0, resolved.stderr)
        self.assertEqual(json.loads(resolved.stdout)["decision"], "reject")

        patch = self.run_hook(self.payload(
            session_id, "PreToolUse", tool_name="apply_patch",
            tool_input={"input": "*** Begin Patch"},
            tool_use_id="semantic-rejected-patch",
        ))
        denied = json.loads(patch.stdout)["hookSpecificOutput"]
        self.assertEqual(denied["permissionDecision"], "deny")
        self.assertIn("用户已拒绝当前待确认范围", denied["permissionDecisionReason"])

    def test_same_pending_browser_operation_does_not_repeat_its_visible_card(self):
        session = "browser-pending-card-is-not-repeated"
        payload = self.payload(
            session, "PreToolUse", tool_name="Bash",
            tool_input={
                "command": (
                    "python browse.py --interaction-mode foreground "
                    "screenshot https://example.com"
                ),
            },
            tool_use_id="same-pending-request",
        )
        first = self.run_hook(payload)
        self.assertIn("「自动化申请」", json.loads(first.stdout)["systemMessage"])
        self.assertTrue(
            json.loads(first.stdout)["systemMessage"].startswith("\n╭─ ◎  「自动化申请」"),
            "卡片标题必须另起一行，不能紧接宿主 says: 前缀",
        )
        repeated = self.run_hook(payload)
        output = json.loads(repeated.stdout)
        self.assertEqual(
            output["hookSpecificOutput"]["permissionDecision"], "deny",
        )
        self.assertNotIn("systemMessage", output)
        self.assertIn("申请已显示", output["hookSpecificOutput"]["permissionDecisionReason"])
        self.assertNotIn("申请已显示", repeated.stdout.split("permissionDecisionReason", 1)[0])

        changed = self.payload(
            session, "PreToolUse", tool_name="Bash",
            tool_input={
                "command": (
                    "python browse.py --interaction-mode foreground "
                    "screenshot https://example.org"
                ),
            },
            tool_use_id="different-pending-request",
        )
        self.assertIn("「自动化申请」", json.loads(self.run_hook(changed).stdout)["systemMessage"])

    def test_mode_retry_keeps_one_visible_card_before_authorization(self):
        session = "browser-mode-retry-card-is-not-repeated"
        payload = self.payload(
            session, "PreToolUse", tool_name="Bash",
            tool_input={"command": "python browse.py screenshot https://example.com"},
            tool_use_id="mode-retry-before-authorization",
        )
        self.assertIn("「自动化申请」", json.loads(self.run_hook(payload).stdout)["systemMessage"])
        payload["tool_input"]["command"] = (
            "python browse.py --interaction-mode foreground "
            "screenshot https://example.com"
        )
        repeated = self.run_hook(payload)
        output = json.loads(repeated.stdout)
        self.assertEqual(
            output["hookSpecificOutput"]["permissionDecision"], "deny",
        )
        self.assertNotIn("systemMessage", output)
        state = json.loads(
            (self.codex_home / "agent_relay_tracker/sessions" / f"{session}.json").read_text(
                encoding="utf-8"
            )
        )
        self.assertEqual(state["browser_interaction_approval"]["pending"]["mode"], "")

    def test_browser_help_never_creates_a_pending_interaction(self):
        result = self.run_hook(self.payload(
            "browser-help-is-readonly", "PreToolUse", tool_name="Bash",
            tool_input={"command": "python /opt/browser-automatic/scripts/browse.py --help"},
            tool_use_id="browser-help",
        ))
        self.assert_hook_ok(result)
        self.assertEqual(result.stdout, "")
        state = json.loads(
            (self.codex_home / "agent_relay_tracker/sessions/browser-help-is-readonly.json").read_text(
                encoding="utf-8"
            )
        )
        self.assertIsNone(state["browser_interaction_approval"]["pending"])

    def test_mode_selection_authorizes_same_operation_without_second_approval(self):
        session = "browser-mode-is-not-a-new-operation"
        command = (
            'CODEX_ROOT="${CODEX_HOME:-$HOME/.codex}"; '
            '"$CODEX_ROOT/agentrelay-env/bin/python" '
            '"$CODEX_ROOT/skills/browser-automatic/scripts/browse.py" '
            'goto http://127.0.0.1:9081/'
        )
        payload = self.payload(
            session, "PreToolUse", tool_name="Bash",
            tool_input={"command": command}, tool_use_id="browser-mode-retry",
        )
        denied = self.run_hook(payload)
        self.assertIn("「自动化申请」", json.loads(denied.stdout)["systemMessage"])
        self.assertIn("不会发送 macOS、Windows 或 Linux 系统通知", denied.stdout)
        candidate = self.run_hook(self.payload(
            session, "UserPromptSubmit",
            prompt="确认前台可见运行，并授权执行上述命令",
        ))
        source_hash, request_id, _ = self.browser_authorization_context(candidate)
        approved = self.authorize_browser(
            session, source_hash, request_id, "foreground",
        )
        self.assert_hook_ok(approved)
        command = command.replace(
            "goto", "--interaction-mode foreground goto",
        )
        payload["tool_input"]["command"] = command
        allowed = self.run_hook(payload)
        self.assert_hook_ok(allowed)
        self.assertEqual(allowed.stdout, "")
        repeated = self.run_hook(payload)
        self.assertEqual(
            json.loads(repeated.stdout)["hookSpecificOutput"]["permissionDecision"],
            "deny",
        )
        changed_payload = self.payload(
            session, "PreToolUse", tool_name="Bash",
            tool_input={
                "command": command.replace(
                    "http://127.0.0.1:9081/", "https://example.com/",
                ),
            },
            tool_use_id="browser-mode-changed-url",
        )
        changed = self.run_hook(changed_payload)
        self.assertEqual(
            json.loads(changed.stdout)["hookSpecificOutput"]["permissionDecision"],
            "deny",
        )
        changed_candidate = self.run_hook(self.payload(
            session, "UserPromptSubmit", prompt="确认前台可见运行，并授权上述新网址",
        ))
        changed_source, changed_request, _ = self.browser_authorization_context(
            changed_candidate,
        )
        self.assert_hook_ok(self.authorize_browser(
            session, changed_source, changed_request, "foreground",
        ))
        other_tool = self.payload(
            session, "PreToolUse", tool_name="exec_command",
            tool_input={"command": command}, tool_use_id="browser-mode-other-tool",
        )
        other_tool_result = self.run_hook(other_tool)
        self.assertEqual(
            json.loads(other_tool_result.stdout)["hookSpecificOutput"]["permissionDecision"],
            "deny",
        )

    def test_browser_interaction_requires_mode_then_one_shot_authorization(self):
        session = "browser-interaction-one-shot"
        browser_payload = self.payload(
            session,
            "PreToolUse",
            tool_name="exec_command",
            tool_input={
                "cmd": (
                    "python browse.py --interaction-mode foreground "
                    "screenshot https://example.com"
                )
            },
            tool_use_id="browser-click-1",
        )
        denied = self.run_hook(browser_payload)
        self.assert_hook_ok(denied)
        decision = json.loads(denied.stdout)["hookSpecificOutput"]
        self.assertEqual(decision["permissionDecision"], "deny")
        self.assertIn("一次性授权", decision["permissionDecisionReason"])

        candidate = self.run_hook(self.payload(
            session,
            "UserPromptSubmit",
            prompt="前台可见运行，授权这次完全相同的浏览器操作",
        ))
        source_hash, request_id, context = self.browser_authorization_context(candidate)
        self.assertIn("前台可见运行", context)
        approved = self.authorize_browser(
            session, source_hash, request_id, "foreground",
        )
        self.assert_hook_ok(approved)
        self.assertEqual(json.loads(approved.stdout)["mode"], "foreground")

        allowed = self.run_hook(browser_payload)
        self.assert_hook_ok(allowed)
        self.assertEqual(allowed.stdout, "")

        repeated = self.run_hook(browser_payload)
        self.assert_hook_ok(repeated)
        repeated_decision = json.loads(repeated.stdout)["hookSpecificOutput"]
        self.assertEqual(repeated_decision["permissionDecision"], "deny")
        self.assertIn("一次性授权", repeated_decision["permissionDecisionReason"])

    def test_opening_a_window_is_not_reused_from_an_earlier_declaration(self):
        session = "window-launch-requires-a-fresh-request"
        from scripts import automation_consent

        state_path = (
            self.codex_home / "agent_relay_tracker" / "sessions" / f"{session}.json"
        )
        first = self.run_hook(self.payload(
            session, "PreToolUse", tool_name="Bash",
            tool_input={"command": "open -a Slack"},
            tool_use_id="open-slack-first",
        ))
        self.assertEqual(
            json.loads(first.stdout)["hookSpecificOutput"]["permissionDecision"],
            "deny",
        )
        state = json.loads(state_path.read_text(encoding="utf-8"))
        automation_consent.record_declaration(
            state, state.get("agent_id") or "", "foreground_window", "Slack",
            state["updated_at"], session,
        )
        state_path.write_text(json.dumps(state), encoding="utf-8")
        repeated = self.run_hook(self.payload(
            session, "PreToolUse", tool_name="Bash",
            tool_input={"command": "open -a Slack"},
            tool_use_id="open-slack-second",
        ))
        self.assertEqual(
            json.loads(repeated.stdout)["hookSpecificOutput"]["permissionDecision"],
            "deny",
        )
        candidate = self.run_hook(self.payload(
            session, "UserPromptSubmit", prompt="前台可见运行，授权打开 Slack",
        ))
        source_hash, request_id, _ = self.browser_authorization_context(candidate)
        self.assert_hook_ok(self.authorize_browser(
            session, source_hash, request_id, "foreground",
        ))
        allowed = self.run_hook(self.payload(
            session, "PreToolUse", tool_name="Bash",
            tool_input={"command": "open -a Slack"},
            tool_use_id="open-slack-authorized",
        ))
        self.assert_hook_ok(allowed)
        self.assertEqual(allowed.stdout, "")
        after_use = self.run_hook(self.payload(
            session, "PreToolUse", tool_name="Bash",
            tool_input={"command": "open -a Slack"},
            tool_use_id="open-slack-after-use",
        ))
        self.assertEqual(
            json.loads(after_use.stdout)["hookSpecificOutput"]["permissionDecision"],
            "deny",
        )

    def test_window_mode_selection_retries_the_original_command(self):
        session = "window-mode-is-not-a-browser-flag"
        payload = self.payload(
            session, "PreToolUse", tool_name="Bash",
            tool_input={"command": "open -a Slack"},
            tool_use_id="window-mode-selection",
        )
        self.run_hook(payload)
        candidate = self.run_hook(self.payload(
            session, "UserPromptSubmit", prompt="确认前台打开 Slack",
        ))
        source_hash, request_id, context = self.browser_authorization_context(candidate)
        self.assertNotIn("--interaction-mode", context)
        self.assertIn("原样重试原命令", context)
        selected = self.authorize_browser(
            session, source_hash, request_id, "foreground",
        )
        self.assert_hook_ok(selected)
        self.assertEqual(json.loads(selected.stdout)["decision"], "mode_selected")
        allowed = self.run_hook(payload)
        self.assertEqual(allowed.stdout, "")
        repeated = self.run_hook(payload)
        self.assertEqual(
            json.loads(repeated.stdout)["hookSpecificOutput"]["permissionDecision"],
            "deny",
        )

    def test_browser_mode_retry_cannot_change_quoted_operation_data(self):
        session = "browser-mode-retry-preserves-arguments"
        payload = self.payload(
            session, "PreToolUse", tool_name="Bash",
            tool_input={"command": 'browse.py scrape "foo bar"'},
            tool_use_id="browser-original-argument",
        )
        self.run_hook(payload)
        candidate = self.run_hook(self.payload(
            session, "UserPromptSubmit", prompt="确认前台执行上述命令",
        ))
        source_hash, request_id, _ = self.browser_authorization_context(candidate)
        self.assert_hook_ok(self.authorize_browser(
            session, source_hash, request_id, "foreground",
        ))
        payload["tool_input"]["command"] = (
            'browse.py --interaction-mode foreground scrape '
            '"foo --interaction-mode foreground bar"'
        )
        changed = self.run_hook(payload)
        self.assertEqual(
            json.loads(changed.stdout)["hookSpecificOutput"]["permissionDecision"],
            "deny",
        )

    def test_code_approval_is_not_swallowed_by_a_browser_request(self):
        session = "independent-code-and-browser-approvals"
        first = self.run_hook(self.payload(
            session, "UserPromptSubmit",
            prompt="请修复前端、后端和数据库，并补充部署文档",
        ))
        self.assert_hook_ok(first)
        self.run_hook(self.payload(
            session, "PreToolUse", tool_name="Bash",
            tool_input={"command": "python browse.py goto http://127.0.0.1:9081/"},
            tool_use_id="unrelated-browser-request",
        ))
        candidate = self.run_hook(self.payload(
            session, "UserPromptSubmit", prompt="批准修复代码，不打开浏览器",
        ))
        source_hash = self.semantic_source_hash(candidate)
        resolved = self.resolve_intent(session, source_hash, work_profile="strict")
        self.assert_hook_ok(resolved)
        state = json.loads((self.codex_home / "agent_relay_tracker" / "sessions" / f"{session}.json").read_text())
        self.assertEqual(state["task_gate"]["status"], "approved")
        self.assertIsNotNone(state["browser_interaction_approval"]["pending"])
        self.assertIsNone(state["browser_interaction_approval"]["approved_request_id"])

    def test_browser_interaction_without_mode_asks_before_any_default(self):
        denied = self.run_hook(self.payload(
            "browser-mode-required",
            "PreToolUse",
            tool_name="exec_command",
            tool_input={"cmd": "python browse.py scrape https://example.com"},
            tool_use_id="browser-no-mode",
        ))
        self.assert_hook_ok(denied)
        reason = json.loads(denied.stdout)["hookSpecificOutput"][
            "permissionDecisionReason"
        ]
        self.assertIn("明确选择", reason)
        self.assertIn("后台无感运行", reason)
        self.assertIn("前台可见运行", reason)
        candidate = self.run_hook(self.payload(
            "browser-mode-required",
            "UserPromptSubmit",
            prompt="后台无感运行",
        ))
        source_hash, request_id, context = self.browser_authorization_context(candidate)
        self.assertIn("mode_selected", context)
        self.assertIn("不得再要求用户确认", context)
        selected = self.authorize_browser(
            "browser-mode-required", source_hash, request_id, "background",
        )
        self.assert_hook_ok(selected)
        self.assertEqual(json.loads(selected.stdout)["decision"], "mode_selected")
        payload = self.payload(
            "browser-mode-required", "PreToolUse", tool_name="exec_command",
            tool_input={"cmd": "python browse.py --interaction-mode background scrape https://example.com"},
            tool_use_id="browser-no-mode",
        )
        allowed = self.run_hook(payload)
        self.assert_hook_ok(allowed)
        self.assertEqual(allowed.stdout, "")
        # 同会话内已确认后台无感只读后自动复用，不再反复打断；切到前台仍需重新确认。
        repeated = self.run_hook(payload)
        self.assert_hook_ok(repeated)
        self.assertEqual(repeated.stdout, "")
        foreground = self.run_hook(self.payload(
            "browser-mode-required", "PreToolUse", tool_name="exec_command",
            tool_input={"cmd": "python browse.py --interaction-mode foreground scrape https://example.com"},
            tool_use_id="browser-fg-switch",
        ))
        self.assertEqual(
            json.loads(foreground.stdout)["hookSpecificOutput"]["permissionDecision"],
            "deny",
        )

    def test_generic_approval_cannot_invent_a_browser_mode(self):
        session = "browser-approval-needs-mode"
        browser_payload = self.payload(
            session,
            "PreToolUse",
            tool_name="browser_click",
            tool_input={
                "selector": "#submit",
            },
            tool_use_id="browser-needs-mode",
        )
        self.assert_hook_ok(self.run_hook(browser_payload))
        candidate = self.run_hook(self.payload(
            session,
            "UserPromptSubmit",
            prompt="好的，可以",
        ))
        source_hash, request_id, context = self.browser_authorization_context(candidate)
        self.assertIn("未明确选择", context)
        rejected = self.authorize_browser(
            session, source_hash, request_id, "background",
        )
        self.assertNotEqual(rejected.returncode, 0)
        self.assertIn("必须明确选择", rejected.stderr)

    def test_mixed_code_and_browser_pending_approval_provides_browser_command(self):
        """用户回复"授权"时，混合代码+浏览器待办必须同时给出浏览器授权写回命令。"""
        session = "mixed-code-browser-authorize"
        # 1. 创建 strict 代码任务
        first = self.run_hook(self.payload(
            session, "UserPromptSubmit",
            prompt="请修复前端、后端和数据库，并补充部署文档",
        ))
        self.assert_hook_ok(first)
        # 2. 创建 background 模式的浏览器请求
        browser_payload = self.payload(
            session, "PreToolUse", tool_name="Bash",
            tool_input={
                "command": (
                    '"python" "browse.py" '
                    '--interaction-mode background '
                    'scrape http://localhost:5181/test/ --selector body'
                ),
            },
            tool_use_id="mixed-browser-request",
        )
        denied = self.run_hook(browser_payload)
        self.assert_hook_ok(denied)
        decision = json.loads(denied.stdout)["hookSpecificOutput"]
        self.assertEqual(decision["permissionDecision"], "deny")

        # 3. 用户只回复"授权"
        candidate = self.run_hook(self.payload(
            session, "UserPromptSubmit", prompt="授权",
        ))
        self.assert_hook_ok(candidate)
        context = json.loads(candidate.stdout)["hookSpecificOutput"]["additionalContext"]
        # 关键断言：混合待办时，提示中必须包含浏览器授权写回命令
        self.assertIn("authorize-browser-interaction", context)
        self.assertIn("--mode background", context)

    def test_mixed_pending_authorize_browser_with_inherited_mode(self):
        """已声明 background 的 pending，用户回复"授权"后可继承该模式完成授权。"""
        session = "mixed-inherit-browser-mode"
        # 1. 创建 strict 代码任务
        first = self.run_hook(self.payload(
            session, "UserPromptSubmit",
            prompt="请修复前端、后端和数据库，并补充部署文档",
        ))
        self.assert_hook_ok(first)
        # 2. 创建已声明 background 的浏览器请求
        browser_payload = self.payload(
            session, "PreToolUse", tool_name="Bash",
            tool_input={
                "command": (
                    '"python" "browse.py" '
                    '--interaction-mode background '
                    'scrape http://localhost:5181/test/ --selector body'
                ),
            },
            tool_use_id="mixed-browser-inherit",
        )
        denied = self.run_hook(browser_payload)
        self.assert_hook_ok(denied)
        self.assertEqual(
            json.loads(denied.stdout)["hookSpecificOutput"]["permissionDecision"],
            "deny",
        )

        # 3. 用户只回复"授权"
        candidate = self.run_hook(self.payload(
            session, "UserPromptSubmit", prompt="授权",
        ))
        source_hash, request_id, context = self.browser_authorization_context(candidate)
        # 4. 主 Agent 执行授权写回 —— 应成功（pending 已声明 background）
        approved = self.authorize_browser(
            session, source_hash, request_id, "background",
        )
        self.assert_hook_ok(approved)

        # 5. 原样重试完全相同的 browser payload 应放行
        allowed = self.run_hook(browser_payload)
        self.assert_hook_ok(allowed)
        self.assertEqual(allowed.stdout, "")

        # 6. 同会话后台只读复用放行；但切到前台仍必须重新确认
        repeated = self.run_hook(browser_payload)
        self.assert_hook_ok(repeated)
        self.assertEqual(repeated.stdout, "")
        foreground = self.run_hook(self.payload(
            session, "PreToolUse", tool_name="Bash",
            tool_input={
                "command": (
                    '"python" "browse.py" '
                    '--interaction-mode foreground '
                    'scrape http://localhost:5181/test/ --selector body'
                ),
            },
            tool_use_id="mixed-browser-fg",
        ))
        self.assertEqual(
            json.loads(foreground.stdout)["hookSpecificOutput"]["permissionDecision"],
            "deny",
        )

        # 7. 代码审批仍未被连带批准
        state = json.loads(
            (self.codex_home / "agent_relay_tracker" / "sessions" / f"{session}.json").read_text()
        )
        self.assertNotEqual(state["task_gate"]["status"], "approved")

    def test_mixed_pending_generic_approval_cannot_invent_mode(self):
        """无模式 pending 回复"好的，可以"仍必须拒绝，不能默认后台。"""
        session = "mixed-no-mode-reject"
        # 1. 创建 strict 代码任务
        first = self.run_hook(self.payload(
            session, "UserPromptSubmit",
            prompt="请修复前端、后端和数据库，并补充部署文档",
        ))
        self.assert_hook_ok(first)
        # 2. 创建无模式的浏览器请求
        browser_payload = self.payload(
            session, "PreToolUse", tool_name="Bash",
            tool_input={"command": "python browse.py scrape https://example.com"},
            tool_use_id="mixed-no-mode-browser",
        )
        denied = self.run_hook(browser_payload)
        self.assert_hook_ok(denied)

        # 3. 用户回复"好的，可以"（无模式信息）
        candidate = self.run_hook(self.payload(
            session, "UserPromptSubmit", prompt="好的，可以",
        ))
        source_hash, request_id, context = self.browser_authorization_context(candidate)
        # 4. 尝试用 background 授权应失败
        rejected = self.authorize_browser(
            session, source_hash, request_id, "background",
        )
        self.assertNotEqual(rejected.returncode, 0)
        self.assertIn("必须明确选择", rejected.stderr)


    def test_browser_interaction_can_be_explicitly_cancelled(self):
        session = "browser-cancel"
        browser_payload = self.payload(
            session,
            "PreToolUse",
            tool_name="browser_click",
            tool_input={"selector": "#delete", "interaction_mode": "foreground"},
            tool_use_id="browser-cancel-click",
        )
        self.assert_hook_ok(self.run_hook(browser_payload))
        candidate = self.run_hook(self.payload(
            session,
            "UserPromptSubmit",
            prompt="取消这次浏览器操作，不要执行",
        ))
        source_hash, request_id, _ = self.browser_authorization_context(candidate)
        cancelled = self.cancel_browser(session, source_hash, request_id)
        self.assert_hook_ok(cancelled)
        self.assertEqual(json.loads(cancelled.stdout)["decision"], "reject")
        retried = self.run_hook(browser_payload)
        self.assertEqual(
            json.loads(retried.stdout)["hookSpecificOutput"]["permissionDecision"],
            "deny",
        )

    def test_direct_pointer_rejects_background_and_allows_foreground_once(self):
        session = "direct-pointer-foreground"
        pointer_payload = self.payload(
            session,
            "PreToolUse",
            tool_name="computer",
            tool_input={"action": "click", "x": 30, "y": 40},
            tool_use_id="pointer-click",
        )
        first = self.run_hook(pointer_payload)
        self.assert_hook_ok(first)
        self.assertIn(
            "直接系统鼠标工具",
            json.loads(first.stdout)["hookSpecificOutput"][
                "permissionDecisionReason"
            ],
        )

        candidate = self.run_hook(self.payload(
            session,
            "UserPromptSubmit",
            prompt="后台无感运行，授权这次鼠标点击",
        ))
        source_hash, request_id, _ = self.browser_authorization_context(candidate)
        rejected = self.authorize_browser(
            session, source_hash, request_id, "background",
        )
        self.assertNotEqual(rejected.returncode, 0)
        self.assertIn("只能前台运行", rejected.stderr)

        candidate = self.run_hook(self.payload(
            session,
            "UserPromptSubmit",
            prompt="改为前台可见运行，授权这次鼠标点击",
        ))
        source_hash, request_id, _ = self.browser_authorization_context(candidate)
        approved = self.authorize_browser(
            session, source_hash, request_id, "foreground",
        )
        self.assert_hook_ok(approved)
        allowed = self.run_hook(pointer_payload)
        self.assert_hook_ok(allowed)
        self.assertEqual(allowed.stdout, "")

    def test_browser_authorization_invalidates_when_selector_changes(self):
        session = "browser-selector-drift"
        first_payload = self.payload(
            session,
            "PreToolUse",
            tool_name="browser_click",
            tool_input={
                "selector": "#old",
                "interaction_mode": "background",
            },
            tool_use_id="selector-old",
        )
        denied = self.run_hook(first_payload)
        self.assert_hook_ok(denied)
        candidate = self.run_hook(self.payload(
            session,
            "UserPromptSubmit",
            prompt="后台无感运行，授权这次点击",
        ))
        source_hash, request_id, _ = self.browser_authorization_context(candidate)
        self.assert_hook_ok(self.authorize_browser(
            session, source_hash, request_id, "background",
        ))

        changed = self.payload(
            session,
            "PreToolUse",
            tool_name="browser_click",
            tool_input={
                "selector": "#new",
                "interaction_mode": "background",
            },
            tool_use_id="selector-new",
        )
        changed_result = self.run_hook(changed)
        self.assert_hook_ok(changed_result)
        self.assertEqual(
            json.loads(changed_result.stdout)["hookSpecificOutput"][
                "permissionDecision"
            ],
            "deny",
        )

    def test_browser_workflow_file_change_invalidates_authorization(self):
        session = "browser-workflow-drift"
        workspace = self.codex_home / "browser-workflow"
        workspace.mkdir()
        steps = workspace / "steps.json"
        steps.write_text(
            json.dumps([
                {"action": "goto", "url": "https://example.com"},
                {"action": "click", "selector": "#old"},
            ]),
            encoding="utf-8",
        )
        browser_payload = self.payload(
            session,
            "PreToolUse",
            cwd=str(workspace),
            tool_name="exec_command",
            tool_input={
                "cmd": (
                    "python browse.py --interaction-mode background "
                    "run steps.json"
                ),
                "cwd": str(workspace),
            },
            tool_use_id="workflow-click",
        )
        denied = self.run_hook(browser_payload)
        self.assert_hook_ok(denied)
        candidate = self.run_hook(self.payload(
            session,
            "UserPromptSubmit",
            cwd=str(workspace),
            prompt="后台无感运行，授权这次工作流点击",
        ))
        source_hash, request_id, _ = self.browser_authorization_context(candidate)
        self.assert_hook_ok(self.authorize_browser(
            session, source_hash, request_id, "background",
        ))

        steps.write_text(
            json.dumps([
                {"action": "goto", "url": "https://example.com"},
                {"action": "click", "selector": "#changed"},
            ]),
            encoding="utf-8",
        )
        changed = self.run_hook(browser_payload)
        self.assert_hook_ok(changed)
        self.assertEqual(
            json.loads(changed.stdout)["hookSpecificOutput"]["permissionDecision"],
            "deny",
        )

    def test_multi_interaction_workflow_must_be_split(self):
        workspace = self.codex_home / "browser-multi"
        workspace.mkdir()
        steps = workspace / "steps.json"
        steps.write_text(
            json.dumps([
                {"action": "click", "selector": "#one"},
                {"action": "click", "selector": "#two"},
            ]),
            encoding="utf-8",
        )
        result = self.run_hook(self.payload(
            "browser-multi",
            "PreToolUse",
            cwd=str(workspace),
            tool_name="exec_command",
            tool_input={
                "cmd": (
                    "python browse.py --interaction-mode background "
                    "run steps.json"
                ),
                "cwd": str(workspace),
            },
            tool_use_id="multi-click",
        ))
        self.assert_hook_ok(result)
        reason = json.loads(result.stdout)["hookSpecificOutput"][
            "permissionDecisionReason"
        ]
        self.assertIn("包含 2 个页面交互", reason)
        self.assertIn("拆成一个工具调用最多一个交互", reason)

    def test_permission_modes_control_cards_without_weakening_danger_gate(self):
        script = PROJECT_ROOT / "scripts" / "approval_policy.py"
        for mode in ("strict", "standard", "relaxed"):
            subprocess.run([sys.executable, str(script), "set", mode,
                            "--codex-home", str(self.codex_home)], check=True, capture_output=True)
            result = self.run_hook(self.payload(
                f"mode-{mode}", "UserPromptSubmit",
                prompt="修改右上角导出按钮颜色为绿色",
            ))
            self.assert_hook_ok(result)
            output = json.loads(result.stdout) if result.stdout.strip() else {}
            if mode == "strict":
                self.assertIn("systemMessage", output)
            else:
                self.assertNotIn("systemMessage", output)

        dangerous = self.run_hook(self.payload(
            "mode-relaxed", "PreToolUse", tool_name="exec_command",
            tool_input={"cmd": "git reset --hard"}, tool_use_id="danger-mode",
        ))
        self.assertEqual(
            json.loads(dangerous.stdout)["hookSpecificOutput"]["permissionDecision"],
            "deny",
        )
        subprocess.run([sys.executable, str(script), "set", "standard",
                        "--codex-home", str(self.codex_home)], check=True, capture_output=True)

    def test_settings_command_accepts_numbers_only_while_menu_is_open(self):
        menu = self.run_hook(self.payload("approval-settings", "UserPromptSubmit", prompt="/设置"))
        self.assert_hook_ok(menu)
        output = json.loads(menu.stdout)
        self.assertIn("[1]", output["systemMessage"])
        self.assertIn("标准", output["systemMessage"])
        self.assertIn("请输入 1、2、3", output["hookSpecificOutput"]["additionalContext"])

        selected = self.run_hook(self.payload("approval-settings", "UserPromptSubmit", prompt="2"))
        self.assert_hook_ok(selected)
        self.assertIn("已保存", selected.stdout)
        saved = json.loads((self.codex_home / "agent_relay_tracker" / "approval-policy.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["mode"], "standard")
        unchanged = self.run_hook(self.payload("approval-settings", "UserPromptSubmit", prompt="3"))
        self.assert_hook_ok(unchanged)
        self.assertEqual(json.loads((self.codex_home / "agent_relay_tracker" / "approval-policy.json").read_text(encoding="utf-8"))["mode"], "standard")

        quick = self.run_hook(self.payload("approval-settings-quick", "UserPromptSubmit", prompt="/agent-approval 1"))
        self.assert_hook_ok(quick)
        self.assertIn("严格", quick.stdout)
        task = self.run_hook(self.payload("approval-settings-task", "UserPromptSubmit", prompt="完整重构整个项目"))
        self.assert_hook_ok(task)
        self.run_hook(self.payload("approval-settings-task", "UserPromptSubmit", prompt="/agent-approval 3"))
        pending = self.run_hook(self.payload("approval-settings-task", "UserPromptSubmit", prompt="请解释方案"))
        self.assert_hook_ok(pending)
        self.assertNotIn("审批已记录", pending.stdout)

    def test_installed_settings_menu_loads_its_policy_without_source_checkout(self):
        (self.codex_home / "hooks").mkdir(parents=True)
        for filename in ("agent_relay_hook.py", "agent_relay_tracker.py"):
            shutil.copy2(PROJECT_ROOT / "hooks" / filename, self.codex_home / "hooks" / filename)
        scripts = self.codex_home / "skills/agent-relay/scripts"
        scripts.mkdir(parents=True)
        shutil.copy2(PROJECT_ROOT / "scripts/stdio_encoding.py", scripts / "stdio_encoding.py")
        shutil.copy2(PROJECT_ROOT / "scripts/json_write.py", scripts / "json_write.py")
        shutil.copy2(PROJECT_ROOT / "scripts/approval_policy.py", scripts / "approval_policy.py")
        shutil.copy2(PROJECT_ROOT / "scripts/card_render.py", scripts / "card_render.py")
        shutil.copy2(PROJECT_ROOT / "scripts/page_verification.py", scripts / "page_verification.py")
        shutil.copy2(PROJECT_ROOT / "scripts/fusion_assist.py", scripts / "fusion_assist.py")
        installed = subprocess.run(
            [sys.executable, str(self.codex_home / "hooks/agent_relay_hook.py")],
            input=json.dumps({"hook_event_name": "UserPromptSubmit", "session_id": "installed-settings", "prompt": "/设置"}),
            text=True, capture_output=True, check=False, env=self.env, cwd=Path(tempfile.gettempdir()), timeout=30,
        )
        self.assert_hook_ok(installed)
        self.assertIn("[1]", json.loads(installed.stdout)["systemMessage"])

    def test_relaxed_small_style_write_does_not_create_full_audit(self):
        workspace = self.codex_home / "workspace"
        workspace.mkdir()
        source = workspace / "page.css"
        source.write_text(".button { border-radius: 50%; }", encoding="utf-8")
        subprocess.run([sys.executable, str(PROJECT_ROOT / "scripts/approval_policy.py"), "set", "relaxed",
                        "--codex-home", str(self.codex_home)], check=True, capture_output=True)
        self.run_hook(self.payload("relaxed-style", "UserPromptSubmit", cwd=str(workspace),
                                  prompt="把圆形按钮改成方块，只改 border-radius"))
        allowed = self.run_hook(self.payload(
            "relaxed-style", "PreToolUse", cwd=str(workspace),
            tool_name="Edit", tool_input={"file_path": str(source)},
            tool_use_id="relaxed-style-before-profile",
        ))
        self.assert_hook_ok(allowed)
        self.assertEqual(allowed.stdout, "")
        source.write_text(".button { border-radius: 0; }\n", encoding="utf-8")
        self.run_hook(self.payload("relaxed-style", "PostToolUse", cwd=str(workspace), tool_name="Edit",
                                  tool_input={"file_path": str(source)}, tool_response={"success": True}))
        result = self.run_hook(self.payload("relaxed-style", "Stop", cwd=str(workspace),
                                           last_assistant_message="按钮已改为方块，目标样式检查通过"))
        self.assert_hook_ok(result)
        self.assertNotIn("independent_review", result.stdout)
        self.assertIn("轻量样式验收", result.stdout)
        self.assertNotIn("完整交付审计", result.stdout.replace("不需要完整交付审计", ""))

    def test_relaxed_small_code_write_does_not_create_formal_audit(self):
        workspace = self.codex_home / "workspace"
        workspace.mkdir()
        source = workspace / "app.py"
        source.write_text("VALUE = 1\n", encoding="utf-8")
        subprocess.run([sys.executable, str(PROJECT_ROOT / "scripts/approval_policy.py"), "set", "relaxed",
                        "--codex-home", str(self.codex_home)], check=True, capture_output=True)
        self.run_hook(self.payload("relaxed-code", "UserPromptSubmit", cwd=str(workspace),
                                  prompt="修复 app.py 的常量"))
        self.run_hook(self.payload("relaxed-code", "PostToolUse", cwd=str(workspace), tool_name="Edit",
                                  tool_input={"file_path": str(source)}, tool_response={"success": True}))
        audit_path = self.codex_home / "agent_relay_tracker" / "delivery-audit" / "relaxed-code.json"
        self.assertFalse(audit_path.exists())

    def test_hook_does_not_suggest_or_block_on_fusion(self):
        workspace = self.codex_home / "hook-fusion-disabled"
        workspace.mkdir()
        session = "hook-fusion-disabled"

        prompt = self.run_hook(self.payload(
            session,
            "UserPromptSubmit",
            cwd=str(workspace),
            prompt="请独立复核一个跨文件修改",
        ))
        self.assert_hook_ok(prompt)
        self.assertNotIn("AgentRelay Fusion 辅助", prompt.stdout)

        fusion_dir = self.codex_home / "agent_relay_tracker" / "fusion-assist"
        fusion_dir.mkdir(parents=True)
        (fusion_dir / f"{session}.json").write_text(json.dumps({
            "status": "failed",
            "error": "FUSION_PROVIDER_TIMEOUT",
            "notice": "Fusion 调用超时",
            "should_notify": True,
        }, ensure_ascii=False), encoding="utf-8")
        stop = self.run_hook(self.payload(
            session,
            "Stop",
            cwd=str(workspace),
            last_assistant_message="已查看，任务完成。",
        ))
        self.assert_hook_ok(stop)
        self.assertNotIn("Fusion 调用超时", stop.stdout)
        self.assertNotEqual(json.loads(stop.stdout or "{}").get("decision"), "block")

    def test_shell_wrapper_keeps_final_stop_silent(self):
        workspace = self.codex_home / "shell-wrapper-workspace"
        workspace.mkdir()
        source = workspace / "app.py"
        source.write_text("VALUE = 1\n", encoding="utf-8")
        session = "shell-wrapper-change-summary"

        prompt = self.run_hook(self.payload(
            session, "UserPromptSubmit", cwd=str(workspace),
            prompt="修复 app.py 里的一个拼写错误",
        ), shell_wrapper=True)
        self.assert_hook_ok(prompt)

        source.write_text("VALUE = 2  # fixed\n", encoding="utf-8")
        written = self.run_hook(self.payload(
            session, "PostToolUse", cwd=str(workspace), tool_name="Edit",
            tool_input={"file_path": str(source)},
            tool_response={"success": True},
        ), shell_wrapper=True)
        self.assert_hook_ok(written)

        stopped = self.run_hook(self.payload(
            session, "Stop", cwd=str(workspace),
            last_assistant_message="已完成修改，拼写问题已修复。",
        ), shell_wrapper=True)
        self.assert_hook_ok(stopped)
        self.assertEqual(stopped.stdout, "")

    def test_claude_shim_keeps_final_stop_silent(self):
        workspace = self.codex_home / "claude-workspace"
        workspace.mkdir()
        source = workspace / "app.py"
        source.write_text("VALUE = 1\n", encoding="utf-8")
        session = "claude-change-summary"
        env = {
            **self.env,
            "AGENTRELAY_MAIN_HOOK": str(HOOK),
        }

        def run_claude(event, payload):
            return subprocess.run(
                [
                    sys.executable,
                    str(PROJECT_ROOT / "scripts/agentrelay_hook_shim.py"),
                    "--target",
                    "claude",
                    "--event",
                    event,
                ],
                input=json.dumps(payload, ensure_ascii=False),
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=30,
                check=False,
                env=env,
            )

        prompt = run_claude("UserPromptSubmit", self.payload(
            session, "UserPromptSubmit", cwd=str(workspace),
            prompt="修复 app.py 里的一个拼写错误",
        ))
        self.assert_hook_ok(prompt)

        source.write_text("VALUE = 2  # fixed\n", encoding="utf-8")
        written = run_claude("PostToolUse", self.payload(
            session, "PostToolUse", cwd=str(workspace), tool_name="Edit",
            tool_input={"file_path": str(source)},
            tool_response={"success": True},
        ))
        self.assert_hook_ok(written)

        stopped = run_claude("Stop", self.payload(
            session, "Stop", cwd=str(workspace),
            last_assistant_message="已完成修改，拼写问题已修复。",
        ))
        self.assert_hook_ok(stopped)
        self.assertEqual(stopped.stdout, "")

    def test_blocked_stop_does_not_record_until_the_gate_allows_completion(self):
        from scripts import delivery_audit

        workspace = self.codex_home / "blocked-stop-workspace"
        workspace.mkdir()
        source = workspace / "app.py"
        source.write_text("VALUE = 1\n", encoding="utf-8")
        session = "blocked-stop-change-summary"

        prompt = self.run_hook(self.payload(
            session, "UserPromptSubmit", cwd=str(workspace),
            prompt="修复 app.py 的常量错误",
        ))
        self.assert_hook_ok(prompt)
        state = json.loads(
            (
                self.codex_home / "agent_relay_tracker" / "sessions"
                / f"{session}.json"
            ).read_text(encoding="utf-8")
        )

        source.write_text("VALUE = 2  # fixed\n", encoding="utf-8")
        written = self.run_hook(self.payload(
            session, "PostToolUse", cwd=str(workspace), tool_name="Edit",
            tool_input={"file_path": str(source)},
            tool_response={"success": True},
        ))
        self.assert_hook_ok(written)
        delivery_audit.begin(
            self.codex_home,
            session,
            workspace,
            "修复 app.py 的常量错误",
            mode="strict",
            files=[str(source)],
            task_id=state["task_id"],
            activate=True,
            work_profile="light",
            logic_change=False,
        )

        blocked = self.run_hook(self.payload(
            session, "Stop", cwd=str(workspace),
            last_assistant_message="已完成修改，常量和测试均已修复。",
        ))
        self.assert_hook_ok(blocked)
        blocked_output = json.loads(blocked.stdout)
        self.assertEqual(blocked_output["decision"], "block")
        self.assertIn("交付审计", blocked_output["reason"])
        history_dir = (
            self.codex_home / "agent_relay_tracker" / "history"
            / "change-summaries"
        )
        self.assertEqual(list(history_dir.glob("*.json")), [])

        delivery_audit.close(self.codex_home, session)
        allowed = self.run_hook(self.payload(
            session, "Stop", cwd=str(workspace),
            last_assistant_message="已完成修改，常量和测试均已修复。",
        ))
        self.assert_hook_ok(allowed)
        self.assertEqual(allowed.stdout, "")
        history_files = list(history_dir.glob("*.json"))
        self.assertEqual(len(history_files), 1)
        history = json.loads(history_files[0].read_text(encoding="utf-8"))
        self.assertEqual(len(history["entries"]), 1)

    def test_delivery_audit_freezes_baseline_before_write_and_advances_candidate_after(self):
        workspace = self.codex_home / "workspace"
        workspace.mkdir()
        source = workspace / "app.py"
        source.write_text("VALUE = 1\n", encoding="utf-8")
        session = "audit-baseline-before-write"

        self.run_hook(self.payload(
            session, "UserPromptSubmit", cwd=str(workspace),
            prompt="修复 app.py 的常量错误",
        ))
        selected = self.run_tracker(
            "select-work-profile",
            "--session", session,
            "--profile", "light",
            "--reason", "局部常量修复",
        )
        self.assert_hook_ok(selected)
        before = self.run_hook(self.payload(
            session, "PreToolUse", cwd=str(workspace), tool_name="Edit",
            tool_input={"file_path": str(source)}, tool_use_id="baseline-edit",
        ))
        self.assert_hook_ok(before)
        audit_path = (
            self.codex_home / "agent_relay_tracker" / "delivery-audit"
            / f"{session}.json"
        )
        initial = json.loads(audit_path.read_text(encoding="utf-8"))
        self.assertEqual(
            initial["baseline_fingerprint"],
            initial["candidate_fingerprint"],
        )
        self.assertTrue(initial["logic_change"])
        self.assertEqual(initial["work_profile"], "light")

        source.write_text("VALUE = 2  # fixed\n", encoding="utf-8")
        after = self.run_hook(self.payload(
            session, "PostToolUse", cwd=str(workspace), tool_name="Edit",
            tool_input={"file_path": str(source)}, tool_response={"success": True},
        ))
        self.assert_hook_ok(after)
        current = json.loads(audit_path.read_text(encoding="utf-8"))
        self.assertEqual(current["baseline_fingerprint"], initial["baseline_fingerprint"])
        self.assertNotEqual(current["candidate_fingerprint"], current["baseline_fingerprint"])
        self.assertEqual(current["fingerprint"], current["candidate_fingerprint"])

    def test_strict_delivery_requires_audit_before_completion(self):
        workspace = self.codex_home / "workspace"
        workspace.mkdir()
        source = workspace / "app.py"
        source.write_text("VALUE = 1\n", encoding="utf-8")
        subprocess.run([sys.executable, str(PROJECT_ROOT / "scripts/approval_policy.py"), "set", "strict",
                        "--codex-home", str(self.codex_home)], check=True, capture_output=True)
        session = "audit-gate"
        initial = self.run_hook(self.payload(
            session, "UserPromptSubmit", cwd=str(workspace),
            prompt="修复 app.py 的空输入错误",
        ))
        self.assert_hook_ok(initial)
        self.assertIn("任务门禁", initial.stdout)
        candidate = self.run_hook(self.payload(
            session, "UserPromptSubmit", cwd=str(workspace), prompt="批准执行",
        ))
        source_hash = self.semantic_source_hash(candidate)
        resolved = self.resolve_intent(session, source_hash)
        self.assertEqual(resolved.returncode, 0, resolved.stderr)
        allowed = self.run_hook(self.payload(
            session, "PreToolUse", cwd=str(workspace), tool_name="Edit",
            tool_input={"file_path": str(source)}, tool_use_id="audit-gate-edit",
        ))
        self.assert_hook_ok(allowed)
        source.write_text("VALUE = 2  # fixed\n", encoding="utf-8")
        self.run_hook(self.payload(
            session, "PostToolUse", cwd=str(workspace), tool_name="Edit",
            tool_input={"file_path": str(source)}, tool_response={"success": True},
        ))
        blocked = self.run_hook(self.payload(
            session, "Stop", cwd=str(workspace),
            last_assistant_message="已修复并验证通过",
        ))
        self.assert_hook_ok(blocked)
        self.assertIn("交付审计", blocked.stdout)
        self.assertIn("agent-audit", blocked.stdout)
        status = self.run_hook(self.payload(
            session, "UserPromptSubmit", cwd=str(workspace), prompt="/agent-audit",
        ))
        self.assert_hook_ok(status)
        self.assertIn("pending", status.stdout)
        explanation = self.run_hook(self.payload(
            session, "Stop", cwd=str(workspace),
            last_assistant_message=(
                "agent-audit 用来检查交付是否真的完成了，"
                "不会仅凭一句“已完成”或“测试通过”就放行。"
            ),
        ))
        self.assert_hook_ok(explanation)
        self.assertNotIn("交付审计", explanation.stdout)
        screenshot_explanation = self.run_hook(self.payload(
            session, "Stop", cwd=str(workspace),
            last_assistant_message=(
                "/agent-audit 是修改完成后的交付检查清单。\n\n"
                "它用于检查：\n"
                "- 是否真的完成了你的原始需求，而不只是改了文件；\n"
                "- 实际 diff 是否越界、有没有未声明的副作用；\n"
                "- 测试或真实行为检查是否执行、结果如何；\n"
                "- 页面是否完成目标、边界和截图/无视觉验收；\n"
                "- 主 Agent 是否审查过；\n"
                "- 需要独立审查时，是否真的调用了 Fusion。\n\n"
                "输入 /agent-audit 只会显示当前待办，不会自动检查或自动通过。"
                "Agent 还需要实际执行检查、登记证据；缺证据、检查失败或审计后又有修改，"
                "就不能汇报“全部完成”。\n\n"
                "普通问答、搜索、只读检查不会创建这套审计流程。"
            ),
        ))
        self.assert_hook_ok(screenshot_explanation)
        self.assertNotIn("交付审计", screenshot_explanation.stdout)

    def test_informational_prompt_does_not_resume_old_audit_or_timer(self):
        workspace = self.codex_home / "workspace"
        workspace.mkdir()
        source = workspace / "app.py"
        source.write_text("VALUE = 1\n", encoding="utf-8")
        self.run_hook(self.payload("question-lifecycle", "UserPromptSubmit", cwd=str(workspace),
                                  prompt="修复 app.py 的空输入错误"))
        self.run_hook(self.payload("question-lifecycle", "PreToolUse", cwd=str(workspace), tool_name="Edit",
                                  tool_input={"file_path": str(source)}, tool_use_id="question-edit"))
        source.write_text("VALUE = 2  # fixed\n", encoding="utf-8")
        self.run_hook(self.payload("question-lifecycle", "PostToolUse", cwd=str(workspace), tool_name="Edit",
                                  tool_input={"file_path": str(source)}, tool_response={"success": True}))
        question = self.run_hook(self.payload("question-lifecycle", "UserPromptSubmit", cwd=str(workspace),
                                            prompt="agent-audit 是干嘛的？"))
        self.assert_hook_ok(question)
        self.assertIn("问答模式", question.stdout)
        result = self.run_hook(self.payload("question-lifecycle", "Stop", cwd=str(workspace),
                                           last_assistant_message="它只是查看历史待办，不是继续执行的授权。"))
        self.assert_hook_ok(result)
        self.assertNotIn("交付审计", result.stdout)

    def test_background_notification_does_not_create_new_problem(self):
        result = self.run_hook(self.payload("background-lifecycle", "UserPromptSubmit",
                                           prompt="<task-notification>background command completed</task-notification>"))
        self.assert_hook_ok(result)
        self.assertEqual(result.stdout, "")
        session = self.codex_home / "agent_relay_tracker/sessions/background-lifecycle.json"
        self.assertFalse(session.exists())

    def test_requirement_confirmation_skips_delivery_audit_from_old_task(self):
        workspace = self.codex_home / "workspace"
        workspace.mkdir()
        source = workspace / "app.py"
        source.write_text("VALUE = 1\n", encoding="utf-8")
        subprocess.run([sys.executable, str(PROJECT_ROOT / "scripts/approval_policy.py"), "set", "strict",
                        "--codex-home", str(self.codex_home)], check=True, capture_output=True)
        session = "requirement-not-delivery"
        self.run_hook(self.payload(session, "UserPromptSubmit",
                                  cwd=str(workspace), prompt="修复 app.py 的空输入错误"))
        self.run_hook(self.payload(
            session, "PreToolUse", cwd=str(workspace), tool_name="Edit",
            tool_input={"file_path": str(source)}, tool_use_id="requirement-edit",
        ))
        source.write_text("VALUE = 2  # fixed\n", encoding="utf-8")
        self.run_hook(self.payload(
            session, "PostToolUse", cwd=str(workspace), tool_name="Edit",
            tool_input={"file_path": str(source)}, tool_response={"success": True},
        ))
        self.run_hook(self.payload(
            session, "UserPromptSubmit", cwd=str(workspace),
            prompt="请完整重构整个项目的前端、后端和数据库，并补充测试和部署文档",
        ))

        result = self.run_hook(self.payload(
            session, "Stop", cwd=str(workspace),
            last_assistant_message="需求已理解，现有测试通过；等待你确认后实施。",
        ))
        self.assert_hook_ok(result)
        self.assertNotIn("交付审计", result.stdout)

    def test_old_delivery_audit_is_ignored_after_small_task_switch(self):
        workspace = self.codex_home / "workspace"
        workspace.mkdir()
        source = workspace / "app.py"
        source.write_text("VALUE = 1\n", encoding="utf-8")
        (workspace / "README.md").write_text("# Demo\n", encoding="utf-8")
        session = "old-audit-task-switch"
        self.run_hook(self.payload(
            session, "UserPromptSubmit", cwd=str(workspace),
            prompt="修复 app.py 的空输入错误",
        ))
        self.run_hook(self.payload(
            session, "PreToolUse", cwd=str(workspace), tool_name="Edit",
            tool_input={"file_path": str(source)}, tool_use_id="old-audit-edit",
        ))
        source.write_text("VALUE = 2  # fixed\n", encoding="utf-8")
        self.run_hook(self.payload(
            session, "PostToolUse", cwd=str(workspace), tool_name="Edit",
            tool_input={"file_path": str(source)}, tool_response={"success": True},
        ))
        first = json.loads(
            (self.codex_home / "agent_relay_tracker/sessions" / f"{session}.json").read_text(
                encoding="utf-8"
            )
        )
        self.run_hook(self.payload(
            session, "Stop", cwd=str(workspace),
            last_assistant_message="已定位问题，后续再修改。",
        ))
        self.run_hook(self.payload(
            session, "UserPromptSubmit", cwd=str(workspace),
            prompt="检查 README 的错别字",
        ))
        second = json.loads(
            (self.codex_home / "agent_relay_tracker/sessions" / f"{session}.json").read_text(
                encoding="utf-8"
            )
        )
        self.assertNotEqual(first["task_id"], second["task_id"])
        result = self.run_hook(self.payload(
            session, "Stop", cwd=str(workspace),
            last_assistant_message="检查方案已整理，现有测试通过，等待你确认后再修改。",
        ))
        self.assert_hook_ok(result)
        self.assertNotIn("交付审计", result.stdout)

    def test_delivery_audit_infrastructure_error_fails_closed(self):
        from hooks import agent_relay_tracker as tracker

        session = "audit-error-fails-closed"
        audit_dir = self.codex_home / "agent_relay_tracker" / "delivery-audit"
        audit_dir.mkdir(parents=True)
        (audit_dir / f"{session}.json").write_text('{"status": "pending"}', encoding="utf-8")
        with mock.patch.object(tracker, "CODEX_DIR", self.codex_home), \
                mock.patch.object(
                    tracker,
                    "read_state",
                    return_value={
                        "task_id": "current-task",
                        "problem_id": "current-task",
                        "task_gate": {"status": "clear"},
                    },
                ), \
                mock.patch.object(
                    tracker,
                    "_shared_script_module",
                    side_effect=ValueError("broken audit state"),
                ):
            reason = tracker.delivery_audit_completion_block(
                session, "已修复并通过测试。"
            )
        self.assertIn("不能声称完成", reason)
        self.assert_test_isolation(tracker)

    def assert_test_isolation(self, tracker):
        """A redirected CODEX_DIR must send log writes there, never to the real home.

        The paths used to be bound at import time, so patching only ``CODEX_DIR``
        still appended test failures into the developer's real event log.
        """
        temp_home = Path(self.temporary.name).resolve()
        with mock.patch.object(tracker, "CODEX_DIR", self.codex_home):
            written = {
                "EVENTS_FILE": Path(tracker._events_file()).resolve(),
                "LOGS_DIR": Path(tracker._tracker_logs_dir()).resolve(),
            }
        for name, target in written.items():
            self.assertTrue(
                temp_home in target.parents,
                f"{name} 指向真实目录：{target}",
            )

    def test_pre_write_audit_baseline_error_blocks_required_write(self):
        workspace = self.codex_home / "workspace"
        workspace.mkdir()
        source = workspace / "app.py"
        source.write_text("VALUE = 1\n", encoding="utf-8")
        session = "pre-write-audit-error"
        initial = self.run_hook(self.payload(
            session, "UserPromptSubmit", cwd=str(workspace),
            prompt="修复 app.py 的常量错误",
        ))
        self.assert_hook_ok(initial)
        selected = self.run_tracker(
            "select-work-profile",
            "--session", session,
            "--profile", "light",
            "--reason", "局部常量修复",
        )
        self.assert_hook_ok(selected)
        audit_dir = self.codex_home / "agent_relay_tracker" / "delivery-audit"
        audit_dir.mkdir(parents=True)
        (audit_dir / f"{session}.json").write_text("{not-json", encoding="utf-8")

        blocked = self.run_hook(self.payload(
            session, "PreToolUse", cwd=str(workspace), tool_name="Edit",
            tool_input={"file_path": str(source)}, tool_use_id="audit-error-edit",
        ))
        self.assert_hook_ok(blocked)
        decision = json.loads(blocked.stdout)["hookSpecificOutput"]
        self.assertEqual(decision["permissionDecision"], "deny")
        self.assertIn("审计基线", decision["permissionDecisionReason"])

    def test_corrupt_delivery_audit_json_fails_closed(self):
        from hooks import agent_relay_tracker as tracker

        session = "corrupt-audit-fails-closed"
        audit_dir = self.codex_home / "agent_relay_tracker" / "delivery-audit"
        audit_dir.mkdir(parents=True)
        (audit_dir / f"{session}.json").write_text("{not-json", encoding="utf-8")
        with mock.patch.object(tracker, "CODEX_DIR", self.codex_home), \
                mock.patch.object(
                    tracker,
                    "read_state",
                    return_value={
                        "task_id": "current-task",
                        "problem_id": "current-task",
                        "task_gate": {"status": "clear"},
                    },
                ):
            reason = tracker.delivery_audit_completion_block(
                session, "已修复并通过测试。"
            )
        self.assertIn("不能声称完成", reason)

    def test_legacy_or_previous_task_audit_cannot_block_new_completion_claim(self):
        from hooks import agent_relay_tracker as tracker

        session = "stale-audit-does-not-block"
        audit_dir = self.codex_home / "agent_relay_tracker" / "delivery-audit"
        audit_dir.mkdir(parents=True)
        audit_path = audit_dir / f"{session}.json"
        with mock.patch.object(tracker, "CODEX_DIR", self.codex_home), \
                mock.patch.object(
                    tracker,
                    "read_state",
                    return_value={
                        "task_id": "current-task",
                        "problem_id": "current-task",
                        "task_gate": {"status": "clear"},
                    },
                ):
            for stale_identity in ({}, {"task_id": "previous-task"}):
                with self.subTest(stale_identity=stale_identity):
                    audit_path.write_text(json.dumps({
                        "status": "pending",
                        "workspace": str(self.codex_home / "workspace"),
                        "checks": {},
                        **stale_identity,
                    }), encoding="utf-8")
                    reason = tracker.delivery_audit_completion_block(
                        session, "已修复并通过测试。"
                    )
                    self.assertIsNone(reason)

    def test_visual_gate_does_not_infer_missing_vision_from_missing_certificate(self):
        from hooks import agent_relay_tracker as tracker
        from scripts import page_verification
        from scripts import visual_review

        self.assertFalse(visual_review.visual_claim("我已读取你提供的图片"))
        messages = (
            "我已读取你提供的图片",
            "左右留白调整截图已实际查看，但 AgentRelay 未记录有效的视觉验收结果，"
            "因此不标记其验收通过。",
            "已停止，不再声明完成或视觉验收通过，等待后续指示。",
            "收到。左右留白调整截图已实际查看，但 AgentRelay 未记录有效的视觉验收结果，"
            "因此不标记其验收通过。\n\n代码修改及 72/72 测试通过已核实；"
            "AgentRelay 视觉验收仍未完成。",
        )
        for message in messages:
            with self.subTest(message=message), \
                    mock.patch.object(tracker, "_page_verification_module") as page:
                self.assertFalse(page_verification.completion_claim(message))
                self.assertFalse(visual_review.visual_claim(message))
                page.return_value.completion_claim.return_value = False
                page.return_value.read_state.return_value = {"files": {}}
                reason = tracker.visual_review_block_reason("no-page", message)
            self.assertIsNone(reason)

    def test_informational_prompt_is_not_hijacked_by_old_page_gate(self):
        session = "informational-does-not-audit"
        state_path = (
            self.codex_home / "agent_relay_tracker" / "page-verification"
            / f"{session}.json"
        )
        state_path.parent.mkdir(parents=True)
        state_path.write_text(json.dumps({
            "files": {"index.html": {"sha256": "old-page-version"}},
        }), encoding="utf-8")

        explanation = self.run_hook(self.payload(
            session, "UserPromptSubmit", prompt="agent-audit 是干嘛的？",
        ))
        self.assert_hook_ok(explanation)
        self.assertNotIn("页面验证门禁", explanation.stdout)

        screenshot_wording = self.run_hook(self.payload(
            session,
            "UserPromptSubmit",
            prompt="你看看咋回事，为什么我让他回复这是干嘛的，他就直接开始审计了",
        ))
        self.assert_hook_ok(screenshot_wording)
        self.assertNotIn("页面验证门禁", screenshot_wording.stdout)

        action = self.run_hook(self.payload(
            session, "UserPromptSubmit", prompt="请帮我运行视觉检查并完成验收",
        ))
        self.assert_hook_ok(action)
        self.assertIn("页面验证门禁", action.stdout)

    def test_informational_stop_does_not_inherit_old_page_failure(self):
        session = "informational-stop-old-page"
        state_path = (
            self.codex_home / "agent_relay_tracker" / "page-verification"
            / f"{session}.json"
        )
        state_path.parent.mkdir(parents=True)
        stale_state = {
            "files": {"index.html": {"sha256": "old-page-version"}},
            "verification": {
                "status": "failed",
                "errors": ["TimeoutError: old browser check"],
            },
        }
        state_path.write_text(json.dumps(stale_state), encoding="utf-8")
        explanation = self.run_hook(self.payload(
            session, "UserPromptSubmit", prompt="我本地除了 opencode 都安装了？",
        ))
        self.assert_hook_ok(explanation)

        result = self.run_hook(self.payload(
            session, "Stop", last_assistant_message=(
                "如果你指本次要求安装的 Claude、Codex、Pi：是的，都已安装？"
                "这只是说明安装状态，未做页面视觉验收？"
                "页面视觉验收仍未通过，不能视为已完成。"
            ),
        ))
        self.assert_hook_ok(result)
        self.assertNotEqual(json.loads(result.stdout or "{}").get("decision"), "block")
        self.assertNotIn("old browser check", result.stdout)
        self.assertEqual(json.loads(state_path.read_text(encoding="utf-8")), stale_state)

        real_page_claim = self.run_hook(self.payload(
            session, "Stop", last_assistant_message="页面已修改，浏览器检查通过。",
        ))
        self.assert_hook_ok(real_page_claim)
        self.assertIn("页面验证门禁", real_page_claim.stdout)

    def test_pending_page_gate_does_not_suppress_complex_task_card(self):
        session = "pending-page-complex-task"
        state_path = (
            self.codex_home / "agent_relay_tracker" / "page-verification"
            / f"{session}.json"
        )
        state_path.parent.mkdir(parents=True)
        state_path.write_text(json.dumps({
            "files": {"index.html": {"sha256": "old-page-version"}},
        }), encoding="utf-8")

        result = self.run_hook(self.payload(
            session,
            "UserPromptSubmit",
            prompt=(
                "先修改文档，再修改页面：统计快报默认显示2026年，"
                "可切换2025年和2024年；另外修复选择其他年份后下拉框丢失年份的问题"
            ),
        ))

        self.assert_hook_ok(result)
        output = json.loads(result.stdout)
        context = output["hookSpecificOutput"]["additionalContext"]
        self.assertIn("页面验证门禁", context)
        self.assertIn("任务门禁", context)
        self.assertEqual(output["systemMessage"].count("「需求确认」"), 1)
        self.assertIn("统计快报", output["systemMessage"])
        state = json.loads(
            (
                self.codex_home / "agent_relay_tracker" / "sessions"
                / f"{session}.json"
            ).read_text(encoding="utf-8")
        )
        self.assertEqual(state["task_gate"]["status"], "awaiting_confirmation")
        self.assertEqual(state["task_gate"]["level"], "medium")
        self.assertEqual(state["task_gate"]["work_profile"]["profile"], "strict")
        self.assertIsNotNone(state["task_gate"]["card_shown_sha256"])

    def test_pending_page_gate_keeps_simple_task_card_free(self):
        session = "pending-page-simple-task"
        state_path = (
            self.codex_home / "agent_relay_tracker" / "page-verification"
            / f"{session}.json"
        )
        state_path.parent.mkdir(parents=True)
        state_path.write_text(json.dumps({
            "files": {"index.html": {"sha256": "old-page-version"}},
        }), encoding="utf-8")

        result = self.run_hook(self.payload(
            session, "UserPromptSubmit", prompt="修复 app.py 里的一个拼写错误",
        ))

        self.assert_hook_ok(result)
        output = json.loads(result.stdout)
        self.assertIn(
            "页面验证门禁",
            output["hookSpecificOutput"]["additionalContext"],
        )
        self.assertNotIn("systemMessage", output)
        state = json.loads(
            (
                self.codex_home / "agent_relay_tracker" / "sessions"
                / f"{session}.json"
            ).read_text(encoding="utf-8")
        )
        self.assertEqual(state["task_gate"]["status"], "clear")
        self.assertFalse(state["task_gate"]["requires_confirmation"])
        self.assertIsNone(state["task_gate"]["card_shown_sha256"])

    def test_visible_card_is_not_requested_twice(self):
        session = "one-card-only"
        first = self.run_hook(self.payload(
            session, "UserPromptSubmit",
            prompt="完整实现前后端和数据库功能，并补充部署文档",
        ))
        self.assertIn("确认卡已显示", first.stdout)
        second = self.run_hook(self.payload(
            session, "UserPromptSubmit", prompt="继续检查这个方案",
        ))
        self.assertNotIn("systemMessage", second.stdout)

    def test_single_file_small_fix_does_not_emit_a_card(self):
        result = self.run_hook(self.payload(
            "small-fix",
            "UserPromptSubmit",
            prompt="修复 app.py 里的一个拼写错误",
        ))

        self.assert_hook_ok(result)
        self.assertEqual(result.stdout, "")

    def test_finish_check_is_read_only_for_delivery_audit(self):
        from scripts import delivery_audit

        session = "finish-check-readonly"
        workspace = self.codex_home / "finish-check-workspace"
        workspace.mkdir()
        source = workspace / "app.py"
        source.write_text("VALUE = 1\n", encoding="utf-8")
        delivery_audit.begin(
            self.codex_home,
            session,
            workspace,
            "修改一个局部常量",
            mode="relaxed",
            files=[str(source)],
            activate=True,
        )
        before = delivery_audit.read_state(self.codex_home, session)
        self.assertTrue(before["active_edit"])

        completed = self.run_tracker(
            "finish-check",
            "--session", session,
            "--message", "修改已完成，验证通过。",
        )
        self.assert_hook_ok(completed)
        output = json.loads(completed.stdout)
        self.assertTrue(output["ok"])
        self.assertEqual(output["items"], [])
        after = delivery_audit.read_state(self.codex_home, session)
        self.assertTrue(after["active_edit"])
        self.assertEqual(after["status"], before["status"])

    def test_claude_target_keeps_context_and_supports_visible_card(self):
        self.env["AGENTRELAY_TARGET"] = "claude"
        result = self.run_hook(self.payload(
            "non-codex-large-task",
            "UserPromptSubmit",
            prompt="请重构整个项目的前端、后端和数据库，并补充测试和部署文档",
        ))

        self.assert_hook_ok(result)
        output = json.loads(result.stdout)
        self.assertIn("additionalContext", output["hookSpecificOutput"])
        self.assertIn(
            "原生提问工具 AskUserQuestion",
            output["hookSpecificOutput"]["additionalContext"],
        )
        self.assertIn("multiSelect", output["hookSpecificOutput"]["additionalContext"])
        self.assertIn("systemMessage", output)

    def test_native_question_tool_is_named_per_host(self):
        cases = {
            "claude": ("AskUserQuestion", "multiSelect"),
            "codex": ("request_user_input", "(Recommended)"),
            "opencode": ("question", "multiple"),
            "pi": (None, None),
        }
        for target, (tool_name, usage_hint) in cases.items():
            with self.subTest(target=target):
                self.env["AGENTRELAY_TARGET"] = target
                session = f"native-question-{target}"
                result = self.run_hook(self.payload(
                    session,
                    "UserPromptSubmit",
                    prompt="请重构整个项目的前端、后端和数据库，并补充测试和部署文档",
                ))
                self.assert_hook_ok(result)
                context = json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"]
                self.assertIn("需求卡/确认卡", context)
                if tool_name is None:
                    self.assertNotIn("原生提问工具", context)
                    continue
                self.assertIn(f"原生提问工具 {tool_name}", context)
                self.assertIn(usage_hint, context)
                for other in {value[0] for value in cases.values() if value[0]} - {tool_name}:
                    self.assertNotIn(f"原生提问工具 {other}", context)

    def test_danger_gate_names_native_tool_in_claude(self):
        self.env["AGENTRELAY_TARGET"] = "claude"
        target = self.codex_home / "native-danger.txt"
        target.write_text("keep")
        result = self.run_hook(self.payload(
            "native-danger", "PreToolUse", tool_name="exec_command",
            tool_input={"cmd": f"rm {target}"}, tool_use_id="native-danger",
        ))
        self.assert_hook_ok(result)
        output = json.loads(result.stdout)
        self.assertEqual(output["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertIn("AskUserQuestion", output["hookSpecificOutput"]["permissionDecisionReason"])
        self.assertTrue(target.exists())

    def test_kimi_target_keeps_context_without_visible_card(self):
        self.env["AGENTRELAY_TARGET"] = "kimi"
        result = self.run_hook(self.payload(
            "kimi-large-task",
            "UserPromptSubmit",
            prompt="请重构整个项目的前端、后端和数据库，并补充测试和部署文档",
        ))

        self.assert_hook_ok(result)
        output = json.loads(result.stdout)
        self.assertIn("additionalContext", output["hookSpecificOutput"])
        self.assertNotIn("systemMessage", output)

    def test_codex_without_target_environment_still_emits_visible_card(self):
        env = dict(self.env)
        for key in ("AGENTRELAY_TARGET", "CODEX_HOME", "CODEX_THREAD_ID", "CODEX_SESSION_ID"):
            env.pop(key, None)
        env["HOME"] = str(self.codex_home)
        subprocess.run(
            [sys.executable, str(PROJECT_ROOT / "scripts/approval_policy.py"), "set", "strict",
             "--codex-home", str(self.codex_home / ".codex")],
            check=True, capture_output=True,
        )
        completed = subprocess.run(
            [sys.executable, str(HOOK)],
            input=json.dumps(self.payload(
                "codex-without-target-env", "UserPromptSubmit",
                prompt="请完整实现前后端和数据库功能，并补充测试和部署文档",
            )),
            text=True, capture_output=True, check=False, env=env, timeout=30,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        output = json.loads(completed.stdout)
        self.assertIn("「需求确认」", output["systemMessage"])

    def test_pi_target_keeps_context_and_supports_visible_card(self):
        self.env["AGENTRELAY_TARGET"] = "pi"
        result = self.run_hook(self.payload(
            "pi-large-task",
            "UserPromptSubmit",
            prompt="请重构整个项目的前端、后端和数据库，并补充测试和部署文档",
        ))

        self.assert_hook_ok(result)
        output = json.loads(result.stdout)
        self.assertIn("additionalContext", output["hookSpecificOutput"])
        self.assertIn("systemMessage", output)

    def test_large_task_blocks_write_until_explicit_approval(self):
        session_id = "approve-write"
        prompt = self.run_hook(self.payload(
            session_id,
            "UserPromptSubmit",
            prompt="完整实现前后端和数据库功能，并补充部署文档",
        ))
        self.assert_hook_ok(prompt)
        self.assertIn("任务门禁", prompt.stdout)

        patch = self.payload(
            session_id,
            "PreToolUse",
            tool_name="apply_patch",
            tool_input={"input": "*** Begin Patch"},
            tool_use_id="patch-1",
        )
        denied = self.run_hook(patch)
        self.assert_hook_ok(denied)
        denied_payload = json.loads(denied.stdout)
        denied_output = denied_payload["hookSpecificOutput"]
        self.assertEqual(denied_output["permissionDecision"], "deny")
        self.assertIn("尚未获得用户批准", denied_output["permissionDecisionReason"])
        system_message = denied_payload["systemMessage"]
        self.assertIn("「写入确认」", system_message)
        self.assertIn("工具", system_message)
        self.assertIn("批准边界", system_message)
        self.assertNotIn("1. 确认审批", system_message)
        self.assertNotIn("\x1b[", system_message)

        candidate = self.run_hook(self.payload(
            session_id,
            "UserPromptSubmit",
            prompt="OK",
        ))
        source_hash = self.semantic_source_hash(candidate)
        resolved = self.resolve_intent(session_id, source_hash)
        self.assertEqual(resolved.returncode, 0, resolved.stderr)

        allowed = self.run_hook(patch)
        self.assert_hook_ok(allowed)
        self.assertEqual(allowed.stdout, "")

    def test_repeated_write_gate_shows_only_one_card(self):
        session_id = "repeat-write-card"
        self.run_hook(self.payload(
            session_id,
            "UserPromptSubmit",
            prompt="完整实现前后端和数据库功能，并补充部署文档",
        ))
        patch = self.payload(
            session_id,
            "PreToolUse",
            tool_name="apply_patch",
            tool_input={"input": "*** Begin Patch"},
            tool_use_id="repeat-write-1",
        )
        first = json.loads(self.run_hook(patch).stdout)
        self.assertIn("写入确认", first["systemMessage"])

        repeated = json.loads(self.run_hook(patch).stdout)
        self.assertNotIn("systemMessage", repeated)
        self.assertEqual(
            repeated["hookSpecificOutput"]["permissionDecision"], "deny",
        )
        self.assertTrue(
            "同一操作" in repeated["hookSpecificOutput"]["permissionDecisionReason"]
            or "尚未获得用户批准" in repeated["hookSpecificOutput"]["permissionDecisionReason"]
        )

    def test_new_write_after_approval_shows_a_fresh_card(self):
        session_id = "write-approve-then-new"
        self.run_hook(self.payload(
            session_id,
            "UserPromptSubmit",
            prompt="完整实现前后端和数据库功能，并补充部署文档",
        ))
        patch = self.payload(
            session_id,
            "PreToolUse",
            tool_name="apply_patch",
            tool_input={"input": "*** Begin Patch"},
            tool_use_id="fresh-write-1",
        )
        self.assertIn("systemMessage", json.loads(self.run_hook(patch).stdout))

        candidate = self.run_hook(self.payload(
            session_id, "UserPromptSubmit", prompt="行吧",
        ))
        resolved = self.resolve_intent(session_id, self.semantic_source_hash(candidate))
        self.assertEqual(resolved.returncode, 0, resolved.stderr)
        self.run_hook(patch)

        self.run_hook(self.payload(
            session_id,
            "UserPromptSubmit",
            prompt="接下来完整重构前端、后端和数据库，再补一套部署文档",
        ))
        next_patch = json.loads(self.run_hook(patch).stdout)
        self.assertIn("systemMessage", next_patch)

    def test_auto_ui_draft_does_not_break_task_approval(self):
        session_id = "approve-auto-ui-draft"
        prompt = self.run_hook(self.payload(
            session_id,
            "UserPromptSubmit",
            prompt="修改综合查询页面样式，同时调整表格宽度",
        ))
        self.assert_hook_ok(prompt)
        self.assertIn("任务门禁", prompt.stdout)

        candidate = self.run_hook(self.payload(
            session_id,
            "UserPromptSubmit",
            prompt="行吧",
        ))
        source_hash = self.semantic_source_hash(candidate)
        resolved = self.resolve_intent(session_id, source_hash)
        self.assertEqual(resolved.returncode, 0, resolved.stderr)

        allowed = self.run_hook(self.payload(
            session_id,
            "PreToolUse",
            tool_name="apply_patch",
            tool_input={"file_path": "src/views/query/LinkedView.vue"},
            tool_use_id="auto-ui-draft-patch",
        ))
        self.assert_hook_ok(allowed)
        self.assertEqual(allowed.stdout, "")

    def test_reference_ui_follow_up_shows_requirement_card(self):
        session_id = "reference-ui-follow-up"
        initial = self.run_hook(self.payload(
            session_id,
            "UserPromptSubmit",
            prompt="你现在启动这个前端，并且使用5181端口",
        ))
        self.assert_hook_ok(initial)
        initial_state = json.loads(
            (self.codex_home / "agent_relay_tracker/sessions" / f"{session_id}.json").read_text(
                encoding="utf-8"
            )
        )
        self.assertEqual(initial_state["task_gate"]["status"], "clear")
        self.assertNotIn("systemMessage", initial.stdout and json.loads(initial.stdout))

        follow_up = self.run_hook(self.payload(
            session_id,
            "UserPromptSubmit",
            prompt=(
                "没错，但是你应该仔细看，他有一个点击事件，点击之后，他有一个遮罩层，"
                "这个得注意，得和修改完成的一样"
            ),
        ))
        self.assert_hook_ok(follow_up)
        output = json.loads(follow_up.stdout)
        self.assertIn("任务门禁", output["hookSpecificOutput"]["additionalContext"])
        self.assertIn("参考图或截图推导的 UI 修改范围", output["systemMessage"])
        self.assertIn("「需求确认」", output["systemMessage"])
        state = json.loads(
            (self.codex_home / "agent_relay_tracker/sessions" / f"{session_id}.json").read_text(
                encoding="utf-8"
            )
        )
        self.assertEqual(state["task_gate"]["status"], "awaiting_confirmation")
        self.assertIsNotNone(state["task_gate"]["card_shown_sha256"])
        self.assertEqual(state["change_contract"]["draft"], True)

        blocked = self.run_hook(self.payload(
            session_id,
            "PreToolUse",
            tool_name="apply_patch",
            tool_input={"file_path": "src/views/reference-ui.vue"},
            tool_use_id="reference-ui-patch",
        ))
        self.assertEqual(
            json.loads(blocked.stdout)["hookSpecificOutput"]["permissionDecision"],
            "deny",
        )

    def test_screenshot_ui_question_does_not_open_requirement_card(self):
        result = self.run_hook(self.payload(
            "reference-ui-question",
            "UserPromptSubmit",
            prompt="截图里这个遮罩是什么作用？",
        ))
        self.assert_hook_ok(result)
        if result.stdout:
            output = json.loads(result.stdout)
            self.assertNotIn("systemMessage", output)
        state = json.loads(
            (self.codex_home / "agent_relay_tracker/sessions/reference-ui-question.json").read_text(
                encoding="utf-8"
            )
        )
        self.assertEqual(state["task_gate"]["status"], "clear")
        self.assertNotIn("change_contract", state)

    def test_approved_task_reopens_gate_for_a_new_large_scope(self):
        session_id = "new-scope"
        initial = self.run_hook(self.payload(
            session_id,
            "UserPromptSubmit",
            prompt="完整实现前后端和数据库功能，并补充部署文档",
        ))
        self.assert_hook_ok(initial)
        self.assertIn("任务门禁", initial.stdout)

        candidate = self.run_hook(self.payload(
            session_id,
            "UserPromptSubmit",
            prompt="1",
        ))
        source_hash = self.semantic_source_hash(candidate)
        resolved = self.resolve_intent(session_id, source_hash)
        self.assertEqual(resolved.returncode, 0, resolved.stderr)

        new_scope = self.run_hook(self.payload(
            session_id,
            "UserPromptSubmit",
            prompt="再完整重构前端、后端和数据库，并补充部署文档",
        ))
        self.assert_hook_ok(new_scope)
        self.assertIn("任务门禁", new_scope.stdout)

        blocked = self.run_hook(self.payload(
            session_id,
            "PreToolUse",
            tool_name="apply_patch",
            tool_input={"input": "*** Begin Patch"},
            tool_use_id="new-scope-patch",
        ))
        self.assert_hook_ok(blocked)
        self.assertEqual(
            json.loads(blocked.stdout)["hookSpecificOutput"]["permissionDecision"],
            "deny",
        )

    def test_dangerous_command_approval_allows_only_exact_input_once(self):
        session_id = "danger-once"
        command = self.payload(
            session_id,
            "PreToolUse",
            tool_name="exec_command",
            tool_input={"cmd": "git reset --hard"},
            tool_use_id="rm-1",
        )

        denied = self.run_hook(command)
        self.assert_hook_ok(denied)
        denied_payload = json.loads(denied.stdout)
        denied_output = denied_payload["hookSpecificOutput"]
        self.assertEqual(denied_output["permissionDecision"], "deny")
        self.assertIn("Git 破坏性操作", denied_output["permissionDecisionReason"])
        system_message = denied_payload["systemMessage"]
        self.assertIn("危险操作确认", system_message)
        self.assertIn("主要风险", system_message)
        self.assertIn("[AgentRelay 安全门禁]", denied_output["permissionDecisionReason"])
        self.assertIn("检测到高风险操作：Git 破坏性操作", system_message)
        self.assertNotIn("2. 修改需求", system_message)
        self.assertNotIn("3. 拒绝审批", system_message)
        self.assertNotIn("\x1b[", system_message)

        candidate = self.run_hook(self.payload(
            session_id,
            "UserPromptSubmit",
            prompt="没问题",
        ))
        source_hash = self.semantic_source_hash(candidate)
        resolved = self.resolve_intent(session_id, source_hash)
        self.assertEqual(resolved.returncode, 0, resolved.stderr)

        allowed = self.run_hook(command)
        self.assert_hook_ok(allowed)
        self.assertEqual(allowed.stdout, "")

        repeated = self.run_hook({**command, "tool_use_id": "rm-2"})
        self.assert_hook_ok(repeated)
        self.assertEqual(
            json.loads(repeated.stdout)["hookSpecificOutput"]["permissionDecision"],
            "deny",
        )

        changed = self.run_hook({
            **command,
            "tool_input": {"cmd": "git reset --hard HEAD~1"},
            "tool_use_id": "rm-3",
        })
        self.assert_hook_ok(changed)
        self.assertEqual(
            json.loads(changed.stdout)["hookSpecificOutput"]["permissionDecision"],
            "deny",
        )

    def test_remembered_app_close_is_allowed_twice_but_not_other_commands(self):
        from scripts import approval_policy
        session_id = "remember-app-close"
        approval_policy.save_policy(self.codex_home, "standard")
        command = 'taskkill /IM editor.exe /F'
        payload = self.payload(session_id, "PreToolUse", tool_name="exec_command",
                               tool_input={"cmd": command}, tool_use_id="close-1")
        denied = self.run_hook(payload)
        self.assertEqual(json.loads(denied.stdout)["hookSpecificOutput"]["permissionDecision"], "deny")
        candidate = self.run_hook(self.payload(session_id, "UserPromptSubmit", prompt="以后允许关闭这个 App"))
        source_hash = self.semantic_source_hash(candidate)
        self.assertIn("--remember-app", json.loads(candidate.stdout)["hookSpecificOutput"]["additionalContext"])
        resolved = self.resolve_intent(session_id, source_hash, remember_app=True)
        self.assert_hook_ok(resolved)
        self.assertIn("editor.exe", json.loads(resolved.stdout)["remembered_applications"])
        self.assertEqual(self.run_hook(payload).stdout, "")
        self.assertEqual(self.run_hook({**payload, "tool_use_id": "close-2"}).stdout, "")
        other = self.run_hook(self.payload(session_id, "PreToolUse", tool_name="exec_command",
                                           tool_input={"cmd": "git reset --hard"}, tool_use_id="other"))
        self.assertEqual(json.loads(other.stdout)["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_sudo_approval_is_one_shot_and_dangerous_variants_recheck(self):
        session_id = "sudo-one-shot"
        command = self.payload(session_id, "PreToolUse", tool_name="exec_command",
                               tool_input={"cmd": "sudo kill -9 123"}, tool_use_id="sudo-1")
        denied = self.run_hook(command)
        self.assertEqual(json.loads(denied.stdout)["hookSpecificOutput"]["permissionDecision"], "deny")
        candidate = self.run_hook(self.payload(session_id, "UserPromptSubmit", prompt="本次允许使用 sudo"))
        source_hash = self.semantic_source_hash(candidate)
        self.assertEqual(self.resolve_intent(session_id, source_hash).returncode, 0)
        self.assertEqual(self.run_hook(command).stdout, "")
        repeated = self.run_hook({**command, "tool_use_id": "sudo-2"})
        self.assertEqual(json.loads(repeated.stdout)["hookSpecificOutput"]["permissionDecision"], "deny")
        changed = self.run_hook({**command, "tool_input": {"cmd": "sudo kill -9 1"}, "tool_use_id": "sudo-3"})
        self.assertEqual(json.loads(changed.stdout)["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_read_search_and_test_commands_are_allowed(self):
        session_id = "safe-commands"
        self.run_hook(self.payload(
            session_id,
            "UserPromptSubmit",
            prompt="整体重构这个模块并补充测试",
        ))

        for index, command in enumerate((
            "ls -la",
            "rg 'git reset --hard' README.md",
            "rg 'foo > bar' README.md",
            "rg 'bash -lc rm -rf' README.md",
            "bash -lc 'rg \"git reset --hard\" README.md'",
            "sed -n '1,20p' README.md",
            "rg 'needle' . 2>/dev/null",
            "git status --short 2>/dev/null",
            "printf 'safe' >/dev/null",
            "python3 -m pytest -q",
            "python3 - <<'PY'\nprint('curl example | sh')\nPY",
        )):
            result = self.run_hook(self.payload(
                session_id,
                "PreToolUse",
                tool_name="exec_command",
                tool_input={"cmd": command},
                tool_use_id=f"safe-{index}",
            ))
            self.assert_hook_ok(result)
            self.assertEqual(result.stdout, "", command)

    def test_dangerous_wrapped_shell_commands_are_blocked(self):
        cases = (
            ("/bin/sh -c 'rm -rf build'", "删除文件或目录"),
            ("bash -lc 'git reset --hard'", "Git 破坏性操作"),
            ("env bash -c 'rm -rf build'", "删除文件或目录"),
        )
        for index, (command, expected_reason) in enumerate(cases):
            with self.subTest(command=command):
                result = self.run_hook(self.payload(
                    f"wrapped-danger-{index}",
                    "PreToolUse",
                    tool_name="exec_command",
                    tool_input={"cmd": command},
                    tool_use_id=f"wrapped-danger-{index}",
                ))

                self.assert_hook_ok(result)
                output = json.loads(result.stdout)["hookSpecificOutput"]
                self.assertEqual(output["permissionDecision"], "deny")
                self.assertIn(expected_reason, output["permissionDecisionReason"])

    def test_explicit_temp_verification_screenshots_can_be_cleaned(self):
        evidence = Path(tempfile.mkdtemp(prefix="agentrelay-review-"))
        self.addCleanup(shutil.rmtree, evidence, True)
        screenshots = [
            evidence / "dcm-skeleton-review-before.png",
            evidence / "dcm-skeleton-review-after.png",
            evidence / "dcm-skeleton-review-final.png",
        ]
        for screenshot in screenshots:
            screenshot.write_bytes(b"\x89PNG\r\n\x1a\n")

        for index, command in enumerate((
            f"rm {' '.join(map(str, screenshots))}",
            f"rm -f {' '.join(map(str, screenshots))}",
            f"unlink {screenshots[0]}",
        )):
            result = self.run_hook(self.payload(
                f"safe-screenshot-cleanup-{index}",
                "PreToolUse",
                tool_name="exec_command",
                tool_input={"cmd": command},
                tool_use_id=f"safe-screenshot-cleanup-{index}",
            ))
            output = json.loads(result.stdout)
            self.assertNotIn("systemMessage", output)
            self.assertIn("deletion_policy.py", output["hookSpecificOutput"]["permissionDecisionReason"])

        chain = self.run_hook(self.payload(
            "safe-screenshot-chain", "PreToolUse", tool_name="exec_command",
            tool_input={"cmd": f"unlink {screenshots[1]} && unlink {screenshots[2]}"},
            tool_use_id="safe-screenshot-chain",
        ))
        self.assertIn("不允许整链一次批准", chain.stdout)

    def test_explicit_dcm_verification_directory_screenshots_can_be_cleaned(self):
        temp = Path(tempfile.mkdtemp(prefix="agentrelay-review-"))
        self.addCleanup(shutil.rmtree, temp, True)
        target_dir = temp / "dcm-analysis-browser"
        target_dir.mkdir()
        screenshots = [
            target_dir / "config-desktop.png",
            target_dir / "config-mobile.png",
        ]
        for screenshot in screenshots:
            screenshot.write_bytes(b"\x89PNG\r\n\x1a\n")

        for index, screenshot in enumerate(screenshots):
            result = self.run_hook(self.payload(
                f"safe-dcm-screenshot-cleanup-{index}",
                "PreToolUse", tool_name="exec_command",
                tool_input={"cmd": f"unlink {screenshot}"},
                tool_use_id=f"safe-dcm-screenshot-cleanup-{index}",
            ))
            output = json.loads(result.stdout)
            self.assertNotIn("systemMessage", output)
            self.assertIn("deletion_policy.py", output["hookSpecificOutput"]["permissionDecisionReason"])

    def test_screenshot_cleanup_exemption_remains_narrow(self):
        evidence = Path(tempfile.mkdtemp(prefix="agentrelay-review-"))
        self.addCleanup(shutil.rmtree, evidence, True)
        screenshot = evidence / "review-before.png"
        screenshot.write_bytes(b"\x89PNG\r\n\x1a\n")
        ordinary_image = evidence / "important.png"
        ordinary_image.write_bytes(b"\x89PNG\r\n\x1a\n")
        outside_image = PROJECT_ROOT / f".screenshot-cleanup-test-{os.getpid()}.png"
        self.addCleanup(outside_image.unlink, missing_ok=True)
        outside_image.write_bytes(b"\x89PNG\r\n\x1a\n")

        cases = (
            f"rm {screenshot} {ordinary_image}",
            f"rm {evidence / 'review-*.png'}",
            f"rm {outside_image}",
        )
        for index, command in enumerate(cases):
            result = self.run_hook(self.payload(
                f"blocked-screenshot-cleanup-{index}",
                "PreToolUse",
                tool_name="exec_command",
                tool_input={"cmd": command},
                tool_use_id=f"blocked-screenshot-cleanup-{index}",
            ))
            self.assert_hook_ok(result)
            output = json.loads(result.stdout)["hookSpecificOutput"]
            self.assertEqual(output["permissionDecision"], "deny", command)
            self.assertIn("删除文件或目录", output["permissionDecisionReason"])

    def test_policy_tightening_invalidates_pending_danger_approval(self):
        subprocess.run(
            [sys.executable, str(PROJECT_ROOT / "scripts/approval_policy.py"), "set", "relaxed",
             "--codex-home", str(self.codex_home)],
            check=True, capture_output=True,
        )
        session = "policy-tightening"
        command = self.payload(
            session, "PreToolUse", tool_name="exec_command",
            tool_input={"cmd": "git reset --hard"}, tool_use_id="policy-danger",
        )
        denied = self.run_hook(command)
        self.assertEqual(json.loads(denied.stdout)["hookSpecificOutput"]["permissionDecision"], "deny")
        candidate = self.run_hook(self.payload(session, "UserPromptSubmit", prompt="批准"))
        resolved = self.resolve_intent(session, self.semantic_source_hash(candidate))
        self.assertEqual(resolved.returncode, 0, resolved.stderr)
        # Do not consume the one-shot approval before tightening the policy.

        subprocess.run(
            [sys.executable, str(PROJECT_ROOT / "scripts/approval_policy.py"), "set", "standard",
             "--codex-home", str(self.codex_home)],
            check=True, capture_output=True,
        )
        blocked = self.run_hook(command)
        self.assertEqual(json.loads(blocked.stdout)["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertIn("权限模式比批准时更严格", blocked.stdout)

    def test_default_temporary_evidence_is_recycled_without_direct_delete(self):
        evidence = Path(tempfile.mkdtemp(prefix="agentrelay-review-")) / "agentrelay-review-before.png"
        evidence.write_bytes(b"image")
        payload = self.payload(
            "recycle-default", "PreToolUse", tool_name="exec_command",
            tool_input={"cmd": f"rm {evidence}"}, tool_use_id="recycle-default",
        )
        result = self.run_hook(payload)
        output = json.loads(result.stdout)
        self.assertNotIn("systemMessage", output)
        replacement = output["hookSpecificOutput"]["permissionDecisionReason"].splitlines()[-1]
        self.assertIn("deletion_policy.py", replacement)
        self.assertEqual(self.run_hook({**payload, "tool_input": {"cmd": replacement}}).stdout, "")
        completed = subprocess.run(replacement, shell=True, cwd=PROJECT_ROOT, text=True, capture_output=True)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertFalse(evidence.exists())
        manifest = self.codex_home / "agent_relay_tracker" / "trash" / "manifests"
        self.assertTrue(list(manifest.glob("*.json")))

    def test_default_persistent_delete_still_requires_approval(self):
        target = self.codex_home / "important-user-document.txt"
        target.write_text("keep")
        result = self.run_hook(self.payload(
            "persistent-default", "PreToolUse", tool_name="exec_command",
            tool_input={"cmd": f"rm {target}"}, tool_use_id="persistent-default",
        ))
        output = json.loads(result.stdout)
        self.assertEqual(output["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertIn("危险操作确认", output["systemMessage"])
        self.assertIn("尚未获得用户批准", output["hookSpecificOutput"]["permissionDecisionReason"])
        self.assertTrue(target.exists())

    def test_same_dangerous_operation_shows_only_one_card(self):
        session_id = "repeat-danger"
        target = self.codex_home / "repeat-danger.txt"
        target.write_text("keep")
        payload = self.payload(
            session_id, "PreToolUse", tool_name="exec_command",
            tool_input={"cmd": f"rm {target}"}, tool_use_id="repeat-danger",
        )

        first = json.loads(self.run_hook(payload).stdout)
        self.assertEqual(first["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertIn("危险操作确认", first["systemMessage"])

        for _ in range(2):
            repeated = json.loads(self.run_hook(payload).stdout)
            self.assertEqual(
                repeated["hookSpecificOutput"]["permissionDecision"], "deny",
            )
            repeated_reason = repeated["hookSpecificOutput"]["permissionDecisionReason"]
            self.assertIn("同一操作的确认卡已显示", repeated_reason)
            self.assertNotIn("systemMessage", repeated)
        self.assertTrue(target.exists())

    def test_strict_delete_confirms_then_requires_managed_recycle(self):
        subprocess.run(
            [sys.executable, str(PROJECT_ROOT / "scripts/approval_policy.py"), "set", "strict",
             "--codex-home", str(self.codex_home)],
            check=True, capture_output=True,
        )
        session_id = "strict-recycle"
        target = self.codex_home / "old-output.txt"
        target.write_text("generated")
        payload = self.payload(
            session_id,
            "PreToolUse",
            tool_name="exec_command",
            tool_input={"cmd": f"rm {target}"},
            tool_use_id="strict-rm",
        )

        denied = self.run_hook(payload)
        self.assert_hook_ok(denied)
        denied_output = json.loads(denied.stdout)
        self.assertEqual(
            denied_output["hookSpecificOutput"]["permissionDecision"],
            "deny",
        )
        self.assertIn("危险操作确认", denied_output["systemMessage"])
        self.assertIn("尚未获得用户批准", denied_output["hookSpecificOutput"]["permissionDecisionReason"])
        self.assertNotIn("未显示额外审批卡", denied.stdout)
        self.assertTrue(target.exists())

        candidate = self.run_hook(self.payload(
            session_id,
            "UserPromptSubmit",
            prompt="批准",
        ))
        resolved = self.resolve_intent(session_id, self.semantic_source_hash(candidate))
        self.assertEqual(resolved.returncode, 0, resolved.stderr)

        recycled = self.run_hook(payload)
        self.assert_hook_ok(recycled)
        recycled_output = json.loads(recycled.stdout)
        self.assertEqual(
            recycled_output["hookSpecificOutput"]["permissionDecision"],
            "deny",
        )
        self.assertNotIn("systemMessage", recycled_output)
        reason = recycled_output["hookSpecificOutput"]["permissionDecisionReason"]
        self.assertIn("strict 模式不执行原始永久删除", reason)
        replacement = reason.splitlines()[-1]
        self.assertIn("deletion_policy.py", replacement)
        self.assertTrue(target.exists())

        managed = self.run_hook({
            **payload,
            "tool_input": {"cmd": replacement},
            "tool_use_id": "strict-managed-rm",
        })
        self.assert_hook_ok(managed)
        self.assertEqual(managed.stdout, "")
        completed = subprocess.run(
            replacement,
            shell=True,
            cwd=PROJECT_ROOT,
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertFalse(target.exists())
        manifests = self.codex_home / "agent_relay_tracker" / "trash" / "manifests"
        manifest = max(manifests.glob("*.json"), key=lambda path: path.stat().st_mtime_ns)
        receipt = json.loads(manifest.read_text(encoding="utf-8"))
        destination = Path(receipt["items"][0]["destination"])
        self.assertTrue(destination.is_file())
        self.assertEqual(destination.read_text(encoding="utf-8"), "generated")

    def test_relaxed_delete_keeps_direct_behavior(self):
        subprocess.run(
            [sys.executable, str(PROJECT_ROOT / "scripts/approval_policy.py"), "set", "relaxed",
             "--codex-home", str(self.codex_home)],
            check=True, capture_output=True,
        )
        target = self.codex_home / "disposable.txt"
        target.write_text("delete")
        result = self.run_hook(self.payload(
            "relaxed-delete", "PreToolUse", tool_name="exec_command",
            tool_input={"cmd": f"rm {target}"}, tool_use_id="relaxed-delete",
        ))
        self.assert_hook_ok(result)
        self.assertEqual(result.stdout, "")
        self.assertTrue(target.exists())
        completed = subprocess.run(["rm", str(target)], check=False, capture_output=True)
        self.assertEqual(completed.returncode, 0, completed.stderr.decode())
        self.assertFalse(target.exists())

    def test_dangerous_chain_cannot_be_approved_as_one_action(self):
        result = self.run_hook(self.payload(
            "danger-chain", "PreToolUse", tool_name="exec_command",
            tool_input={"cmd": "rm -rf /tmp/example && git clone https://example.invalid/repo /tmp/example"},
            tool_use_id="danger-chain",
        ))
        output = json.loads(result.stdout)
        self.assertEqual(output["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertIn("不允许整链一次批准", output["hookSpecificOutput"]["permissionDecisionReason"])

    def test_chained_delete_denial_offers_a_managed_recycler_command(self):
        from scripts import approval_policy
        target = Path(tempfile.mkdtemp(prefix="agentrelay-verify-"))
        self.addCleanup(shutil.rmtree, target, True)
        approval_policy.save_policy(self.codex_home, "strict")
        result = self.run_hook(self.payload(
            "danger-chain-hint", "PreToolUse", tool_name="exec_command",
            tool_input={"cmd": f"rm -rf '{target}' && python3 -c 'print(1)'"},
            tool_use_id="danger-chain-hint",
        ))
        output = json.loads(result.stdout)
        reason = output["hookSpecificOutput"]["permissionDecisionReason"]
        self.assertEqual(output["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertIn("不允许整链一次批准", reason)
        self.assertIn("deletion_policy.py", reason)
        self.assertIn(str(target), reason)
        self.assertTrue(target.exists(), "提示阶段不得真的删除目标")

    def test_chained_delete_denial_explains_missing_recycler_in_standard(self):
        target = Path(tempfile.mkdtemp(prefix="agentrelay-verify-"))
        self.addCleanup(shutil.rmtree, target, True)
        result = self.run_hook(self.payload(
            "danger-chain-standard", "PreToolUse", tool_name="exec_command",
            tool_input={"cmd": f"rm -rf '{target}' && python3 -c 'print(1)'"},
            tool_use_id="danger-chain-standard",
        ))
        output = json.loads(result.stdout)
        reason = output["hookSpecificOutput"]["permissionDecisionReason"]
        self.assertEqual(output["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertIn("不允许整链一次批准", reason)
        self.assertIn("无法为这些目标生成受控回收命令", reason)
        self.assertIn("不要合并成一条命令", reason)
        self.assertTrue(target.exists())

    def test_retrying_the_same_chain_shows_the_card_only_once(self):
        """A chain can never be approved, so a retry must not reopen the card."""
        target = Path(tempfile.mkdtemp(prefix="agentrelay-verify-"))
        self.addCleanup(shutil.rmtree, target, True)
        tool_input = {"cmd": f"rm -rf '{target}' && python3 -c 'print(1)'"}

        first = self.run_hook(self.payload(
            "danger-chain-repeat", "PreToolUse", tool_name="exec_command",
            tool_input=tool_input, tool_use_id="danger-chain-repeat-1",
        ))
        first_output = json.loads(first.stdout)["hookSpecificOutput"]
        reason = first_output["permissionDecisionReason"]
        self.assertEqual(first_output["permissionDecision"], "deny")
        self.assertNotIn("该提示已显示过", reason)

        second = self.run_hook(self.payload(
            "danger-chain-repeat", "PreToolUse", tool_name="exec_command",
            tool_input=tool_input, tool_use_id="danger-chain-repeat-2",
        ))
        second_output = json.loads(second.stdout)["hookSpecificOutput"]
        self.assertEqual(second_output["permissionDecision"], "deny")
        self.assertIn("该提示已显示过", second_output["permissionDecisionReason"])
        self.assertTrue(target.exists(), "提示阶段不得真的删除目标")

    def test_chain_rejection_does_not_enter_the_approval_bridge(self):
        """The key must not land in pending_keys: that would offer approval."""
        target = Path(tempfile.mkdtemp(prefix="agentrelay-verify-"))
        self.addCleanup(shutil.rmtree, target, True)
        prompt = self.run_hook(self.payload(
            "danger-chain-scope", "UserPromptSubmit",
            prompt="帮我更新一下这个项目的构建脚本",
        ))
        self.assert_hook_ok(prompt)
        self.run_hook(self.payload(
            "danger-chain-scope", "PreToolUse", tool_name="exec_command",
            tool_input={"cmd": f"rm -rf '{target}' && python3 -c 'print(1)'"},
            tool_use_id="danger-chain-scope-1",
        ))
        state = json.loads(
            (self.codex_home / "agent_relay_tracker" / "sessions"
             / "danger-chain-scope.json").read_text(encoding="utf-8")
        )
        approvals = state.get("tool_approval") or {}
        self.assertEqual(approvals.get("pending_keys"), [],
                         "不可审批的整链不得进入待批列表")
        self.assertEqual(len(approvals.get("notified_keys") or []), 1)

    def test_wrapped_shell_write_is_blocked_by_task_gate(self):
        session_id = "wrapped-write"
        prompt = self.run_hook(self.payload(
            session_id,
            "UserPromptSubmit",
            prompt="完整实现前后端和数据库功能，并补充部署文档",
        ))
        self.assert_hook_ok(prompt)
        self.assertIn("任务门禁", prompt.stdout)

        result = self.run_hook(self.payload(
            session_id,
            "PreToolUse",
            tool_name="exec_command",
            tool_input={"cmd": "bash -c 'printf x > artifact.txt'"},
            tool_use_id="wrapped-write-1",
        ))

        self.assert_hook_ok(result)
        output = json.loads(result.stdout)["hookSpecificOutput"]
        self.assertEqual(output["permissionDecision"], "deny")
        self.assertIn("当前任务尚未获得用户批准", output["permissionDecisionReason"])

    def test_sessions_do_not_share_task_or_tool_approval(self):
        self.run_hook(self.payload(
            "session-a",
            "UserPromptSubmit",
            prompt="完整重构前端和后端并部署上线",
        ))
        self.run_hook(self.payload(
            "session-a",
            "PreToolUse",
            tool_name="exec_command",
            tool_input={"cmd": "rm -rf build"},
            tool_use_id="a-rm",
        ))

        safe_other_session = self.run_hook(self.payload(
            "session-b",
            "PreToolUse",
            tool_name="apply_patch",
            tool_input={"input": "*** Begin Patch"},
            tool_use_id="b-patch",
        ))
        self.assert_hook_ok(safe_other_session)
        self.assertEqual(safe_other_session.stdout, "")
        other_state = json.loads(
            (
                self.codex_home / "agent_relay_tracker" / "sessions"
                / "session-b.json"
            ).read_text(encoding="utf-8")
        )
        self.assertEqual(
            other_state["task_gate"]["work_profile"]["selection_source"],
            "hook_auto_light",
        )

    def test_missing_session_id_is_ignored_without_shared_state(self):
        result = self.run_hook({
            "hook_event_name": "UserPromptSubmit",
            "cwd": "/tmp",
            "prompt": "完整重构整个项目",
        })

        self.assert_hook_ok(result)
        self.assertEqual(result.stdout, "")
        sessions = self.codex_home / "agent_relay_tracker" / "sessions"
        self.assertFalse(any(sessions.glob("*.json")))

    def test_shell_wrapper_forwards_user_prompt_context(self):
        result = self.run_hook(
            self.payload(
                "shell-wrapper",
                "UserPromptSubmit",
                prompt="完整重构前端、后端和数据库并部署上线",
            ),
            shell_wrapper=True,
        )

        self.assert_hook_ok(result)
        output = json.loads(result.stdout)["hookSpecificOutput"]
        self.assertEqual(output["hookEventName"], "UserPromptSubmit")
        self.assertIn("任务门禁", output["additionalContext"])
        self.assertIn(
            "「需求确认」",
            json.loads(result.stdout)["systemMessage"],
        )


if __name__ == "__main__":
    unittest.main()
