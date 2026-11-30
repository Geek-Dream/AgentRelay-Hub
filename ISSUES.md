# AgentRelay 问题清单（2026-11-27 实测）

> 全部结论来自本机实测，不靠推断。复现方法附在每条后面，你可以自己重跑。

## P0 — 数据损坏级（同 1 个 bug，复制 9 份）✅ 已修复 2026-11-27

固定临时文件名导致并发写入互相删除对方的 `.tmp`，`os.replace` 时文件已不存在，抛 `FileNotFoundError`。**每次都是静默失败**，因为外层全是 `except: pass`。

| # | 位置 | 修复前并发失败率 | 状态 |
|---|---|---|---|
| 1 | `hooks/agent_relay_tracker.py:1066` | 18/30 | ✅ 就地修 |
| 2 | `scripts/voice_mode.py:113` | 22/40 | ✅ 就地修（保持独立可运行） |
| 3 | `scripts/change_contract.py:479` | 40/40 | ✅ 接共享模块 |
| 4 | `scripts/orchestrator_core.py:202` | 22/40 | ✅ 接共享模块 |
| 5 | `scripts/orchestrator_core.py:409` | 同模式 | ✅ 接共享模块 |
| 6 | `scripts/app_close_policy.py:40` | 25/40 | ✅ 接共享模块 |
| 7 | `scripts/approval_policy.py:91` | 23/40 | ✅ 接共享模块 |
| 8 | `scripts/fusion_assist.py:69` | 21/40 | ✅ 接共享模块 |
| 9 | `scripts/model_router.py:158` | 19/40 | ✅ 接共享模块 |

修复方式：新建 `scripts/json_write.py`（`tempfile.mkstemp` + `fsync` + 唯一临时名），9 处统一。`voice_mode.py` 因为要保持「Skill 可独立运行、不依赖 AgentRelay」，改为就地实现同样逻辑而不 import 共享模块——这条约束由现存测试 `test_standalone_skill_has_no_agentrelay_dependency` 强制。

新增 `tests/test_concurrent_writes.py`：每处 40 并发，全部 0 失败。已装副本（Claude / Pi）实跑同样 0 失败。

---

## P0 — 用户当场撞到的行为缺陷

**10. 画像只提示不读取**（已修，本轮）
- `voice_mode.instruction()` 原本只输出"你去读 profiles/default.md"，无任何文件读取
- 我已改为 Hook 直接注入画像正文，实测 Claude/Pi 输出含「测试用户」

**11. 串联删除被拦后给出死路**（已修，本轮）
- 原来只说"请拆成独立步骤"，不给任何可执行命令
- 已改为：能生成受控回收命令就列出；不能就说明当前档位为何不适用

---

## P1 — 静默失败（问题被藏起来）

**12. 同类吞异常 172 处**

| 文件 | `pass` / 空 handler |
|---|---|
| `hooks/agent_relay_tracker.py` | 71 |
| `install.py` | 43 |
| `scripts/agent_targets.py` | 22 |
| `scripts/agent_relay.py` | 20 |
| `scripts/orchestrator_core.py` | 12 |
| `scripts/change_contract.py` | 4 |

**13. 日志里有 3,030 次从未被人看见的失败**

| 事件 | 次数 | 最近 |
|---|---|---|
| `page_verification_record_error` | 1,370 | 11-25 |
| `delivery_audit_error` | 743 | **今天 15:17** |
| `delivery_audit_import_error` | 606 | **今天 15:17** |
| `session_binding_error` | 192 | 11-25 |
| `tracker_error` | 119 | 11-26 |

今天 15:17 的 `broken audit state` 说明**现在还在发生**。

---

## P1 — 发布阻断

**14. 新克隆装不上**
- `scripts/config_server.py` 未跟踪 → 干净树 `import` 直接 `ModuleNotFoundError`
- `install.py` 只捕 `(InstallError, OSError)`，用户会看到 traceback

**15. `run/` 进不了版本库**
- 被 `~/.gitignore_global:1146` 的 `run` 规则吃掉
- 干净树里根本没有 `run/` 目录，README 写的四个入口对外是空的

**16. 1 个测试红**
- `test_page_verification::test_default_config_page_check_renders_catalog_skills`
- 上轮 Web 向导把 `guided` 设为默认，旧 Skill 面板落进隐藏标签页
- 在 HEAD worktree 里跑同一用例是通过的 → 本轮引入

**17. 22 项改动未提交**

---

## P2 — 结构（让它难改的根源）

**18. `hooks/agent_relay_tracker.py` 9,780 行 / 225 个函数**
- "基础工具函数"章节 1,245→5,388 行，占全文 42%
- 最大函数 `cli()` 523 行
- 一个 Hook 背 7 种职责：审批、浏览器门禁、页面验收、交付审计、画像、工作档、跨会话消息

**19. 其他大函数**
- `agent_relay.run_provider` 521 行
- `orchestrator_core.run_commander_auto` 221 行

**20. `SKILL.md` 817 行**
- 远超"说明书"体量，本身已经是第二个规格文档

**21. 装到本机的备份垃圾**
- `.before-*` 残留：Claude 26 个、Codex 31 个、Pi 21 个
- 仓库里 `__pycache__` 7 个

---

## P3 — 我今天的错

