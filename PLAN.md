# PLAN — P1 发布阻断与静默失败（2026-11-27）

> 承接 ISSUES.md 的 P1 清单。目标：让干净检出能装、能跑、页面门禁不假通过；把两处「故障被吞掉」改成如实上报。不改宿主真实配置文件，不提交、不推送。

## 范围与边界

- 只碰仓库内代码与其测试；`~/.claude/settings.json` 与 `~/.codex/hooks.json` 仅做只读核对与干跑，不落盘。
- 70 处 `except: pass` 中只改有实际后果的 2 处；其余按「尽力而为型」保留并记录理由，不做大范围重构。
- 页面检测改用导航标记，不改页面本身的默认视图与交互。

## 分阶段执行与验证

1. [x] `scripts/config_server.py` 加入 `install.py:SCRIPT_FILES`。
   - 验证：`test_shared_config_server_is_part_of_the_install_manifest`；临时 home 全新安装 exit 0 且四个脚本到位。
2. [x] `/api/environment` 的钩子自检失败改为上报。
   - 验证：`test_environment_check_reports_a_broken_probe_instead_of_omitting_it` 先 RED（临时回退后失败）后 GREEN。
3. [x] `orchestrator_core.FallbackExecutor` 降级不再静默。
   - 验证：新增「主执行器抛异常」用例断言 `risks` 含原因；「仅返回失败、不抛异常」用例断言 `risks` 为空。
4. [x] `verify_page.py` 配置页识别与标签点击收窄。
   - 验证：`tests/test_page_verification.py` 37 passed，全量不再有该项红。
5. [x] 安装器默认入口的 `ImportError` 提示；`.gitignore` / `.gitattributes` 与 `run/` 入库。
   - 验证：`install.py --help` exit 0；`test_launchers_are_not_hidden_by_a_global_ignore_rule`。
6. [x] 收尾：全量 870 passed / 3 skipped / 119 subtests，exit 0；`compileall` 与 `git diff --check` 均 exit 0。

## 本次未做

- 宿主 Hook 重复注册未落盘（含 Codex 那条错误的 `--target claude` shim），需用户授权后执行。
- 其余 68 处 `except: pass` 未动。
- `broken audit state` 归零需重启宿主会话后复测，本轮未验证。
- 未提交、未推送。

---

# PLAN — 画像注入、软链兼容与串联删除提示（2026-11-27）

> 用户反馈两件事：Hook 只提示「去读画像」但从不真的读文件，导致每轮输出偏离已保存的画像；以及连续两次撞上「危险命令与其他命令串联」的拦截，没有可执行的下一步。用户已选三项方案：只改 Hook 自动注入、保留软链并改安装器兼容、串联删除只补替代命令不放松门禁。不改 Web 保存逻辑，不改多目标写入，不提交不推送。

## 范围、边界与回滚

- 画像注入点在 Hook 侧，Web API 公共响应仍不返回画像正文；不写日志、不新增明文存储。
- 已保存画像优先于空白模板：`profiles/agents/<agent-id>.md` → `profiles/default.md`，空/模板文件视为无画像。
- 文件读取失败（缺失、权限、编码异常）静默降级为现有提示文本，不得让 Hook 报错或阻塞宿主。
- 安装器只跳过 `profiles/` 下的符号链接，其余软链仍然拒绝；不跟随不穿透，不把软链改写成真实文件。
- 串联删除仍然整链拒绝；新增的只是 `safe_delete_command` 生成的受控命令，门禁强度不变。
- 回滚：Git 恢复本轮三个文件与对应测试；不改用户真实配置、不动 `~/.claude` 与 `~/.codex` 已装副本。

## 分阶段执行与验证

1. [x] `scripts/voice_mode.py` 增加画像读取并接入注入。
   - 实现：`profile_text(home, agent_id)` 读专属 → 默认，跳过空与模板；`instruction(mode, home=..., agent_id=...)` 在 adaptive 下拼接画像正文。
   - 验证：新增用例断言有画像时正文进入 context、无画像时退回提示、模板文件不误判为画像。
2. [x] `hooks/agent_relay_tracker.py:voice_context` 传入 home 与宿主 id。
   - 实现：`CODEX_DIR` 与 `AGENTRELAY_TARGET` 一并传入；旧版只接受单参数的副本通过 `TypeError` 回退，不会静默失效。
   - 验证：真实 Hook 子进程用例断言 `default.md` 正文出现在 output；画像缺失时 output 不含正文且不报错。
3. [x] `scripts/agent_targets.py` 兼容 profiles 软链。
   - 实现：`_regular_tree_files` 增加 `tolerate_symlinks`，`install_skill_tree_to` 增加 `preserve_paths`，被保留前缀下已有内容一律不覆盖、不跟随。
   - 验证：软链存在时可安装成功且软链仍是软链、目标内容未变；profiles 之外的软链仍抛 `TargetError`。
4. [x] 串联删除拦截补充可执行下一步。
   - 实现：新增 `_chained_delete_hints()`，逐段尝试 `safe_delete_command`；能生成则列出受控命令，不能则说明当前档位为何不可用并明确「不要合并成一条命令」。
   - 验证：新增两条用例（strict 有命令 / standard 说明原因），原有两条整链用例断言不变；提示阶段不真的删除目标。
5. [x] 收尾验证与同步。
   - 结果：聚焦 90 passed；Hook 套件 92 passed / 24 subtests；全量 856 passed, 3 skipped, 1 failed（失败为既有页面回归）；`compileall` 与 `git diff --check` 均 exit 0。
   - 同步：`hooks/agent_relay_tracker.py` 与 `scripts/voice_mode.py` 已写入 Claude、Pi、Codex 三处并逐一比对哈希；备份后缀 `.before-profile-inject.20261127-152124`。
   - 真实链路冒烟：Claude 与 Pi 的 shim 输出均含画像正文（「测试用户」「精简清晰」），`~/.claude` 的 `profiles/default.md` 软链通过安装预检（16 个文件，软链未入计划）。

## 本次未做

- 多目标画像写入仍按上一轮选择不做；Web 改画像只影响 codex，靠 Claude 那份软链生效，Pi 仍是空白模板。
- 全量中那 1 个页面用例失败属上一轮 Web 向导引入，本 PLAN 未修。
- 未改 OpenCode / Hermes / Kimi 的落后副本；未提交、未推送。

---

# PLAN — Web 安装向导与跨平台重构（2026-11-27）

> 用户已明确批准：在现有原生 HTML/CSS/JavaScript 上优化视觉，提供白天/黑夜两种模式，并后台无窗口验收。保留现有 API 和配置行为，不引入 React 或新前端依赖，不修改真实宿主配置，不提交或推送。

## 本轮视觉验收

1. [x] 后台 Chromium 读取现有页面：发现导航重复高亮、七步标签拥挤、当前任务层级不足。
2. [ ] 改进步骤导航、Hook 选择、空白状态、主操作和移动端；统一克制的浅色/深色工作台。
   - 验证：导航只高亮当前模块；桌面与 390px 无横向溢出；现有 API 与七步交互不删。
3. [ ] 后台浏览器逐步检查、双主题截图与逐项视觉登记。
   - 验证：0 console 错误；真实截图审查；如实记录未覆盖项。

---

> 原始范围：统一启动入口、七步 Web 向导、模型导入、Commander 通知、会话协作、输出画像和代码审计。保留高级 CLI 与现有 Pi 支持；不改 OpenCode 实际安装或 Magpie 源配置。保留此前未提交的原生确认卡与 Hook 去重修改。

## 范围、边界与回滚

- 服务器只保留一套保存逻辑：提取 `install.run_web_configurator()` 为 `scripts/config_server.py`，旧入口继续可调用、可 patch；配置继续由 `config_manager` 加密，公共 API 不回显密钥。
- `run/` 提供 `run.py`、`run.sh`、`run.bat`、`run.command`，均定位项目根目录并进入同一 Web 服务。默认安装使用 Web，高级 CLI 参数不删。
- 七步依次为 Hook、Skill、模型、Fusion、Commander、会话协作、输出风格；自定义安装复用同一 API，不另造配置分支。
- cc-switch/Magpie 只做本机只读发现与显式导入；密钥不写日志、测试或公共响应。不覆盖 Magpie 符号链接或其 Skill 资源。
- Commander 通知默认关闭，审查开始、结束各一次；失败不阻塞审查。画像及学习更新必须显式同意，不从年龄、职业推断能力或性格。
- 只删除经调用者检索与测试证明无用的代码；不顺手重构无关模块。回滚通过 Git 恢复本轮文件，不改写用户真实配置。

## 分阶段执行与验证

1. [x] 统一服务器和启动入口。
   - 命令：`/Users/wl/.codex/agentrelay-env/bin/python -m pytest tests/test_run_launchers.py tests/test_agent_message_probe.py tests/test_voice_mode.py tests/test_windows_compatibility.py`（运行测试；使用临时目录，不改真实配置）。
   - 验收：四种入口从不同 cwd、含空格和中文的路径定位同一服务；兼容包装与现有 HTTP 测试通过。
2. [x] 七步向导骨架与 Hook/Skill 安装。
   - 验收：真实检测、滑块选择、必需/推荐/已安装状态、逐项进度及强制重装均由 API 驱动；Pi 保留；修复卸载误移加密配置目录。
3. [x] 模型配置与本机导入。
   - 验收：API/本地/Web Beta 复用原实现；修复模型下拉禁用状态与按钮选择器；cc-switch/Magpie 导入在临时夹具验证脱敏和加密保存。
4. [x] Fusion 与 Commander。
   - 验收：无 API/本地模型时 Commander 明确锁定；开始/完成通知各一次，macOS/Windows/Linux 命令生成有测试，通知默认关闭。
5. [x] 会话协作。
   - 验收：默认 10 分钟心跳、近期/全部筛选、友好名称；修复连通测试控件、`skip` 文案和 `follow_up` 关联；执行可控端到端消息测试。
6. [x] 输出风格与画像。
   - 验收：开关、模式、自定义字段与标签回读；未同意不保存，学习更新可审查和撤销。
7. [ ] 审计、文档与最终验证（实现与文档已同步；验收门控待处理）。
   - 命令：`/Users/wl/.codex/agentrelay-env/bin/python -m pytest`、`/Users/wl/.codex/agentrelay-env/bin/python -m compileall -q hooks scripts tests install.py run`、`git diff --check`（项目验证，不改系统）。
   - 验收：相关测试、全量测试、编译和 diff 检查 exit 0；README 与 PLAN 同步；列明未做的真实浏览器、Windows/Linux 桌面验收。

## 当前验证与未验证项

- 聚焦 Web、入口、画像、通知与消息总线：`86 passed, 22 subtests passed`；Skill/卸载：`91 passed, 9 subtests passed`；Python `compileall`、`git diff --check`、Node `--check` 均 exit 0。
- 真实只读模型发现：cc-switch 16、Magpie 8，候选无密钥字段；未导入、未改来源。cc-switch/Magpie 导入逻辑使用临时夹具，未操作用户真实 Provider。
- 全量首轮：`840 passed, 3 skipped, 1 failed`。失败为原 Chromium 用例等待旧总览 Skill 列表；已修复 MutationObserver 重绘死循环，随后失败明确为旧面板不可见。`scripts/verify_page.py`、`tests/test_page_verification.py` 不在门控允许名单，不能更新导航或把隐藏断言改成通过。
- `run/` 被用户全局 `~/.gitignore_global` 的通用 `run` 规则忽略；本机启动器存在且 POSIX/macOS 已加执行位，但项目 `.gitignore` 精确豁免也被门控拒绝，提交前必须解决，否则入口不会进版本库。
- 未做人工页面验收、真实 cc-switch/Magpie 导入、真实 Windows/Linux 桌面验收；未修改真实宿主配置，未提交或推送。浏览器操作门禁另行遵守。


- 写文件仅限本仓库实现、测试、PLAN 和 README；新增本地测试服务器仅绑定 `127.0.0.1` 随机端口。
- 本阶段不修改任何真实宿主配置，不读取后打印密钥，不安装依赖，不重启服务，不删除文件，不操作浏览器，不提交或推送。

---

# PLAN — 原生确认卡：让 Agent 用宿主自带提问工具弹卡（2026-11-27）

> 用户要求：Hook 的纯文本卡保持原样不动；由 Agent 调用宿主原生组件弹卡（编号选择 + 右侧详情，以及多选复选框）；提示词要么给出工具名，要么让 Agent 自己查；没有原生工具就用文字。要先查 Claude / Codex / OpenCode 官网，不靠猜。不改 OpenCode 的实际安装、不改 Magpie、不运行浏览器、不提交不推送。

