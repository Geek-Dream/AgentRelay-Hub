---
name: adaptive-voice
description: "切换 Agent 的输出风格：normal、eli5、expert、adaptive。用户要求大白话、5岁能懂、专业术语、个性化表达，或使用 /adaptive-voice、@adaptive-voice、$adaptive-voice、查询或设置当前风格时使用。"
---

# Adaptive Voice

让 Agent 的**表达方式**可切换、可回读。风格只改变表达，不改变事实、结论、技术判断、安全审批或用户本条消息的明确要求。

## 独立使用（不需要 AgentRelay）

单独下载整个目录后，可直接运行内置跨平台安装脚本（支持 macOS / Linux / Windows，自动保护已有画像不被覆盖，并可选挂载独立轻量 Hook）：

```bash
python3 /path/to/adaptive-voice/install.py --targets codex,claude,antigravity --shared-home ~/.adaptive-voice --verify
```

也可以手动复制到宿主的 skills 目录（不要只复制 `SKILL.md`），直接调用 CLI：

```bash
python /path/to/adaptive-voice/scripts/voice_mode.py show
python /path/to/adaptive-voice/scripts/voice_mode.py set eli5
python /path/to/adaptive-voice/scripts/voice_mode.py set expert
python /path/to/adaptive-voice/scripts/voice_mode.py clear
python /path/to/adaptive-voice/scripts/voice_mode.py learn undo
```

独立模式保存在 `scripts/voice_mode.json`；设置 `ADAPTIVE_VOICE_HOME` 或 `--shared-home` 可让多个宿主共享同一份模式和画像。若同宿主已安装 AgentRelay，独立 Hook 会自动让位避免重复注入。

宿主支持命令文件时，将 `commands/adaptive-voice.md` 安装到对应命令目录：

- Claude：`~/.claude/commands/adaptive-voice.md`，输入 `/adaptive-voice eli5`；也可明确 `@adaptive-voice` 调用本 skill。
- Codex：`~/.codex/prompts/adaptive-voice.md`，输入 `/adaptive-voice eli5`；也可明确 `$adaptive-voice` 调用本 skill。
- Pi：把本 skill 放到 `~/.pi/agent/skills/adaptive-voice`，用宿主支持的 skill 调用方式，或直接告诉 Agent 设置风格。

也可以直接说“用大白话并举例”“专业点”“恢复正常输出”。只有明确切换时才修改持久模式；普通写作任务不改设置。

## 与 AgentRelay 一起使用

AgentRelay 的安装清单默认勾选本 skill，可以取消。取消时不安装本 skill，不影响其他能力。install 向导和本地 Web 的「输出风格」都能设置模式。

接入后优先使用 AgentRelay 的共享 `voice.mode`，不再读写独立 JSON。以下入口使用同一份配置：

1. install 向导或 install Web →「输出风格」。
2. 对话中明确切换风格。
3. `/adaptive-voice` 及子命令。
4. 调用本 skill 或 AgentRelay 的共享 CLI。

```bash
python "$CODEX_HOME/skills/agent-relay/scripts/voice_mode.py" show
python "$CODEX_HOME/skills/agent-relay/scripts/voice_mode.py" set eli5
python "$CODEX_HOME/skills/agent-relay/scripts/voice_mode.py" clear
```

`CODEX_HOME` 未设置时使用 `~/.codex`。保存后应从真实配置回读并显示 `normal / eli5 / expert / adaptive`。Hook 在后续对话注入简短模式说明；宿主可能需要重启或重新加载。

| 命令 | 行为 |
|---|---|
| `/adaptive-voice` | 显示当前模式及四种模式说明 |
| `/adaptive-voice normal` | 恢复正常输出 |
| `/adaptive-voice eli5` | 大白话、短句、具体例子，术语当场解释 |
| `/adaptive-voice expert` | 准确术语、技术细节、可验证依据 |
| `/adaptive-voice adaptive` | 按已明确同意保存的画像适应表达 |
| `/adaptive-voice clear` / `reset` | 同 normal |
| `/adaptive-voice learn` | 说明画像进化规则；只记录候选，不直接改画像 |
| `/adaptive-voice pending` | 列出达到阈值的画像候选和采纳/拒绝命令 |

## 画像进化（候选池）

`adaptive` 模式下，Agent 每轮对话判断一次本轮是否出现值得长期记住的信号。信号只记成**候选**，不进画像；画像只在用户明确同意后由 `accept` 写入。

```bash
python /path/to/adaptive-voice/scripts/voice_mode.py learn note \
  --field 表达风格 --proposed "先给结论再说细节" \
  --evidence "先给结论" --source wording
python /path/to/adaptive-voice/scripts/voice_mode.py learn pending
python /path/to/adaptive-voice/scripts/voice_mode.py learn accept <id> [--dry-run] [--agent-id xxx]
python /path/to/adaptive-voice/scripts/voice_mode.py learn reject <id> [--reason "不要记"]
python /path/to/adaptive-voice/scripts/voice_mode.py learn clear <id>
```

- `--evidence` 必填，必须是用户真实说过或发过的原话，不能是推断。
- 同一 `--field`+`--proposed` 重复出现只累加次数并提高置信度，不产生重复候选。
- 默认出现 ≥3 次且置信度 ≥0.6 才在 `pending` 中展示（`--min-occurrences` / `--min-confidence` 可调）。
- 候选存于 `profiles/.candidates.jsonl`，已决候选归档到 `profiles/.candidates-archive.jsonl`，画像文件只在 `accept` 时改动。
- `--home` 可指定另一份 skill 画像目录（测试或分离安装时用）。
- 全部为标准库实现，不需要 AgentRelay；AgentRelay 侧的 Web 面板只是可选界面。
- 不记录密码、token、密钥；不从年龄、性别、职业推断能力或性格。

## 四种模式

| 模式 | 应该怎么做 |
|---|---|
| `normal` | 不额外修改风格，保持 Agent 正常回答 |
| `eli5` | 先结论，再用大白话和生活例子详细解释；术语立即翻译 |
| `expert` | 术语准确、信息密度高，给出技术细节和证据，不解释基础概念 |
| `adaptive` | 严格按画像明确记录的表达偏好与禁止项回答（不废话、不夸张、表达精准）；未记录维度按 normal，不猜测性格或能力 |

详细示例见 `references/modes.md`。expert 的 Agent 符号协商见 `references/agent-protocol.md`：双方明确确认前不得使用，短码不能代替完整结论，对方不懂就展开全称。

## 画像不是模式开关

`/adaptive-voice learn`、切换到 adaptive、或一次性的“这次短一点”，**都不是保存画像的同意**。

只有用户明确提供内容，并同意写入位置后，才可写：

1. `profiles/agents/<agent-id>.md`：调用方或用户明确指定的 Agent 专属覆盖。
2. `profiles/default.md`：没有专属画像时的默认画像。

没有画像时只询问一次是否建立，不反复追问。画像只记录明确提供的表达偏好；年龄、性别、工作等个人信息仅在用户主动提供且同意保存时记录，**不得据此推断能力或性格**。具体流程见 `references/profile-memory.md`。

## 边界

- 不把“写一个专业术语文档”“为什么不能用大白话？”误判为持久切换。
- 不凭口吻猜测年龄、性别、职业、性格或技术水平。
- 不保存密码、token、密钥或其他认证信息。
- 不因风格切换批准文件写入、危险命令或外部操作。
- 升级时不得用空白模板覆盖已填写画像。
- 当前消息比持久模式更具体时，以当前消息为准，但不自动改写持久模式。