**22. 写了死代码还当优点讲**
`voice_mode._saved_profile_text` 里的 `is_symlink()` 分支实测与 `read_text()` 结果完全相同，两个分支等价。我把"防御性设计"讲给你听，实际是噪音。

**23. 听错你的话**
你说"写得烂"，我第一反应去讲架构和规模，而不是去查代码哪里错。这一条最不该犯。

---

## 建议顺序

1. ~~**P0 并发写**~~ ✅ 已完成（2026-11-27）
2. **P1 发布阻断** — 4 项，能出一版可用的。
3. **P1 静默失败** — 只动会丢数据的那些，不搞大扫除。
4. **P2 结构** — 等你决定要不要长期做。

P3 不用你点，我记着。

---

## 修复记录（2026-11-27 16:10）

### 已完成

- P0 全部 9 处并发写（见上表）
- 新增 `scripts/json_write.py`，已加入 `install.py` 的 `SCRIPT_FILES`
- 新增 `tests/test_concurrent_writes.py`（8 用例，全绿）
- 修正 `tests/test_hook_gates.py` 的安装夹具：补 `json_write.py` 副本
- 同步 Claude / Pi / Codex 三处，哈希逐一比对一致

### 验证结果

| 项目 | 结果 |
|---|---|
| 全量测试 | 864 passed, 3 skipped, 1 failed |
| `compileall` | exit 0 |
| `git diff --check` | exit 0 |
| 已装副本并发实测 | 0 失败 / 40 × 4 处 |
| 真实 shim 冒烟 | Claude / Pi 输出合法，画像注入正常 |

唯一失败仍是 `test_page_verification::test_default_config_page_check_renders_catalog_skills`，即上文本清单第 16 条，与本次无关。

### 一个需要你知晓的事实

`~/.codex/skills/agent-relay/scripts/` 下的 8 个文件在我修改期间（15:31–15:34）自动变成了与仓库一致的内容，**不是我执行的同步**，也不是软链或同 inode，且没有留下 `install.py` 惯常的 `.before-` 备份。经用户确认，这是另一模型先前所做，已获授权按现状继续。记录在案以免后续误判。

---

## 修复记录（2026-11-27 17:15）—— P1 第二轮

### 已完成

| 条目 | 处理 |
|---|---|
| 第 14 条 发布阻断 | `config_server.py` 已加入 `install.py` 的 `SCRIPT_FILES`；新增清单用例防再漏 |
| 第 16 条 测试红 | `verify_page.py` 改用 `.nav [data-tab="overview"]` 判配置页（原 `#overview.view.active` 在 `guided` 为默认后恒假，整段六导航扫描被静默跳过）；标签点击收窄到 `.nav ... .first` 避开 strict-mode 歧义 |
| 第 15 条 `run/` 忽略 | `.gitignore` 加否定块，`.gitattributes` 固定 `*.bat` CRLF / `*.sh`、`*.command` LF；用例断言 `git check-ignore` 非零且已入库 |
| 静默失败（2 处真缺陷） | `config_server.py:/api/environment` 钩子自检失败不再 `pass`，改记一条 `ok: False` 的检查项；`orchestrator_core.py` 主执行器抛异常时把原因写进 `risks`，不再无痕降级 |
| 安装器健壮性 | 默认入口捕获 `ImportError`，部分检出时给出中文可执行提示而非 traceback |

### 验证结果（本轮）

| 项目 | 结果 |
|---|---|
| 全量测试 | **870 passed, 3 skipped, 119 subtests passed**，185.18s，exit 0 |
| `compileall` | exit 0 |
| `git diff --check` | exit 0 |
| 全新临时 home 安装 | exit 0，`config_server.py` / `json_write.py` / `config_manager.py` / `voice_mode.py` 全部到位 |
| 新装环境导入 | `config_server.run_web_configurator(home=, opener=)` 正常 |
| 新用例 RED 证明 | 临时回退 `config_server` 修复后 `test_environment_check_reports_a_broken_probe_instead_of_omitting_it` 失败，恢复后通过 |

### 仍未处理（如实列出）

- **70 处 `except: pass`** 只修了 2 处有实际后果的；其余多为可选依赖探测、清理临时文件、`chmod` 尽力而为，逐条改会变成大范围重构，超出本次「修一下」范围。
- **`delivery_audit_error: broken audit state` 334 次**：该字符串在当前仓库与两处已装副本里都已不存在（全树 grep 只在会话历史 `.jsonl` 命中），最后一条 16:49。判断是仍在运行的旧 Hook 进程持有旧代码；需重启宿主会话验证是否归零，**本条未验证**。
- **`~/.claude/settings.json` 五事件各 3 条 AgentRelay Hook，`~/.codex/hooks.json` 五事件各 2 条**。去重代码本身有测试覆盖（`test_merge_removes_duplicate_agent_relay_hooks_and_preserves_others`、`test_registered_in_config_rejects_duplicate_codex_hooks`），干跑确认 `register_claude` 能把 3 条收敛为 1 条且保留 16 条 ORCA Hook。但两个真实文件属宿主配置，按项目边界「不修改真实宿主配置」**未写入**。另：Codex 的 `hooks.json` 里第二条是 `--target claude` 的 shim，属错误注册，需一并处理。
- 第 17 条 22 项改动仍未提交（用户未授权 commit/push）。