1. [x] 官网与二进制取证（只读）：`code.claude.com/docs/en/tools-reference.md` 第 25、136-146 行确认 `AskUserQuestion` 为内建工具、等待用户作答、`Other` 行可自由输入；Codex 0.172.0 二进制内的 schema 字符串确认 `request_user_input` 支持 1-3 题、每题 2-3 个互斥选项、label + description、推荐项前置、仅单选、客户端自动加 `Other`、exec 模式不可用；`opencode.ai/docs/tools/` 确认 `question` 工具存在且 `multiple` 支持多选；Pi 包全量检索未发现可调用的提问工具（仅扩展层 `select` 对话框）。
2. [x] 在 `hooks/agent_relay_tracker.py` 增加 `NATIVE_QUESTION_TOOLS`（claude/codex/opencode）与 `native_question_tool()` / `native_question_instruction()`；无 `AGENTRELAY_TARGET` 时按 `CODEX_*` 环境推断 codex。Pi / Kimi / Hermes / deepseek-cli 返回空串，调用处追加空串等价于原文本。
3. [x] 接入五个注入点：任务门禁两处、安全门禁硬阻断一处、`card_delivery_notice()` 首次出卡一处、`_browser_interaction_notice()` 未选模式时一处。重复拦截分支不加工具提示，因为那里只要求“别再申请”。Hook 的 `systemMessage` 纯文本卡渲染函数一行未改。
4. [x] 更新 `skills/agent-relay/SKILL.md`：任务门禁与安全门禁段落给出三宿主工具名、选项写法、推荐项标注、`multiSelect`/`multiple` 与纯文本回退；「卡片显示样式」明确 Hook 文本卡照旧输出、原生卡负责用户点选、不在正文重复抄卡。
5. [x] 测试先行：新增 `test_native_question_tool_is_named_per_host`（四宿主子测试，断言只出现本宿主工具名）、`test_danger_gate_names_native_tool_in_claude`，并扩写既有 `test_large_task_injects_confirmation_context` 与 Claude 目标用例。首轮 4 failed 证明当时缺失，修完后聚焦 `7 passed, 4 subtests passed`。
6. [x] 验证：完整 Hook 套件 `90 passed, 24 subtests passed`（96.39s）；全量 `822 passed, 3 skipped, 104 subtests passed`（184.21s），均 exit 0。
7. [x] 真实链路冒烟：用隔离 `CODEX_HOME` 跑真实 shim，claude → `AskUserQuestion` 且仍输出 `╭─ ◎  「需求确认」` 文本卡，codex → `request_user_input`，opencode → `question` 且无 `systemMessage`，pi → 纯文本无原生提示，kimi → 无输出（原有协议）。
8. [x] 已同步 `hooks/agent_relay_tracker.py` 到 `~/.codex/hooks/`（与仓库同哈希）和 `~/.claude/hooks/`；`skills/agent-relay/SKILL.md` 同步到 `~/.codex`、`~/.claude`、`~/.pi` 三处，均与仓库同哈希。备份后缀 `.before-native-question-card.20261127-113751`。未改 `~/.config/opencode`、`~/.hermes`；`~/.hermes` 与 `~/.config/opencode` 的 Skill 副本内容原本就与仓库不同（缺跨会话消息章节），未擅自覆盖。
9. [x] 仍需重启已打开的 Claude/Codex/Pi 会话才能加载新 Hook 与 Skill。

---

# PLAN — Hook 重复注册与危险卡重复弹窗修复（2026-11-27）

> 用户反映同一次工具调用连续弹出三张相同的「危险操作确认」卡。根因不是 Agent 重试，而是 Claude 每个事件注册了 3 个 AgentRelay Hook、Codex 每个事件注册了 2 个。目标：把两个真实配置收敛为每事件一条；让 install 每次运行都能自愈重复；同一待批危险操作只出一张卡。不改 Magpie、OpenCode 或用户的页面状态。

1. [x] 只读复现：`~/.claude/settings.json` 五事件各 3 条 AgentRelay（guarded shim、直接 shim、直接主 Hook），`~/.codex/hooks.json` 五事件各 2 条；两个文件均在 2026-11-27 10:03 被写入。单独运行一个 Hook 时同一条 `rm` 连发三次也三次出卡，确认去重缺陷独立存在。
2. [x] 备份真实配置后收敛：Claude 五事件各 1 条，Codex 五事件各 1 条；两个文件再次执行注册均返回 `changed=False` 且字节不变。备份：`settings.json.before-hook-dupfix.20261127-103645`、`hooks.json.before-hook-dupfix.20261127-103645`；Codex 合并另有 `hooks.json.before-agentrelay-install.20261127-103906`。
3. [x] 先写 RED 测试 `test_same_dangerous_operation_shows_only_one_card`（当时失败，证明重复出卡）；再在 `hooks/agent_relay_tracker.py` 增加 `pending_keys` 重复判定，重复拦截时只回「同一操作的确认卡已显示」文本并抑制卡片。GREEN 后相邻的批准重试与 strict 回收用例仍通过。
4. [x] 抽取 `scripts/agent_targets.py:dedupe_agent_relay_entries()`，`register_claude()` 复用同一实现，保留非 AgentRelay Hook 与空 entry 语义；`registered_in_config()` 的重复校验从只查 Claude 扩展到 Codex，并带目标名称。
5. [x] 模拟外部再次写回 3 条 / 2 条重复后重跑注册与 `merge_hooks_json()`：两者均收敛回每事件 1 条，`orca-hook` 等其他 Hook 保留。新增 `test_registered_in_config_rejects_duplicate_codex_hooks`，并在已有 Codex 合并用例中固定「其他 Hook 不被删除」。
6. [x] 验证：相关三组 `144 passed, 2 skipped, 24 subtests passed`；完整 Hook 套件 `88 passed, 20 subtests passed`；全量 `820 passed, 3 skipped, 100 subtests passed`，182.41s，exit 0；`compileall` 与 `git diff --check` exit 0。
7. [x] 已把修复后的 `hooks/agent_relay_tracker.py` 同步到 `~/.codex/hooks/` 与 `~/.claude/hooks/`（旧文件备份后缀 `.before-danger-card-dedupe.20261127-104558`），两处与仓库逐字一致。未运行浏览器、未改 OpenCode 或 Magpie、未提交或推送。
8. [x] 仍需重启已打开的 Claude/Codex 会话才能加载新的 Hook 去重逻辑；重复条目是外部写入，尚无证据指认具体进程，install 自愈只在上次运行后新写入的场景下生效。

---

# PLAN — 浏览器自然语言授权衔接修复（2026-11-26）

> 用户截图中的后台、无窗口、只读浏览器申请已回复“授权”，主 Agent 却未写回授权而直接重试，被 Hook 再次拒绝。修复主 Agent 的授权衔接，不让 Hook 根据关键词自动放行，不放宽浏览器门禁；不执行真实浏览器操作、不修改真实故障会话、OpenCode 或 Magpie，不提交或推送。

1. [x] 回归测试先复现混合代码任务与已声明后台模式的浏览器待办：语义审批桥只给 `resolve-intent`，没有浏览器授权命令；普通“授权”继承已展示模式前提示仍写“未明确选择”。
2. [x] 修复三处：`semantic_approval_notice()` 在混合待办中追加浏览器授权写回；`_browser_interaction_notice()` 和 `authorize_browser_interaction()` 只在 pending 已明确声明模式时允许普通“授权”继承该模式。无模式 pending 仍必须询问后台/前台。
3. [x] 新增三个回归：混合待办同时提供代码与浏览器写回、后台授权第一次放行而第二次拒绝且不连带批准代码、无模式 pending 不能由普通同意发明模式。旧“不能发明模式”测试夹具移除其预声明的 `interaction_mode`，继续验证原安全规则。
4. [x] 验证：新增聚焦 `3 passed`；完整 Hook 套件 `87 passed, 20 subtests passed`；全量 `818 passed, 3 skipped`，均 exit 0。最终相关复跑 `136 passed, 24 subtests passed`，exit 0；最终全量复跑 `818 passed, 3 skipped, 100 subtests passed`，183.76s，exit 0；`compileall` 与 `git diff --check` exit 0。
5. [x] 最小更新 AgentRelay Skill：主 Agent 必须结合上下文分别处理代码与浏览器审批；已声明模式时执行上下文给出的 `authorize-browser-interaction` 后原样重试，不要求用户复制固定长句；未声明模式仍必须询问。Claude、Codex、Pi 三份 Skill 均已备份后同步，并与仓库逐字一致。
6. [x] 共享 `/Users/wl/.codex/hooks/agent_relay_tracker.py` 已与仓库一致；当前 Claude 与 Pi shim 均进入共享 Codex 主 Hook，未虚建 Pi tracker。Claude 的非当前设置路径旧 tracker 已备份后同步，未删除文件、未新增 Hook 注册。
7. [x] 最终核验发现真实 Claude settings 在 17:39 又出现 guarded shim、直接 shim、直接主 Hook 三种 AgentRelay 入口。已复用仓库 `register_claude()` 再次去重：五事件各一条 guarded shim，第二次注册 `changed=False` 且字节不变，非 AgentRelay 设置与去重前一致。备份：`/Users/wl/.claude/settings.json.before-agentrelay-install.20261126-174939-813441`。重复入口是外部配置再次写入，尚无证据证明是哪一进程。
8. [x] 本轮未运行浏览器、未写回真实故障会话批准、未修改 OpenCode 或 Magpie、未提交或推送。仍表现旧行为的 Claude、Codex、Pi 会话需重启后加载新 Skill/Hook；不需要重启整个 ORCA。

---

# PLAN — 中文菜单说明与确认卡卡头换行（2026-11-26）

> 用户要求 AgentRelay 菜单描述改为中文大白话，并让确认卡标题与宿主 `PreToolUse... says:` 行分开。不改 ORCA 自带菜单、Magpie、命令功能或 OpenCode；不运行浏览器，不提交或推送。

1. [x] 已为卡片标题前换行与中文斜杠命令描述补回归测试；旧实现首轮 `6 failed`（含子测试），证明卡头未换行且描述仍为英文模板。
2. [x] 已将 `agent-fusion` 英文 Skill 简介改为中文；四个斜杠命令安装模板改为中文大白话，保持命令正文和行为不变。卡片前加空行，不改门禁判断。完整相关首轮 `3 failed, 130 passed, 24 subtests passed`，是三个旧断言要求卡头不得有前置换行；已仅更新对应格式断言。
3. [x] 聚焦 `3 passed, 4 subtests passed`；完整相关复跑 `133 passed, 24 subtests passed`，全量 `815 passed, 3 skipped, 100 subtests passed`，均 exit 0；`compileall`、`git diff --check` exit 0。
4. [x] 已同步 Claude、Codex、Pi 实际读取的 Fusion Skill 和共享卡片程序；Claude、Codex 的命令模板与已安装命令均改为中文。Pi 不安装斜杠命令目录，没有虚报同步。未改 ORCA 自带菜单、Magpie、其他 Skill 或 OpenCode。

---

# PLAN — Claude 重复 Hook 与旧页面门禁修复（2026-11-26）

> 用户明确要求修复同一视觉验收提示重复三次及旧状态干扰说明性回复。不运行浏览器，不伪造或清空页面失败记录，不改 OpenCode，不提交或推送。

1. [x] 已在临时配置与真实 Hook 子进程中复现：同事件三个 AgentRelay 入口；普通说明性 Stop 被旧 `verification.status=failed` 页面记录拦截。首轮 RED 为 `2 failed`，真正页面完成声明仍被阻断。
2. [x] 已修复 `register_claude()`，每事件仅保留一个 canonical guarded shim，保留 ORCA、matcher、其他 Hook 和其他设置；自检拒绝重复注册。验证：合并幂等、重复自检失败、ORCA 原样保留。
3. [x] 仅对非页面完成声明的信息性 Stop 回复跳过页面/视觉门禁，不清除页面状态；真实页面完成声明继续验收。验证：聚焦 `71 passed`；完整相关套件 `261 passed, 20 subtests passed`；全量 `814 passed, 3 skipped, 96 subtests passed`，均 exit 0；最终 `compileall`、`git diff --check` exit 0。
4. [x] 已按用户单独批准精准修改真实 `/Users/wl/.claude/settings.json`；五个事件各删除两个重复 AgentRelay 入口，仅保留 guarded shim。备份：`/Users/wl/.claude/settings.before-agentrelay-dedup-20261126-153548.json`。三个安装文件与仓库逐字一致，无需覆盖；ORCA、模型路由、环境变量和其他事件保持不变。真实 shim 合成验证：说明性 Stop 放行，页面完成声明仍阻断；原真实页面失败记录字节不变。回滚：恢复时间戳备份。未运行浏览器，未改 OpenCode，未提交或推送。
5. [x] 用户后续明确要求补齐 Claude、Pi。已将各自 `page_verification.py`、`visual_review.py` 补齐到仓库版本，旧文件备份后缀 `.before-agentrelay-sync-20261126-154610`。Codex、Claude、Pi 三份辅助脚本均逐字一致；共享 tracker 一致；说明性文本不误判视觉声明，真实截图检查声明仍识别；只读完成预检 `ok=true`。未改 Magpie、`/agent-image` 或 OpenCode。

拟执行命令：测试写入使用项目 `Edit`（写文件）；`python -m pytest ...`、`python -m compileall ...`、`git diff --check` 为项目验证，不修改系统；真实设置合并与安装同步仅在第 4 步获得明确批准后执行。

---

# PLAN — Adaptive Voice 独立仓库发布（2026-11-26）

> 用户明确要求推送发布 Adaptive Voice。目标仅为现有 `Geek-Dream/adaptive-voice` 独立仓库；不操作浏览器，不改 OpenCode。

1. [x] 已核对本地未提交草稿、远端 SSH 权限及完整内置版本；旧草稿备份至 `/tmp/adaptive-voice-draft.hU6Mey`，保留 `.git` 与 `.gitignore`。
2. [x] 已同步已验证的公开 Skill、独立脚本、命令、空画像模板和 MIT 许可证。
3. [x] 隔离 CLI 设置并回读 `eli5`，仅生成独立 JSON，未生成 AgentRelay 配置；两份完整版本 `diff -ru` 无差异，`git diff --check` exit 0，未发现本机私有路径或凭据格式。缓存文件未纳入发布。
4. [x] 已提交 `676fc06 feat: publish standalone adaptive voice skill`，通过 SSH 推送 `origin/main`，返回 `024cf09..676fc06 main -> main`。未创建 Release tag 或 Release 附件。

---

# PLAN — 自动化申请去重与帮助命令误判（2026-11-26）

> 用户已批准修复文本申请重复问题。只修改 Hook、浏览器交互策略及对应测试；不启动浏览器，不执行页面操作，不改 OpenCode。
> 同一待处理申请只显示一次；用户明确选择运行方式后才写回一次性授权。URL、路径、选择器、工具或工作流变化仍是新操作。

1. [x] 回归测试先复现：相同 pending 请求和仅补运行模式的重试重复显示申请卡；`browse.py --help` 被误拦。RED 为 6 个失败/子失败。
2. [x] 修复重复显示及帮助命令分类；新增用例 `5 passed, 3 subtests passed`，`compileall` 与 `git diff --check` exit 0。
3. [x] 相关完整测试：`128 passed, 23 subtests passed`，90.25s，exit 0。
4. [x] 最终全量测试：`812 passed, 3 skipped, 96 subtests passed`，173.86s，exit 0；最终 `compileall` 与 `git diff --check` exit 0。页面由用户自行验收，本轮未启动浏览器。
5. [x] 三宿主已同步，安装器检查正常，Hook、共享策略及三份 skill 逐字一致；OpenCode 未改。功能提交 `524e382` 已推送 `origin/main`；执行记录补记随后作为独立提交推送。

---

# PLAN — Adaptive Voice 独立 skill 与可选安装（2026-11-26）

> 用户已明确批准实现、测试、提交并推送 GitHub，再安装到 codex / claude / pi；opencode 不动。
> 独立版可单独下载并通过宿主命令、skill 调用或自然语言使用；AgentRelay 内置版本默认勾选、可取消。
> install 与 Web 可设置同一共享模式。不自动下载或复制其他本机 skill，不覆盖已填写画像。

1. 仓库内置 Adaptive Voice 公开 skill，独立模式无 AgentRelay 依赖；接入版复用 `voice.mode`。
2. 目录清单默认勾选，取消则不安装；install 向导与 Web 可设置四种模式。
3. 验证独立 CLI、真实安装、默认/取消选择、profile 保留和共享模式回读。
4. 真实 Chromium 验证输出风格选择、保存、busy 与回读，并审查目标截图。
5. 全量测试、diff 审查后提交并推送；同步 codex / claude / pi，opencode 不动。

## 真实执行记录

- [x] RED：基线提交 `0a735c5` 的 Git tree 不含内置 Adaptive Voice、共享脚本及专项测试；新增回归用例首轮 `6 failed, 2 passed`，分别暴露否定句误切、显式源取消后仍安装、`headless` 模式选择、窗口参数及引号内操作参数指纹问题。
- [x] 独立版使用 skill 本地 JSON；接入版复用共享加密 `voice.mode`；两份脚本已逐字比较，无差异。
- [x] 默认勾选、取消不安装、显式源不被内置副本覆盖、`.git` 排除、已有画像保留，均有专项测试。
- [x] install 向导、真实 Web API、自然语言、命令及真实 Hook 子进程的模式保存与回读测试通过。
- [x] 修复审查发现的七项问题：引号内命令参数、不可读配置防覆盖、否定句、窗口原命令重试、安装选择守卫、布尔显示选项及真实通知配置路径。
- [x] 相关套件：`182 passed, 28 subtests passed`，exit 0。
- [x] 全量：`807 passed, 3 skipped, 93 subtests passed`，exit 0；`compileall` 与 `git diff --check` exit 0。
- [x] 已读取最终真实 diff，完成主 Agent 对抗性复审；Fusion 无可用 Provider，不能声称获得外部独立复核。
- [ ] 浏览器内真实选择、保存、busy、回读和逐项截图视觉审查未通过：首次因最终回到总览导致 `#voice` 隐藏而超时；第二次生成截图后因隐藏的 `#commander .head` 目标捕获超时。用户已决定自行验收，不再自动重试。
- [x] 已同步安装到 Claude、Codex、Pi（含本轮重复申请与 `--help` 修复）；安装器检查正常，Hook、共享策略及三份 skill 逐字一致，命令文件存在，临时配置中的共享 CLI 回读正常。OpenCode 未改。
- [x] 功能提交 `524e382 feat: add adaptive voice and deduplicate automation requests` 已推送 GitHub `origin/main`；随后仅补充执行记录，不强推、不覆盖远端。

---

# PLAN — 自动化申请单、桌面提醒与重复审批修复（2026-11-26）

> 用户已明确批准代码修复。批准不包含任何 DuMate 页面、浏览器、系统鼠标或键盘操作。
> 不执行用户粘贴的浏览器命令；测试只构造 Hook 输入，使用临时 `CODEX_HOME`。
> 本轮不提交/推送，不同步 opencode；codex / claude / pi 只在验证后按既有批准同步。

1. 停止 Hook 自动发送系统桌面通知，保留当前对话内申请与审批门禁。
2. 申请单明确操作内容、前台/后台含义、鼠标键盘限制、一次性授权及拒绝方式。
3. 原请求缺少运行模式时，用户的选择即本次一次性授权；重试仅补模式不二次审批。
4. URL、选择器、工具、脚本、工作流及 hash 改变仍重新审批；批准后第二次执行必须拒绝。
5. 代码审批与浏览器授权分离，浏览器待办不能吞掉代码审批。
6. 可选系统桌面提醒默认关闭；Web 与 `/agent-approval notify` 明确其不影响审批。
7. 验证：真实 Hook 子进程、临时配置、完整门禁测试、全量 pytest、Chromium 页面检查及截图审查。

## 真实执行记录

- [x] RED：`test_browser_interaction_requires_mode_then_one_shot_authorization` 第二次执行 stdout 为空，未拒绝。
- [x] 根因：已带模式批准分支引用未定义的 `mode_matches`，`NameError` 导致 Hook 子进程异常并 fail-open，批准未消费。
- [x] 修复后聚焦结果：`4 passed, 87 deselected`，exit 0。
- [x] 完整 Hook/自动化首轮：`90 passed` 后发现直接系统鼠标的旧前台匹配契约回归失败；只为直接指针保留“无模式原请求 + 明确前台”一次匹配。
- [x] 当前审批/提醒/配置专项：`109 passed, 53 subtests passed`，exit 0（之后新增 URL/工具漂移断言，另跑 `4 passed, 81 deselected`）。
- [x] 窗口操作 RED：手工预置会话级声明后第二次 `open -a Slack` 仍被放行；已限制复用仅为纯后台进程，窗口仍逐次申请。
- [x] 窗口前台一次性授权及重复执行拒绝：`3 passed, 75 deselected`，exit 0。
- [x] 一轮全量 pytest：`795 passed, 3 skipped, 93 subtests passed`，228.74s，exit 0；此后又修改窗口授权，不能代替最终全量。
- [x] Chromium 基础检查：`status=passed`、无 errors，桌面/移动、双主题与控制台检查通过；这本身不等于视觉审查。
- [ ] Commander 目标截图：自定义多交互探针被 Hook 拒绝，未生成目标截图，未声称视觉通过；基础截图不含新提醒区块。
- [x] 最终全量 pytest：`796 passed, 3 skipped, 93 subtests passed`，196.88s，exit 0。
- [x] 最终 `compileall -q hooks scripts tests` 与 `git diff --check`：exit 0。
- [ ] 验证后同步 codex / claude / pi；opencode 不动。

---

# PLAN — Adaptive Voice 四入口联动（2026-11-26）

> 用户已批准重写，并明确批准接通 install Web、Hook、自然语言、`/adaptive-voice` 和 skill 调用。
> 本轮不提交/推送，不同步 opencode；codex / claude / pi 的安装同步在验证后按既有批准范围执行。

1. 共享 `voice.mode` 配置：默认 normal，CLI / Web / Hook 保存后回读。
   - 验证：临时 `CODEX_HOME` 加密 round-trip、CLI 与真实 Hook 子进程。
2. 保守解析自然语言：明确切换才修改配置，写作任务和问句不误切。
   - 验证：正例 + “写一个专业术语解释文档”等负例。
3. Hook 在普通任务分类前消费切换命令，后续 prompt 注入当前风格；模式不等于任务批准或画像同意。
   - 验证：真实 Hook 设置并读取 eli5/expert，普通模式不注入额外规则。
4. install Web 新增“输出风格”，使用现有 `/api/settings`，下拉复用现有组件。
   - 验证：真实 Chromium 选择、保存、回读、双主题、移动布局、0 console 错误。
5. 独立 `/Users/wl/开发/agent/adaptive-voice` 重写为四入口使用说明；显式源路径安装，不复制 `.git`，不覆盖已填写画像。
   - 验证：隔离安装源 + 临时宿主检查 skill、references、命令文件和共享脚本。
6. 全量 pytest、compileall、diff check；保留真实失败记录，不混用之前提交的证据。

## 当前进度

- [x] 共享模块、配置、Hook、Web 第一轮接线
- [x] 专项 RED → GREEN：12 项通过（2026-11-26）
- [x] 独立 skill 重写与安装联动：真实源隔离安装、`.git` 排除、画像保留已验证
- [x] Chromium 导航、双主题和移动布局检查通过；真实 HTTP `/api/settings` 保存与 `/api/config` 回读通过
- [x] 已批准宿主同步：codex / claude / pi 安装器检查全部正常；opencode 未改
- [x] 真实安装版 Hook 使用临时配置切换 expert，并通过安装版 CLI 回读
- [x] 最终全量 pytest：792 passed，3 skipped，93 subtests passed，178.50s，exit 0
- [ ] 浏览器内真实选择 eli5、点击保存、busy 状态尚未验证；不能由 HTTP 测试代替

### 本轮收尾修正

- 源码 Hook 优先于旧安装副本；真实运行时 `hooks/` 可找到相邻 `skills/agent-relay/scripts`。
- Web 与共享 `set_mode()` 对非法模式明确报错，不再静默回退 normal。
- 非法 `/adaptive-voice unknown` 返回“模式未修改”，不落入普通任务处理。
- `compileall` 与 `git diff --check` exit 0（最终全量启动前）。

---

# PLAN — 配置页体验修复 + 自动化预告与授权 + 应用开关许可 + 通知开关（2026-11-25）

> 状态：**用户已批准全部范围**（`resolve-intent --decision approve --work-profile strict`，返回
> `ok: true`，工作档 `strict`）。
> 本轮只改仓库，然后同步安装到 codex / claude / pi / opencode；不调用 magpie 运行时。

## 用户最终确认的四条决策

1. 通知 A（卡片预告）+ B（系统通知）都做，**同一个开关**控制。
2. 开关三入口：install 里的 Web 配置中心、`/agent-approval`（`/设置`）菜单、Agent 首次遇到时询问。
3. 询问颗粒度按会话 / 任务 / 持久三级建模，见 §P2。
4. "换回号" = **换会话**（已确认）。持久授权用**通用卡片**告知。**通知默认开启，必须开。**

## 实测到的现状（改动前基线，均为真实运行结果）

用本机 `~/.codex/agentrelay-env/bin/python` 直接调用分类器：

| 命令 | 改动前 |
|---|---|
| `open -a Slack` / `open -a Slack --background` | 放行，无预告无授权 |
| `open https://…` / `xdg-open https://…` / `start /b app.exe` | 放行 |
| `python app.py &` / `nohup … > log 2>&1 &` | 放行（前者连"写入"都不判） |
| `osascript … System Events … keystroke "a"` | 放行（只识别 `click`） |
| `killall Slack` | 既不判危险、也不可记住 |
| `pkill -x 'Google Chrome'`（带空格 App 名） | `remember` 存成 `"'google chrome'"`，`allows()` 只对完全相同引号成立 |
| 文本里仅**出现** `cliclick` 字样（正则/heredoc/注释） | 误拦（本次会话被拦 2 次） |
| `launch_forced_relay()` | 先 `Popen` 点火，再返回"已代为调用（会打开浏览器）" |
| 仓库内桌面通知能力 | 零 |

magpie 侧核对：`~/.config/magpie/library.json` 有 26 条 hooks + `applied` 每宿主记录，
但**没有任何通知 hook**；对 pi 是 commands、对 opencode 是 mcp+subagents，与 AgentRelay
现有注册链路同构。不调用 magpie 运行时。

## 八项改动（A–H）

### A. 配置页忙碌态（用户第 1 项）
- 新增 `withBusy(btn, task, label)`：禁用按钮 + 旋转指示器 + 文案替换，失败恢复。
- 套到：测试、扫描本地服务、获取模型、应用并验证、保存。
- 尊重 `prefers-reduced-motion`。

### B. 自研 Select 组件（用户第 2 项）
- 无依赖、键盘可达、`role=listbox/option`、`aria-*`、点击外部关闭。
- 替换 6 个原生 `<select>`：`f-format`、`f-type`、`fusion-mode`、`fusion-provider`
  `max-agents`、`message-probe-sender`。
- 暗/亮双主题样式。

### C. 终端路径改为 Agent 选择（用户第 3 项）
- 检测 `codex/claude/pi/opencode/hermes/kimi` 的 `shutil.which`，给下拉 + 「浏览…」+ 手填兜底。
- 新增 `GET /api/executables`（已安装列表 + 解析后的绝对路径）、`POST /api/pick-executable`。
- 保留 `terminal_path` 单一语义，不新建字段。

### D. API/本地模型表单（用户第 4 项）
- 新增 `POST /api/models`：复用 `_probe_models`，返回真实模型列表与真实错误。
- 表单加「获取模型」→ 结果进 B 的组件下拉；失败显示真实原因，不再静默。
- 保存成功后清空对应表单容器。
- Key 掩码：已保存显示 `•••••••• 已保存`，眼睛只切换"正在输入"的可见性（不回显已有密钥）。

### E. 会话协作 tab（用户第 5 项）
- 新增导航 tab「会话协作」：在线 peer 列表（host/workspace/状态）、每个已接入 Agent 的「测试」、
  「指派任务」编辑器。
- 新增 `POST /api/messages/send`：走 `bus.send`，强制 `review_action=new` + 必填理由 + 二次确认。
- 结果区显示真实回执状态（`queued/dispatched/delivered/read/replied`）。
- 从 `targets-card` 里把原 `#message-probe` 区块移到新 tab（不删除功能）。

### F. Fusion 总览框间距（用户第 6 项）
- `.fusion-overview{margin-bottom:14px}` + 移动端断点余量。

### G. 自动化预告与门禁统一（用户第 1 条需求）
新增识别类别，全部走**同一份一次性授权**：

| kind | 触发 | 是否影响用户 |
|---|---|---|
| `foreground_window` | `open -a X`（无 `-g/--background`）、`open <url>`、`xdg-open`、`start X` | 是 |
| `background_process` | 末尾 `&`、`nohup`、`setsid`、`start /b` | 否（但需告知） |
| `direct_pointer` | `pyautogui.click(`、`cliclick`、`xdotool`、`keystroke`/`type`/`sendkeys` | 是 |
| `browser_automation` | 既有 playwright / browse.py | 视 mode |

- 顺序改为：**先发预告**（"待会会打开 X / 会抢焦点 / 会在后台常驻"）→ 再要授权 → 才执行。
- `launch_forced_relay()` 改为先预告、确认后才点火。
- **误报修正**：裸命令名（`cliclick`/`xdotool`/`ydotool`/`osascript`）要求出现在**命令位置**
  （段首或 shell 分隔符后），不再全文本 `\b…\b`；heredoc 主体与 `#` 注释不参与匹配；
  只读文本工具（grep/cat/echo/sed/awk…）的引号内容视为数据。
  `sh -c "…"`、`python -c "…"` 属真实执行，仍然拦截。

### H. 应用开关许可补全（用户第 2 条需求）
- `app_close_policy.py` 扩展为开关双许可：条目带 `allow_close` / `allow_open` / `background_only`。
- 补 `killall`；修带空格 App 名的引号往返（存入前归一化，比较时归一化）。
- 区分 `open -a X`（抢焦点=影响你，必须预告+授权）与 `open -a X --background`（不抢焦点）。
- 新增 `scripts/automation_consent.py`：会话/任务/持久三级授权记忆。
- 新增 `scripts/desktop_notify.py`：A 卡片（既有 `systemMessage`）+ B 系统通知
  （macOS `osascript display notification` / Linux `notify-send` / Windows Toast），
  受 `notifications.enabled` 控制，**默认 true**。
- 非 Codex 宿主降级：`additionalContext` 必带明确"即将/已经启动"文本，不再依赖卡片。

## 授权颗粒度模型（P2）

| 级别 | 触发说法 | 生命周期 | 告知 |
|---|---|---|---|
| 会话级 | "这次后台跑" | 当前会话内、参数未变 | 首次告知 |
| 任务级 | "启动后调试" | 到你说"调试完成"为止；完成即失效 | 每次启动告知 |
| 持久级 | "这个程序所有东西后台启动，无需问" | 跨会话，可 `/agent-approval forget` | **每次换会话/换功能都告知** |

铁律：
- 授权范围**严格等于点名的目标**。说启后端就只启后端，不顺手开前端或浏览器。
- 说完成后，下次涉及该程序**重新申请**。
- 记录进记忆仅限调试/上传等具名场景。

## 验证方式（每步都要真跑）

1. `~/.codex/agentrelay-env/bin/python -m compileall -q hooks scripts tests install.py`
2. `~/.codex/agentrelay-env/bin/python -m pytest -q`（全量；失败逐条修）
3. `~/.codex/agentrelay-env/bin/python scripts/verify_page.py --output runtime/page-verification`
   真实 Chromium：多导航、双主题、桌面/移动视口无横向溢出、0 console 错误。
4. 新增分类器单测：覆盖上表全部命令 + 误报用例。
5. 安装前单独列命令给用户确认。

## 执行顺序

A → B → C → D → E → F → G → H → 全量验证 → 提交 → 列安装命令待确认。

## 进度

- [x] PLAN 写入
- [x] G/H 后端（分类器 + 许可 + 通知 + 同意记忆）
- [x] A/B/C/D/E/F 前端
- [x] 全量测试
- [x] 同步安装到 codex / claude / pi（opencode 按要求不动）
- [ ] 提交待确认

## 执行结果（真实运行证据）

**分类器修复（G/H）**：`browser_interaction_policy.py`

| 命令 | 改动前 | 改动后 |
|---|---|---|
| `python app.py &` | 放行 | `background_process` |
| `open -a Slack` | 放行 | `foreground_window`（预告会抢焦点） |
| `open -a Slack --background` | 放行 | `background_window` |
| `sh -c 'open -a Slack'` | 放行 | `foreground_window`（本轮新发现的漏检） |
| `bash -c 'python app.py &'` | 放行 | `background_process`（本轮新发现的漏检） |
| `bash -lc '...'` / `-ec` / `--login -c` | 放行 | 正确识别组合旗标 |
| `echo hi 2>&1` | 曾误拦 | 放行 |
| `rg cliclick scripts/` | 曾误拦 | 放行（只读文本命令不执行参数） |

同时删除了 `_background_process()` 里 `return False` 之后的 16 行不可达死代码。

**新增模块**：`automation_consent.py`（三级授权 + 通知/同意分桶）、`desktop_notify.py`
（osascript / notify-send / Toast，失败静默降级）、`config_web_components.py`
（自绘 Select + `withBusy`）。三者都进了 `install.py` 的 `SCRIPT_FILES`。

**关键设计决定**：浏览器页面自动化与系统指针控制**永远一次一授权**，不允许复用
会话内声明；只有用户点名的程序级操作（开窗/后台进程）才按 `session/task/persistent`
复用。`mark_announced` 与 `record_declaration` 分两个独立桶，**通知过 ≠ 同意过**。

**前端（A–F）真实浏览器验证**（`runtime/check_components.py`、`runtime/check_features.py`，均 PASS）：

- 4/4 个原生 `<select>` 全部被自绘 listbox 接管；键盘 ArrowDown/Enter/Escape 可用；
  控制台 0 错误；390px 视口无横向溢出。
- `withBusy` 实测：`aria-busy=true` + 转圈 + `disabled`，结束后 DOM 完全还原。
- 终端路径：下拉自动列出本机 codex/claude/pi/opencode/hermes/kimi（未装的标「未找到」），
  选 Claude 后填入 `/usr/local/bin/claude`；「浏览…」走原生选择框；保留手动填写。
- API 表单：新增「获取模型」（走 `/api/models`，返回真实列表）；key 眼睛按钮
  `password → text` 且 `aria-pressed=true`；保存后表单清空。
- 会话协作（新标签页）：真实 peer 列表、指派任务（`/api/messages/send`，
  必填原因 + 二次确认）、仅测试连通；实测投递返回 `已投递 · claude:s2`。
- Fusion 间距：`margin-bottom` 从 0 变 20px，与下方统计卡实测间隔 20px。

**测试**：780 passed、3 skipped、93 subtests passed（基线 742，新增 38 个）。

**同步结果**：

| 宿主 | policy sha | 目录类型 |
|---|---|---|
| repo | `cdc94fb4345a` | — |
| codex | `cdc94fb4345a` | 真实目录（已脱离 magpie 软链） |
| claude | `cdc94fb4345a` | 真实目录 |
| pi | `cdc94fb4345a` | 真实目录（已脱离 magpie 软链） |
| opencode | `95616326b17b` | 按要求不动，保留为修复兜底 |

行为验证 9/9 通过于 repo/codex/claude/pi；opencode 保持旧行为（预期）。

**magpie 范围控制**：用 `magpie library skill off-here` 只关 4 个
（`agent-relay`、`agent-fusion`、`agent-image`、`browser-automatic`），
其余 37 个技能完好。`bitch-skill` 的 `offHere` 是用户此前自己关的，未触碰。
备份在 `/tmp/magpie-library-before.json`。

---

# PLAN — 统一 Hook 纯符号卡片（2026-11-20）

- [x] 用户批准先做兼容各宿主的纯符号版本，不加入颜色或可点击假按钮。
- [x] 需求卡、写入确认卡、危险操作卡共用 `◎` 标题和左侧边框。
- [x] Hook 相关测试 81 passed、20 subtests passed；Python 编译和 `git diff --check` 通过，已展示真实效果。
- [x] 用户认可初版后，继续精修分组标题、底部状态，并隐藏任务 ID 和英文状态。
- [x] 用户指定最终模板：标题书名号、顶部 `-|`、分组 `▼`、组内缩进与对齐、底部 `§`，按原样实现。
- [x] 用户批准统一 Commander 需求/执行/审查官确认和权限设置，再提交并安装到本机全部已接入宿主。
- [x] 全部卡片测试通过：644 passed、3 skipped、44 subtests；已提交 `5bbc2e1` 并推送。
- [x] 已安装到本机 Codex、Claude、Pi、OpenCode、Hermes、Kimi；安装目录实际渲染需求/危险/权限卡片已验证。
- OpenCode 仍保持 skill-only 边界，不虚构自动 Hook 门禁。
- 边界：只修改显示模板、对应测试和说明，不改变审批规则或内部审批字段。

---

# PLAN — 安装/卸载、宿主命令、应用许可与 Stop 大白话总结（2026-11-18）

> 状态：**代码修复已完成；最终验证结果见本节末尾。** 用户于 2026-11-18 明确批准执行全部计划。
> 本轮只修改仓库，未执行真实安装、未提交或推送。

## 用户已明确批准的范围
仅登记以下四项计划。具体修复需后续单独批准。

### 1. 取消勾选必须能真正取消 AgentRelay 接入

**已确认的现状**
- 终端取消勾选后回车仍是“按当前勾选安装”；`0/web` 只是跳过安装、打开网页配置，
  不是卸载（`install.py:1278-1325`）。
- 网页保存后仍调用 `apply_agent_targets()` 安装；Codex 还会被自动补回选择列表
  （`install.py:1915-1936`、`scripts/config_web.py` 的 `applyTargets()`）。
- 安装器没有卸载路径，因此 Windows 与 macOS 都有同样问题：取消勾选只会“不再安装”，
  不会移除以前安装的 Skill、Hook 或扩展。

**后期方案**
- 明确区分“安装/更新”和“停用并卸载 AgentRelay”，不能混用同一个勾选动作。
- 卸载只移除 AgentRelay 自己管理的 Skill、Hook、扩展和命令；保留用户自己的 Skill、
  其他 Hook、Provider 配置及运行数据，操作前备份。
- Codex 的公共运行时与 Codex 接入分开处理；不得在用户取消后悄悄重新勾选。
- 卸载后逐项验证目标 Skill 与 Hook 已移除，其他宿主配置未被误删。

### 2. Skill 存在不代表 `/agent...` 命令存在

**已确认的现状**
- Skill 文件、Hook、斜杠命令是三种不同接入物，不是安装 `SKILL.md` 就会自动出现命令。
- 当前只有 Pi 明确注册 `/agent-approval`、`/设置`、`/agent-fusion`
  （`scripts/agent_targets.py:1401-1417`）。
- Codex 文档声称可输入这些命令，但安装器没有对应命令注册代码；本机检查也未发现
  Codex、Claude、OpenCode 的 AgentRelay commands/prompts 文件。
- OpenCode 当前明确标为 `skill-only`，不能与 Codex/Pi 的完整能力混写。
- 宿主升级后“Skill 还在、命令消失”的具体文件变化尚无证据，不能断言是某次升级删除。

**后期方案**
- 按各宿主真实能力实现命令入口：Codex、Claude、Pi、OpenCode 分别验证，不支持则明确标为
  不可用，不再只在文档里假设 `/agent-approval`、`/agent-audit` 存在。
- 安装器增加“命令是否注册、是否能被宿主发现”的检查，而非只检查 Skill 与 Hook 文件。
- 提供统一、可发现的备用入口，并说明升级后如何重新注册。

### 3. 允许用户记住“可以关闭这个 App”，不再每次拦截

**已确认的现状**
- `taskkill`、`Stop-Process` 等一律被归为系统级危险操作。
- 批准后，`evaluate_pre_tool_gate()` 会从 `approved_keys` 删除该命令指纹
  （`hooks/agent_relay_tracker.py:3865`），所以完全相同的命令也只能执行一次。
- “先关闭 App，再启动 App”流程中的第二次关闭会再次拦截。
- `tests/test_hook_gates.py:1568` 明确测试当前的一次性批准行为。

**后期方案**
- 首次仍展示确认卡，显示真实进程名、PID、可执行文件路径和影响。
- 用户明确选择“以后允许关闭这个 App”后，保存规范化的应用标识；只放宽该 App 的关闭操作。
- 不能仅凭进程名或 PID 永久放行，尽量绑定可执行文件路径；系统关键进程、通配符、
  身份无法确认时继续每次确认。
- “允许关闭”不能扩展成“允许执行该 App 的所有命令”，启动命令仍独立判断。
- 支持通过权限设置查看、撤销应用许可；`strict` 保留每次确认，`standard` 可选择记住应用。
- 其他危险命令仍维持一次批准，不能扩大到 Git、部署、删库等操作。

### 4. 最终 Stop 先显示历史记录，再显示当前任务

**已确认的现状**
- `hooks/agent_relay_tracker.py` 的 `render_change_history()` 固定输出
  `📝 本次修改` 和 `🕘 上次修改`，README、SKILL 与测试也写死了该格式。
- 相关历史记录用于排查，但当前界面把历史任务一起显示，用户难以阅读。

**用户指定的最终形式**
```text
=================================历史记录==================================

- ⬆️(User)：补充安装说明

- ⬆️(Agent)：补充了 Windows 安装步骤和常见问题

=================================当前任务==================================

- ⬇️(User)：把页面右上角按钮改得明显点

- ⬇️(Agent)：修改了页面右上角按钮组件，按需求把按钮颜色从白色改成青色，样式从方块改成圆形
```

**最终方案与边界**
- 历史记录在上，最新任务在下；每段以 `- ⬆️(User/Agent)` 或 `- ⬇️(User/Agent)` 开头。
- `User` 必须先由 Agent 理解后提炼本轮目标；用户故意说复杂时，提炼“统一处理哪些模块、
  达到什么效果”，不能把长原文直接显示；未登记时显示“未提炼本轮需求”。
- `Agent` 说清改了哪个模块/功能/组件，以及按需求从什么状态改成什么状态，不能只写“已修改逻辑”。
- 纯问答、只读检查、未完成任务不伪造完成总结；无真实写入时不得为了套格式生成完成结果。
- 内部历史可继续保留供排查，Stop 界面只显示最近两次摘要。
- 同步修改 README、SKILL 和 `tests/test_change_history.py` 等现有格式断言，避免只改显示
  却留下相互矛盾的规则。

## 状态
- [x] 四项计划已登记（2026-11-18）
- [x] 取消勾选同步卸载，保留其他配置；终端 `none` 全部取消
- [x] Codex/Claude/OpenCode 命令文件注册，Pi 保留原生命令
- [x] 受限、可撤销的应用关闭许可；`strict` 仍逐次确认
- [x] Stop 按历史记录 + 当前任务显示 `- ⬆️(User/Agent)` / `- ⬇️(User/Agent)` 大白话摘要
- [x] Commander 仅允许 API/本地模型，API 优先；网页模型不参与
- [x] 安装器默认仅勾选已接入宿主，TTY 清单原地刷新
- [x] 最终完整回归：635 passed、3 skipped、44 subtests（2026-11-19）
- [x] `compileall`、`sh -n`、示例 JSON、`git diff --check` 通过
- 未验证：真实 Windows、真实各宿主斜杠命令发现、真实安装/卸载

---

# PLAN — Windows 兼容修复：审计门禁、编码、shell 命令与 PowerShell 别名（2026-11-15）

> 状态：**代码修复已完成；验证结果见本节末尾。** 原始排查证据保留如下。

## 用户已明确批准的范围
仅登记计划。代码修复、SKILL 修改、测试改动均**未开始**，需后续单独批准。

## 已确认的修复方向（用户已选）
- P1 审计门禁失效：修复。
- Windows 编码：抽公共模块，全部脚本接入（不保留重复实现）。
- Windows shell 命令：修改 SKILL，双份示例，按当前系统选择对应命令。
- PowerShell 别名漏检：一起修。

## 已复现的真实证据（2026-11-15 只读排查所得）

### 1. P1 — 审计危险命令门禁在脚本式调用下失效
`scripts/delivery_audit.py:710-723`：
`from hooks import agent_relay_tracker` 必然 ImportError（`hooks/` 无 `__init__.py`，
脚本式启动时 `sys.path[0]` 是 `scripts/`）；fallback 的 `parents[2]` 在仓库下解析为
`~/Desktop`、在安装布局 `~/.codex/skills/agent-relay/scripts/` 下解析为 `~/.codex/skills`，
两处都没有 `hooks/`，于是永久落到弱正则分支。

实测矩阵（脚本式 = `skills/agent-relay/SKILL.md` 教 Agent 用的方式）：

| 命令 | 脚本式调用 | 模块式调用 |
|---|---|---|
| `rm -f /tmp/x` | allowed | BLOCKED |
| `npm publish` | allowed | BLOCKED |
| `kubectl delete pod x` | allowed | BLOCKED |
| `git push --force origin main` | BLOCKED | BLOCKED |

直接后果：用安装后的真实路径（`~/.codex/skills/agent-relay/scripts/delivery_audit.py`）
跑 `run-behavior`，工作区之外的一个测试文件被 `rm -f` 删除，命令返回 exit=0。

测试盲区：`tests/test_delivery_audit.py:298` 只覆盖模块式导入路径，因此 624 项全绿也测不出来。

### 2. Windows 断码（GBK 控制台直接抛异常退出）
用 `PYTHONIOENCODING=cp936` 模拟中文 Windows 控制台：

```
scripts/agent_image.py:416   print(f"⚠️ {problem}")
→ UnicodeEncodeError: 'gbk' codec can't encode character '\u26a0'   exit=1

scripts/agent_relay.py:1067  print(f"✅ 对话已保存到 ...")
→ UnicodeEncodeError: 'gbk' codec can't encode character '\u2705'   exit=1
```

不是显示成问号，是抛异常终止进程。

逐字符结论：

| 字符 | GBK |
|---|---|
| `⚠` `️`(U+FE0F) `✅` `❌` `💬` `📷` `🔍` `🗑` `📋` `⏳` `❓` `•` `✓` `↔` | 崩溃 |
| `│` `↑` `→` `■` `…` `—` | 正常 |

现状是修了一半：
- 已有 `_configure_utf8_stdio()`：`hooks/`×2、`install.py`、`scripts/` 中 9 个。
- 缺失的 15 个入口脚本：`agent_relay.py`、`agent_image.py`、`agentrelay_console.py`、
  `agent_relay_archive.py`、`change_contract.py`、`deletion_policy.py`、`orchestrator_task.py`、
  `commander_provider_call.py`、`api_format_router.py`、`diagnose_web_provider.py`、
  `agent_relay_login.py`、`agent_fusion.py`、`agentrelay_daemon.py`、`junit_annotations.py`、
  `orchestrator_dispatch.py`。
- 已有的实现被重复了 9 遍（代码完全相同）。

补充：`hooks/` 注册命令已带 `-X utf8`，所以 Hook 本身不会崩；崩溃发生在 Agent 手动执行的脚本。

### 3. Windows shell 命令写错
`skills/agent-relay/SKILL.md` 共 11 个 bash 代码块，其中 6 个使用 `\` 续行 + POSIX 变量：

```bash
"$PYTHON" "$CODEX_ROOT/skills/agent-relay/scripts/delivery_audit.py" \
  run-behavior --home "$CODEX_ROOT" --session "<session>" \
  --phase green --cmd "python -m pytest -q" --kind test
```

- cmd.exe：`\` 不是续行符，会裂成 3 条独立命令；`$PYTHON` 不展开（应为 `%PYTHON%`）。
- PowerShell：`$PYTHON` 需为 `$env:PYTHON`，且 `&` 调用运算符不能省。
- 现有说明只有第 26 行一句「Windows 下把 POSIX 示例开头的 `"$PYTHON"` 改成 `& $PYTHON`」，
  内嵌引用 `--home "$CODEX_ROOT"` 完全没提。
- `skills/agent-fusion/SKILL.md:202` 用 `tail -n 100` 读日志，Windows 原生没有 `tail`。

### 4. PowerShell 别名绕过 Hook 门禁
Windows 上写/删操作大量使用 PowerShell 别名，门禁完全不认：

| 别名 | 完整 cmdlet | 危险判定 | 写文件判定 |
|---|---|---|---|
| `ri` | Remove-Item | None ❌ | False ❌ |
| `ni` | New-Item | None ❌ | False ❌ |
| `sc` | Set-Content | None ❌ | False ❌ |
| `ac` | Add-Content | None ❌ | False ❌ |
| `clc` | Clear-Content | None ❌ | False ❌ |
| `cpi` | Copy-Item | None ❌ | False ❌ |
| `mi` | Move-Item | None ❌ | False ❌ |
| `rni` | Rename-Item | None ❌ | False ❌ |

对照：完整 cmdlet 名 `Remove-Item` 判定为「删除文件或目录」且 writes=True；
`Set-Content`/`Add-Content`/`New-Item` 均 writes=True。即：同一个操作换个别名就绕过门禁。

实测样例：
- `ri -Recurse -Force C:\proj` → danger=None, writes=False（删除目录，两道门禁全漏）
- `gci . | ri -Force` → danger=None, writes=False

## 设计约束（执行时必须遵守）
- **`sc` 有歧义**：cmd.exe 下是服务控制（`sc delete <service>`，现有代码已判定为系统级操作），
  PowerShell 下是 `Set-Content` 别名。倾向**保持现有服务语义、不做别名映射**，
  因为 `Set-Content` 完整名已被覆盖，而误判服务命令的代价更高。执行前需再次确认。
- **公共模块位置**：放 `scripts/`。理由：`hooks/agent_relay_hook.py:19` 已
  `sys.path.insert(0, PROJECT_ROOT)`，且 `hooks/agent_relay_tracker.py:7613` 的
  `_shared_script_module()` 已支持 `scripts.*` 与安装布局双路径解析。
- **只读别名不能误拦**：`cat`/`gc`/`gci`/`gi`/`sls`/`type`/`dir`/`ls` 必须保持非写入判定。
  实测当前这些均 writes=False，改动后须保持。

## 执行步骤与验证条件（后期执行时按此走）

1. **新建 `scripts/stdio_encoding.py`**（单一实现）
   - `configure_utf8_stdio()`：reconfigure stdin/stdout/stderr。
   - `utf8_environment()`：`PYTHONUTF8` + `PYTHONIOENCODING`。
   - 验证：新增单元测试断言 cp936 下打印 `⚠️`/`✅` 不再抛异常。

2. **15 个入口脚本接入 + 删除 9 处重复实现**
   - 验证：`PYTHONIOENCODING=cp936` 下逐个跑 `--help`，全部 exit=0 且无 UnicodeEncodeError；
     全量 pytest 通过。

3. **修 P1 门禁**
   - `_command_allowed` 改为按候选根目录解析 tracker（复用 `_shared_script_module` 的路径逻辑）。
   - 找不到时**失败关闭**（返回 False），不再落到弱正则。
   - 新增回归测试：**脚本式调用**下 `rm -f`/`npm publish`/`kubectl delete` 必须被拒。
   - 验证：复跑上面的矩阵，脚本式与模块式结果一致。

4. **PowerShell 别名补检**
   - 在 `_command_name()` 之后加别名归一化，覆盖 `ri/ni/ac/clc/cpi/mi/rni`。
   - `sc` 按上面的约束处理。
   - 只读别名保持非写入。
   - 验证：7 个别名与完整 cmdlet 判定一致；只读别名无回归。

5. **SKILL 双份示例**
   - `skills/agent-relay/SKILL.md`：每个 bash 块配 PowerShell 等价块，去掉 `\` 续行改单行。
   - `skills/agent-fusion/SKILL.md:202`：`tail` 改跨平台写法或明确 PowerShell 分支。
   - 开头加「按当前系统选择命令」的判定说明。
   - 验证：脚本扫描确认每个 bash 块有对应 powershell 块；无裸 `tail`/`head`。

6. **收尾验证**
   - `pytest -q` 全绿（2026-11-15 基线：624 passed / 3 skipped / 44 subtests，耗时约 212s）。
   - `compileall` + `sh -n` + `json.tool` + `git diff --check`。
   - `PYTHONIOENCODING=cp936` 冒烟全部 CLI。

## 状态
- [x] 计划已登记（2026-11-15）
- [x] 公共 UTF-8 模块与所有入口脚本接入，GBK 冒烟无编码异常
- [x] 脚本式审计门禁复用完整 tracker，缺失时失败关闭
- [x] PowerShell 写入/删除别名补检，只读命令不误拦
- [x] SKILL 按系统提供无续行的 bash/PowerShell 双份示例
- [x] 最终完整回归：630 passed、3 skipped、44 subtests（2026-11-19）
- [x] `compileall`、`sh -n`、示例 JSON、`git diff --check` 通过
- 未验证：真实 Windows 控制台、真实安装环境

---

# PLAN — 工作档、五栏确认与证据闭环升级（2026-11-09）

## 用户已明确批准
吸收 flow 的接地气确认、五栏需求卡和 RED→GREEN，吸收 gstack 的严格证据闭环与
scope drift 审查；保留 AgentRelay 的 Fusion 协同和审查官模式。不复制 gstack 的 Bun、
Hook 全家桶、遥测、自动更新或 100+ Skill 重流程，也不改外部参考项目目录。

## 设计与范围
- 新增 `light`、`standard`、`strict`、`user_required` 四种工作档；所有实际写任务必须显式
  选档。纯问答、搜索和只读检查不建档、不弹卡；用户要求“必须检查/完整审查/必须测试”时
  强制 `user_required`，Agent 不能降档。
- `light` 不显示确认卡，但保留最小真实证据；复杂、共享、高风险或严格档使用五栏卡：
  `现象`、`期望`、`定位`、`边界`、`疑点`。疑点必须带推荐方案。
- 逻辑修改必须记录修改前指纹上的真实 RED（非零退出）和当前 candidate 指纹上的真实
  GREEN（零退出，包含测试数量）；缺少或指纹不匹配时阻断完成声明。
- 评审证据冻结 candidate 指纹；评审后继续修改则标记 `stale`。canonical scope drift 状态
  统一为 `DONE`、`PARTIAL`、`NOT_DONE`、`CHANGED`、`UNVERIFIABLE`，并要求完整覆盖。
- 审计在首次真实写入前建立基线；Hook 继续负责门禁，不在 `PostToolUse` 事后补造修改前状态。
- Skill 采用一个 router 加少量按需 references，避免复制 gstack 的高认知成本流程。

## 实施与验证
- 先写失败测试，再实现工作档、五栏 schema、RED→GREEN、评审指纹、scope drift 和前移基线。
- 同步 `delivery_audit.py`、`approval_policy.py`、`change_contract.py`、Hook、Skill
  references 与 `install.py` 安装清单。
- 运行专项测试、完整 unittest、`py_compile`、`git diff --check` 和 Skill 校验；真实 Fusion
  成功结果才能登记独立复核，失败时继续本地验收并如实记录。
- 检查桌面既有卡片说明 HTML，保留用户文件；需要补充时生成新文件而不覆盖未知内容。
- 不提交、不推送；保留工作区已有未提交改动。

## 状态
- [x] 工作档与五栏确认卡 schema；真实写入必须显式选档，旧任务批准会派生并落盘最低档。
- [x] RED→GREEN、candidate 指纹与 stale 评审。
- [x] canonical scope drift 与完整覆盖。
- [x] 首次写入前审计基线、Skill references 和安装清单。
- [x] 专项与完整回归通过：488 项通过、1 项跳过；`py_compile` 与 `git diff --check` 通过。
- [x] 桌面卡片说明 HTML 已核验：桌面 1440×1000、移动 390×844 均完整渲染；
  页面无横向溢出、锚点缺失、空白段或正文裁切，移动端宽表使用局部横向滚动。
- [x] Codex、Claude、Hermes 安装同步与宿主验证通过；活动 Tracker 和
  `approval_policy.py`/shim 已核对到新实现。
- [x] README 已改为白话新手教程；删除过期模拟报告和演示脚本，保留正式 `tests/`，
  并统一 CI/开发文档到 pytest 完整测试入口。
- [x] 页面截图前增加有限动画稳定等待，修复主题切换期间截图发暗的问题。
- Fusion 独立复核未形成结论：首次 `FUSION_STEP_LIMIT`，缩窄范围后
  `FUSION_PROVIDER_CALL_FAILED`（读取超时）；没有把它登记为已复核。
- 本轮提交和推送状态以最终 Git 记录为准；未验证 Claude/Hermes 真机交互与 Windows 真机。

---

# PLAN — 统一审批配置下的回收站删除策略（2026-11-06）

## 用户已明确批准
复用 `/agent-approval` 三档，不新增配置；默认/strict 回收站，relaxed 简单删除可直删，临时证据不显示多余卡片。

## 范围与验证
- 仅明确命名的临时证据在 standard 下静默回收；普通项目/长期/用户文件仍审批，strict 也仅回收。
- 回收站保留 manifest 和恢复路径；不处理符号链接/通配符/危险链，不将 /tmp 一律视为可删。
- relaxed 仅简单 rm/rmdir/unlink 直删，Git/部署等危险行为仍门禁。
- 已验证真实 Hook→受控回收命令→文件回收，完整回归 463 项通过、1 跳过。
- 已修复删除模块缺失导致无关 Git 危险卡静默失效；保留现有卡片布局与未提交改动。

## 状态
- [x] 实现删除策略、安装清单、隔离测试与文档。
- [x] 同步安装副本并核对真实权限未改变；未提交、未推送。
- [x] 最终完整回归 463 项通过、1 跳过；实际 Claude shim 静默回收、manifest 生成、真实 standard 未改变。
- 未验证：系统原生回收站（当前使用 AgentRelay 可恢复回收目录）、Windows 真机。

---

# PLAN — 少打扰、幂等委派与授权版本绑定（2026-11-06）

## 用户已明确批准
按参考项目建议实现，不引入外部框架；保留当前卡片布局及未提交修改，不提交、不推送。

## 范围与验证
- 同一任务同一失败只提醒一次，显示可读的待验收/可重试/Provider 暂不可用状态。
- Fusion 以稳定 request ID 记录委派、投递和结果；重复触发复用结果，异常中断不自动重试，仅显式 retry。
- 批准保存权限模式与范围；恢复时策略收紧或范围变化必须重新确认，既有危险命令和 diff 门禁不变。
- 先补失败测试，再实现；运行专项与完整 unittest、py_compile、diff check，并同步安装副本。

## 状态
- [x] 实现并验证幂等委派、提醒去重与授权版本绑定。
- [x] 完整 unittest 452 项通过、1 跳过；py_compile、diff check 通过。
- [x] 真实 Fusion 同一请求两次调用返回同一 request ID，第二次 deduplicated=true，未再次请求 Provider。
- [x] 真实 boos-api 返回唯一投递标记 AR-PROVIDER-1793948397；三次调用实际 Provider 请求 2 次，同请求去重且不同 request ID 独立投递成功。
- [x] 已备份同步各宿主安装副本；未提交、未推送。
- 未验证：真实 Provider 故障恢复、Windows/Hermes 真机；不伪造自动恢复或独立审查通过。

---

# PLAN — 清理、完整回归与 GitHub 发布（2026-11-05）

## 用户已明确批准
用户回复“全部执行”，批准已列出的 PLAN/README/.gitignore 更新、生成物清理、验证、提交和推送；保留所有正式测试源码。

## 范围与验证
- 清理忽略的 runtime 测试事件、Python/pytest 缓存和本轮 `/tmp/agentrelay-release-*` 证据，不删除源码、测试、Provider 或权限配置。
- 提交全部有效 Hook、调度、审批、交付审计、页面验收实现及其测试；README 随同一提交更新。
- 完整 unittest 初次因隔离 HOME 无 Chromium 失败；复用已验证存在的本机浏览器缓存后，428 项通过、1 项跳过，退出码 0。
- 真实 Chromium 配置页检查通过，错误列表为空；已读取桌面浅色和移动端截图，导航、表单、布局和内容可见。
- 最终静态、隐私、diff 和交付审计在最终文件版本上执行；推送后核对远端提交及 CI。

## 状态
- [x] 用户批准全部计划。
- [x] .gitignore 保留全部正式测试并忽略 pytest 缓存；README 已包含本轮功能说明。
- [x] 428 项单元测试通过（1 跳过）及真实 Chromium 页面检查通过。
- [ ] 最终审计、清理、提交、推送与远端核对。
- 未验证：Windows/Hermes 真机及真实线上 Provider。

---

# PLAN — 审计触发、轻量样式与原生视觉修复（2026-11-05）

## 用户已明确批准
开始执行并直接应用到 Codex 和 Claude；不是继续扩大审计。

## 范围
- 问答/Hook 提醒不构成执行授权；不得因解释概念自动审计、修改或调用 Fusion。
- relaxed 仅大型/多文件/多目标/共享/高风险审计；standard 单点样式轻量验证，strict 保留完整审计。
- 颜色、圆角、按钮方圆等单文件单点样式不做完整需求/独立审计，保留目标与目标外检查。
- 当前主 Agent 原生视觉默认可用；agent-image 仅是明确无视觉时的可选借用，不得因未调用而判定无视觉。
- 旧审计不拦截新问答；同一待办不推动自审循环，非页面不触发截图门禁。
- 直接同步 Codex 和 Claude 受管文件，备份后原子替换，不修改 Provider 配置。

## 验证
- 先补 relaxed 小改不建审计、轻量样式检查、strict 完整闭环、原生视觉、旧状态不劫持问答和重复 Stop 测试。
- 运行专项与完整 unittest；真实小样式 Chromium 目标/边界验证，读取截图后清理。
- 验证 Codex 和 Claude 安装副本一致，当前 standard 配置不被测试改变。
- 不提交、不推送；Windows/Hermes 真机与线上 Provider 未实测则明确列出。

## 状态
- [x] relaxed 小任务不做正式审计，大/多文件/多目标/共享/高风险升级；standard 单点样式轻量，strict 完整门禁。
- [x] 问答与 Hook 提醒不授权执行；旧审计不劫持新问题，非页面不触发截图门禁。
- [x] 原生视觉默认；未调用 agent-image 不等于无视觉；读取用户图片不创建页面审计，虚假视觉完成仍阻断。
- [x] 单点按钮圆改方真实 Chromium：目标 borderRadius=0px、两个目标外元素位置尺寸/样式不变，原生视觉认证通过，截图清理 0。
- [x] relaxed 小样式仅轻量目标/边界提示，strict 保留完整页面验收；55 项专项通过。
- [x] 已直接同步 Codex 和 Claude 受管文件并核对一致，未修改真实权限模式。
- [x] 修复后台 `<task-notification>` 覆盖原始需求；23 项审计测试通过，历史提醒明确不是执行授权。
- [x] 修复已直接同步 Codex 和 Claude；当前旧记录只读核对，未再次自动执行审计。
- [x] 修复生命周期：信息性提问不恢复旧审计，后台通知不创建/延续问题；待审批疑问仍走语义审批桥；问题关闭停止提醒并保留历史。
- [x] 61 项审计与 Hook 专项通过；修复已同步 Codex 和 Claude，安装副本一致。
- [x] 活跃审计与历史记录分离：缺少 active_edit 的旧记录不重启，实际修改才激活；完成关闭提醒，后续修改重新审计。
- [x] Stop 对系统通知/解释性回复不重新启动计时；78 项审计、Hook、会话隔离专项通过。
- [x] 最终激活逻辑：begin 三态兼容，新任务激活/同任务继承，显式关闭不得复活；当前旧提醒已关闭为历史，active_edit=false，门禁不再触发。
- [x] 78 项专项通过，Codex 和 Claude 最新副本已同步；该计划当时未提交、未推送，最终全量回归以本轮输出为准。

---

# PLAN — 分档交付审计与 gstack 参考实现（2026-11-05）

## 用户已明确批准
- 可下载并引用 gstack 的审计流程/代码作为参考，保留 MIT 来源与许可；不运行其安装器，不混入其 Hook。
- `/agent-approval` 统一绑定权限与审计深度：strict 完整闭环，standard 默认轻量但必要时升级，relaxed 减少普通步骤但安全底线不变。
- 实现→真实检查→页面/截图（有视觉时）→对照用户需求审计→通过才汇报；发现问题先修复并复验。

## 范围与边界
- 新增通用 `delivery_audit` 结构化状态、审计入口与 Stop 门禁；复用现有页面/视觉、契约和 Fusion 证据。
- 主 Agent 读取真实 diff、运行与项目匹配的检查、逐项对照需求；Hook 不臆造语义审查通过。
- 独立审计仅在实际 Fusion 结果可用时记录；失败/未配置由主 Agent 本地完成，不冒充独立复核。
- `/agent-audit` 显示真实待办，不用一张“审计通过卡”代替执行。无页面任务不强制截图；无视觉保留用户复查。
- 不修改 Provider、权限配置默认值或危险命令规则；保留用户已有改动，不提交、不推送。

## 验证
- 先测：strict 缺审计阻断，缺需求/diff/行为/视觉/主审证据阻断；standard 小改轻量、复杂自动升级；relaxed 不豁免目标/危险/共享门禁。
- 后续修改使审计过期；重复 Stop 不重复提醒；未配置 Fusion 不阻塞本地审计；真实独立结果才记录。
- `/agent-approval` 展示三档说明、`/agent-audit` 待办和结构化登记、安装版端到端。
- 全量 unittest、真实 Chromium 正负例、py_compile、diff check、Codex/Claude/Pi 安装副本一致。

## 状态
- [x] 已读取 gstack 官方 review/QA/ship 流程与 MIT 许可；API 下载参考，未运行安装器或混入 Hook。
- [x] `delivery_audit.py`：需求、diff、真实行为、视觉、主审、独立审计证据与真实工作区指纹。
- [x] `/agent-approval` 三档审计绑定；strict 完整，standard 轻量/自动升级，relaxed 保留底线。
- [x] `/agent-audit` 真实待办；`run-behavior` 实际执行、零测试拒绝、危险命令复用门禁；Fusion 真实结果/本地兜底。
- [x] 页面视觉认证自动复用，无视觉用户复查；后续文件修改使审计过期。
- [x] 50 项专项与 Hook 集成测试通过；完整回归 396 项通过（1 跳过）。
- [x] strict 非页面完整闭环与真实丰富页面视觉/边界/交付审计通过；截图清理 0；安装副本一致。
- [x] 当前会话真实执行 `/agent-audit`：需求逐项、真实 diff、55 项行为测试、主审和本地对抗性审查登记完成；Fusion 实际超时，按不可用兜底，不伪报独立通过。
- [x] 主审补齐 partial/not_done/unverifiable 需求状态、失败显式复检、Fusion 超时原因与页面语法错误；90 项专项通过。
- [x] 审计发现即修复并复验，当前安装副本一致；最终完整回归以本轮输出为准。
- 未验证：真实线上 Fusion 成功审查、Windows/Hermes 真机；当前主会话未执行页面视觉验收。该计划当时未提交、未推送。

---

# PLAN — 截图、目标边界与证据闭环缺陷修复（2026-11-05）

## 用户已明确批准
修复上一轮实际复现的全部关键缺陷，并在完成后验证；不是只补文档或让旧测试继续通过。

## 已复现问题与修复边界
1. `verify_page.py --after` 漏传 `--invariant` 会跳过目标外检查并放行；自动继承修改前选择器，缺失/失败均阻断。
2. `target_review` 绕过最终文件哈希检查；目标验收后再次编辑必须使证据失效。
3. `/tmp` 与 `/private/tmp` 以及状态文件/证据目录不一致；统一路径并保证清理真实生成图片。
4. 伪 PNG 头可登记视觉通过、一字符文本可当 UI 参考证据；解码验证真实图像，绑定实际图像读取或结构化视觉 Provider 结果，参考证据必须可读且包含逐项对照。
5. 无视觉流程仍强制截图、自由文本可冒充非视觉检查；提供无截图 Chromium 检查，结构化记录 DOM/布局、控制台、diff、交互和目标外结果，最终只能请用户复查，不能声称视觉通过。
6. 普通“按钮文字改成……”未生成契约；补齐 UI 修改识别，草案不造成二次审批或伪造参考验收。
7. Claude/Pi 的 Skill.md 未同步；使用已有备份/原子安装方式同步所有已接入宿主。

## 验证计划
- 先为每个缺陷增加失败测试，再实现；测试均使用临时 HOME/工作区，不读取或改写真实 Provider 配置。
- 真实 Chromium 正例：目标改对、目标外不变、实际 Read 图片、登记、清理、Stop 放行。
- 负例：目标未达成、目标外移位、after 漏 invariant、验收后再次修改、伪造图片、伪造参考证据、无视觉错误声明。
- 安装版配置页六导航/主题/表单/桌面移动；完整 unittest、py_compile、diff check、安装副本一致性。
- 仅删除本轮证据目录内截图；不提交、不推送。Windows/Hermes 真机与线上 Provider 未实测则明确列出。

## 状态
- [x] after 自动继承 invariant；位置尺寸及计算样式逐项比较，缺失/失败阻断。
- [x] 后续编辑保留 before 基线但清除旧验收；最终文件 SHA-256 变化即阻断，失败不残留旧通过状态。
- [x] `/tmp`/`/private/tmp` 归一化；真实图片校验、逐项观察、逐项参考对照、截图安全清理。
- [x] 无视觉 `--no-screenshots` 真实 Chromium 结构化检查、真实点击/输入；只能用户复查，不冒充视觉通过。
- [x] 普通按钮文字/输入框等 UI 草案；草案不重复审批、不伪造参考验收。
- [x] Codex/Claude/Pi Skill 与受管脚本备份后原子同步，最终文件一致。
- [x] 真实 Chromium 正例、漏 invariant、目标外变化、后续编辑、伪图片、伪参考、无视觉及安装版流程验证；实际读取截图，审查后剩余 0。
- [x] 原生视觉认证要求逐项观察、`--self-reviewed` 与自评审签名；多目标逐项独立截图及内容哈希，声明范围不得超出认证覆盖。
- [x] 显式契约优先于自动草案，明确批准可正常恢复待审批状态；64 项专项测试通过。
- [x] 安装版视觉认证 CLI、截图清理为 0、Stop 放行与再次编辑阻断实测；Codex/Claude/Pi 最终副本一致。
- [x] 最终完整回归：368 项通过、1 项跳过；py_compile 与 diff check 通过。
- 未验证 Windows/Hermes 真机与线上视觉 Provider，该计划当时未提交、未推送。

---

# PLAN — Agent Approval 数字设置入口（2026-11-05）

## 目标
- `/agent-approval` 与 `/设置` 显示当前模式、1/2/3 数字选项和逐项说明；也可直接 `/agent-approval 2`。
- `1=strict`、`2=standard`、`3=relaxed`；保存仍使用现有 `approval_policy.save_policy()` 和同一配置文件。
- Pi 提供原生选择菜单；其他已接入 Hook 的宿主使用可见菜单 + 数字回复，菜单未打开时不拦截普通数字消息。

## 范围与边界
- 修改 `approval_policy.py`、Hook 提示入口、Pi 扩展和对应文档/测试；不新增第二套策略。
- 不改 Provider、危险命令门禁、共享影响、元素边界、视觉验收或当前任务的批准范围。
- 设置完成后回读配置验证；非法数字不保存、不冒充成功。保留现有命令行 `show/set`。
- 安装采用项目已有的备份与原子替换函数；不修改真实 Provider 配置，不提交或推送。

## 验证
- 数字映射、说明、默认模式、非法输入、CLI/Hook 持久化、菜单取消与单独数字不误触。
- 设置不批准已有待确认任务；Pi 原生菜单实际调用同一设置脚本。
- 专项测试、完整 unittest、`py_compile`、`git diff --check`；安装副本一致性核对。

## 状态
- [x] `/agent-approval`、`/设置`、数字 `1/2/3`、逐项说明与同一配置持久化；保留 CLI `show/set`。
- [x] Pi 原生菜单 + Hook 菜单；未打开菜单时普通数字不被消费；非法输入不保存。
- [x] 设置后回读；不改变当前待批准任务或危险/共享/元素边界。
- [x] 专项测试和真实安装版隔离 HOME 菜单/保存烟雾测试通过；Pi 模拟运行选择并持久化通过。
- [x] 共享模块加载器只在目标模块存在时使用包导入，避免命名空间包影响安装目录回退。
- [x] 全量 345 项通过（1 项跳过）；py_compile、diff 检查、真实配置保持 standard、安装副本一致。
- 未修改真实权限模式，该计划当时未提交、未推送。Windows/Hermes 宿主交互仍未真机验证。

---

# PLAN — 目标元素修改成功与前后对照验收（2026-11-04）

## 目标
- 不只验证“页面没乱”，必须证明指定目标确实变成预期状态，且目标外无副作用。
- 修改前记录目标选择器/计算样式/位置尺寸；修改后读取同一元素并比较 expected_changes。
- 缺目标证据、目标未达成、目标外回归均阻断；无视觉仍需用户复查。

## 实施
- `visual_review.py` 增加 target_selector / expected_changes / before/after / target_verified。
- `verify_page.py` 支持目标元素快照与目标区域截图，保持整页边界检查和截图清理。
- `change_contract.py` 与 Skill 接入目标验收字段；完成前不得伪造 target_verified。
- 新增目标成功/目标失败/副作用/缺证据测试及真实 Chromium 局部元素验证。

## 状态
- [x] 目标前后 computed style、位置尺寸、局部截图与 target_verified；真实 Chromium 红→绿按钮通过。
- [x] 普通 UI 请求自动生成草案，不强制二次审批；显式约束仍需批准。
- [x] 复用证据必须为真实文件；目标外位置尺寸逐项验证，不能仅声明无副作用。
- [x] 全量 341 项通过（1 项跳过）；已同步安装版。
- 未验证：真实 Windows 主机端到端、Hermes 宿主可见性、真实线上视觉 Provider；均有明确降级。

---

# PLAN — 公共实现复用优先与禁止重复造轮子（2026-11-04）

## 目标
- 先检索项目已有组件/样式/交互，优先复用或扩展；不得绕过公共实现自行另造骨架。
- 有复用依据却新建同类组件默认阻断；确需新组件必须列明缺口、影响和显式批准。
- 确认卡、子 Agent 提示、写入与验收共用同一约束。

## 范围
- `change_contract.py` 增加 reuse_evidence / new_component_approved / reuse_checked。
- Hook 写入门禁与卡片；Skill 文档；复用/新建/共享影响测试与全量回归。
- 不改业务页面、Provider 或视觉样式。

## 状态
- [x] 复用优先门禁、真实复用文件校验、新组件明确授权、普通 UI 草案与子 Agent 继承。
- [x] 全量 341 项通过（1 项跳过）；已同步安装版。

---

# PLAN — 页面视觉验收与截图清理（2026-11-04）

## 用户已确认
- 页面修改必须有验收：能视觉审查时后台截图检查目标与目标外副作用；无视觉时不强制截图，
  但 Agent 必须先完成 DOM/尺寸、控制台、diff 与交互检查，再明确请用户看页面（模型无视觉）。
- 截图验收完成后全部删除，不保留垃圾；仅留文字结果与清理状态。
- 多目标/复杂修改由 Hook 出卡，不能依赖 Agent 自行想起确认卡。

## 实施范围
- `visual_review.py`：native/agent-image/unavailable 三种审查与清理；user_review_required 不得冒充通过。
- `verify_page.py`、`page_verification.py`、Hook Stop：验收证据与清理绑定，过期/缺失不能完成。
- `agent-image` / Fusion / Relay Skill、安装清单、测试与本地模拟。

## 验证
- 有视觉通过、无视觉降级、Provider 失败、缺副作用检查、截图清理、Stop 阻断；全量回归。

## 状态
- [x] native/agent-image/unavailable 验收；无视觉必须先完成非视觉检查并请用户复查，不能冒充通过。
- [x] 验收后删除证据目录截图，仅留文字结果；真实 Chromium 4 张审查后剩余 0。
- [x] 全量 329 项通过（1 项跳过）；已同步安装版，该计划当时未提交、未推送。

---

# PLAN — Fusion 默认辅助与失败降级（2026-11-04）

## 目标
- delegable=true 且任务适合时主动尝试 Fusion，不靠主 Agent 记忆；实际 delegate 才算调用。
- 未配置/不适合/Commander 子会话直接跳过；API 失败主 Agent 继续完成，不阻塞。
- 失败提醒同会话最多 3 次，后续静默；成功/未调用/失败均有证据，不能伪报复核。

## 实施
- 新增 `fusion_assist.py`：任务适用性、状态检查、单次委派、会话级结果与失败提醒计数。
- Hook 在任务开始、适当工具进度和 Stop 提示补尝试；不在 Hook 内偷偷请求外部模型。
- 委派返回结果写入会话状态，供收尾提示和统计；与 Commander/现有互斥保持一致。
- 文档、安装清单、成功/未配置/API 失败/3 次提醒/第 4 次静默/恢复测试与本地模拟。

## 状态
- [x] Fusion 适用任务提醒、实际 delegate 证据、未配置静默、失败最多 3 次提醒、第四次静默。
- [x] 主 Agent 本地继续完成；成功也需独立验收；Commander/子会话不调用。
- [x] 实际 CLI 模拟成功与失败计数通过；全量 324 项通过（1 项跳过）。
- [x] 已同步安装版，Provider 配置未改；该计划当时未提交、未推送。

---

# PLAN — 多 Agent 与跨平台确认卡兼容（2026-11-04）

## 核实
- 卡片共享纯文本核心，不依赖 macOS；Codex/Claude 协议兼容，但 Claude 漏注册 PreToolUse。
- Pi 有 tool_call 阻断和 ui.notify；旧实现 display:false 且未接 tool gate。
- Hermes 走 context，Kimi 仅 Stop stderr；OpenCode skill-only，DeepSeek CLI 无扩展机制，不得宣称全自动。

## 实施
- Claude 注册 PreToolUse；Pi 通过 tool_call 调主 Hook，并显示 systemMessage 纯文本卡。
- 保持 Hermes/Kimi 协议适配；Windows 使用 argv/list2cmdline 与 Scripts/python.exe。
- 添加宿主能力测试、Pi 运行时测试、Windows 路径测试与完整回归；更新能力矩阵，不伪造其他平台实测。

## 状态
- [x] Claude 补齐 PreToolUse 注册，保留其他 hooks。
- [x] Pi 可见通知卡 + tool_call 阻断，模拟运行时测试通过。
- [x] Hermes/Kimi 协议适配保留；OpenCode/DeepSeek CLI 明确降级。
- [x] 全量 308 项通过（1 项跳过）；实际 Claude 配置与 Pi 扩展部署核对通过。
- 未验证：真实 Windows 主机端到端；Hermes systemMessage 的宿主可见性。能力矩阵已明确，不冒称支持。

---

# PLAN — 元素级作用域与确认卡优化（2026-11-04）

## 用户明确的边界
- 指定模块/容器/元素时，默认只改该对象；未备注“不影响别人”也绝不扩到公共组件。
- 指定大模块下全部元素，只能影响该模块；只有明确全局/全部，才可改共享全局实现。
- 改目标属性不能造成兄弟元素位移、尺寸变化或交互回归；如需父布局/共享代码影响，先提出再确认。

## 实施范围
- `change_contract` 增加 target_scope、allowed_properties、forbidden_effects、shared_files/shared_impact、unchanged_checks；局部目标改共享文件默认阻断。
- 三种卡片重构为决策摘要→目标/边界→技术细节→验收/操作，移除与精确约束冲突的笼统文案。
- 保留既有状态机、Provider、任务计时及文件级门禁；不改 Web 配置页视觉。

## 验证
- 局部滚动条不得改公共组件；全局明确授权才允许；父容器布局副作用需再确认；子 Agent 继承。
- 普通/Codex 卡片快照与内容测试、完整回归、真实 Hook 和安装版卡片输出检查。

## 状态
- [x] 元素/模块作用域、允许属性、禁止副作用、共享文件门禁、不变验收字段与文档。
- [x] 局部滚动条禁止修改共享组件，明确全局才允许；共享文件绕过写入后最终 diff 仍失败。
- [x] 需求/执行/安全卡按决策摘要→目标边界→验收分组，保留既有图标与状态兼容。
- [x] 21 项约束测试通过，全量 306 项通过（1 项跳过）；安装版实际卡片和共享阻断已验证。
- 该计划当时未提交、未推送；远端 CI 未针对本轮运行。

---

# PLAN — 严格变更约束业务（2026-11-04）

## 目标
实现桌面《AgentRelay-UI风格约束方案》：默认严格参考，用户明确授权后才自由优化；允许文件、UI 参考、数据/接口/逻辑禁区和额外 Bug 处理进入同一确认卡，并有硬门禁与真实 diff 验收。

## 范围与边界
- 新增 `scripts/change_contract.py`，复用 tracker 任务门禁、ConfirmationCard allowed_files 和 Commander/Fusion 子任务入口。
- 显式约定参考来源和允许文件，不猜测 UI 参考；未建立约束的普通任务保持现有行为。
- 批准后冻结基线，完工按真实 diff 检查越界文件；样式任务禁止非样式文件变化。
- Commander/Fusion 通过环境变量和提示继承同一约束，不共享密钥。

## 验证
- 确认卡字段、严格/自由模式、名单外写入、扩大范围重新确认、diff 越界、样式任务数据变化、子 Agent 继承。
- 全量 unittest、真实 Hook、Chromium、静态/隐私检查；已安装 Skill 同步后验证。

## 状态
- [x] 显式严格/自由约束、确认卡条款、批准后基线、名单外写入阻断、扩大范围重新确认。
- [x] Git/非 Git 真实 diff、样式任务业务文件禁区、参考对照证据绑定与 Stop 验收。
- [x] Commander 子进程环境与提示、Fusion 会话继承同一约束；确认卡持久化保留字段。
- [x] 17 项约束测试通过；全量 302 项通过（1 项跳过）；py_compile 与 diff 检查通过。
- [x] 已同步安装版；临时安装布局实测“提议→批准→越界阻断→参考证据→Stop 放行”通过。
- [x] 文档已补充。全量 302 项通过（1 项跳过）；隐私扫描无新增敏感内容。
- 边界：范围/冻结规则由代码强制；视觉一致性需真实截图或对照报告，不能用浏览器可运行替代。
- 该计划当时未提交、未推送；远端 CI 未针对本轮运行。

---

# PLAN — 清理、隐私审计与 GitHub 提交（2026-11-03）

- 仅处理 AgentRelay-Hub 当前改动；保留测试源码，不混入 all-agent-config。
- 删除可再生/忽略的 runtime 截图与事件、日志、预览图、Python/pytest 缓存、.DS_Store、未跟踪历史对话残留；不删已跟踪源码或配置。
- 对待提交文件检查密钥、Cookie、会话、个人路径和敏感运行数据；运行测试、真实页面检查和静态检查。
- 用户已明确授权 commit + push；在 main 上直接提交并推送 origin/main，随后核对远端 commit 与 CI 状态。

## 状态
- [x] 已删除忽略的 runtime/logs/预览图、Python/pytest 缓存、.DS_Store 和历史对话残留；保留测试源码。最终截图仅在 /tmp。
- [x] 隐私审计：无真实密钥/Cookie/会话；旧测试中的个人路径已替换，私钥字样仅安全测试的虚构负面夹具。
- [x] 提交前：285 项通过（1 项跳过），真实 Chromium 通过，静态检查通过，本地与 origin/main 同步。
- [x] 首次提交 9cef840 已推送 GitHub；后续修复与最终提交见下方记录。

- [x] 首次推送 9cef840 后远端 CI 在 DeepSeek 路由测试失败；干净环境复现根因是测试读取本机私有配置。已用固定 hybrid mock 隔离测试，生产逻辑不变；截图 artifact 仅在有结果时上传。

---

# PLAN — 配置中心视觉优化（2026-11-03）

## 范围
只优化 AgentRelay-Hub `scripts/config_web.py` 的布局、配色、卡片、表单和移动端显示；不改 Provider API、保存逻辑、安装流程或数据。

## 设计
- 深色/浅色共用一套更克制的工作台视觉：减少霓虹和扫描线，蓝绿主色、清晰边界、统一圆角与间距。
- 侧栏、页面标题、统计卡、Provider 信息与操作区建立明确层级；手机上统计卡三列紧凑显示，操作按钮自适应。
- 保留六个导航、主题切换、表单及全部原功能。

## 验证
- 真实 Chromium 六导航、双主题、桌面/移动检查与截图；补看浅色主题和各 Provider 表单。
- 全量 unittest、Python/Shell/JSON 静态检查、`git diff --check`。
- 同步已安装 Skill 的 `config_web.py`，再用安装后的真实页面生成器检查。

## 状态
- [x] 视觉优化完成：克制的工作台配色、统一卡片与按钮、紧凑统计卡、Provider 操作区和手机三列统计。
- [x] 真实 Chromium：六导航、双主题、Web 新增表单、桌面/移动检查通过；保存 4 张截图，无控制台错误或横向溢出。
- [x] 全量 285 项通过（1 项原有跳过）；py_compile 与 diff 检查通过。
- [x] 已同步安装版 Skill，并再次用安装版生成器通过相同浏览器检查。
- 证据：`runtime/page-verification-ui-v2/`、`runtime/page-verification-ui-installed/`。

---

# PLAN — 页面改动真实验证门禁（2026-11-03）

## 已核实的问题
- CI 只有 Python/shell/JSON 静态检查，没有配置页浏览器回归。
- Playwright 用于 Provider 自动化及一条回答提取测试，不是页面交付门禁。
- Stop 只按助手完成措辞结算问题，没有页面修改与验证证据关联。

## 目标
修改 HTML/CSS/JS/页面模板后，必须以真实 Chromium 打开页面、检查控制台、切换主要导航/主题、截图，并留下与当前文件版本绑定的验证记录。无记录、检查失败或文件后来又被修改时，禁止以“页面已完成/已验证”收尾。

## 方案
1. `scripts/page_verification.py`：Hook 侧记录页面文件路径和 SHA-256，核对当前版本与验证证据；只在页面改动且助手声称完成时触发，兼容 Stop 重试。
2. `scripts/verify_page.py`：真实 Chromium 加载本地配置页，捕获 console/pageerror/requestfailed，逐个点击导航、切换主题、检查桌面及手机布局并截图；原子写 JSON 证据。默认不访问外部 Provider。
3. Hook 接入 PostToolUse 与 Stop，不修改既有计时/归档结构；验证失败不伪造完成状态。
4. 浏览器专项测试 + 无浏览器单元测试；完整 unittest、静态检查和真实截图检查。

## 边界与回滚
- 非页面任务不触发；没有 Playwright/Chromium 时明确失败并列出未验证项，不自动放行。
- 只写 AgentRelay 自己的验证状态与截图，不修改用户配置、不登录网站。
- 移除 Hook 两处接线即可恢复原行为，验证器可独立运行。

## 状态
- [x] 真实 Chromium 配置页检查器：六导航、明暗主题、桌面/移动布局、console/pageerror/requestfailed、截图与 JSON 证据。
- [x] Hook 文件指纹、Bash 工作区增量、Stop 阻断与下一提示补验证提醒；非页面任务不触发。
- [x] 安装清单与已安装 Skill 同步；旧 tracker/SKILL 已由安装器备份。
- [x] CI 单元测试、Chromium 页面检查与截图 artifact。
- [x] 验证：285 项通过（1 项原有跳过）；源码及已安装检查器均真实 Chromium 通过；端到端“阻断→验证→放行”通过；py_compile、shell/JSON、diff 检查通过。
- 未验证：GitHub 远端 CI 尚未运行；其他项目页面需在会话模式显式传 `--url`，不能只凭配置页通过。
