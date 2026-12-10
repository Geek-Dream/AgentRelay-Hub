"""Adaptive Voice 共享模式：Web、斜杠命令、自然语言与 Hook 读写同一配置。

模式与用户画像是不同概念。模式可以随用户明确要求立即切换；画像必须另行
取得明确同意才保存。本模块不推断年龄、性别、职业或性格，也不改写回答。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
from pathlib import Path
from typing import Any, Mapping

try:
    from . import config_manager
except ImportError:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    try:
        import config_manager
    except ImportError:
        config_manager = None

try:
    from . import profile_memory
except ImportError:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    try:
        import profile_memory
    except ImportError:
        # Mode switching is the core feature and must keep working when only
        # this file was copied; only the learn commands need the sibling.
        profile_memory = None


MODES = ("normal", "eli5", "expert", "adaptive")
DEFAULT_MODE = "normal"
LABELS = {
    "normal": "正常",
    "eli5": "5岁能懂",
    "expert": "专业",
    "adaptive": "个性化",
}
DESCRIPTIONS = {
    "normal": "保持正常回答，不额外调整表达风格。",
    "eli5": "用大白话解释，并给生活化例子；术语必须当场解释。",
    "expert": "保留准确专业术语和技术细节，面向专业人士或 Agent 沟通。",
    "adaptive": "读取用户明确同意保存的偏好，没有画像时先询问，不猜测。",
}
ALIASES = {
    "normal": "normal", "普通": "normal", "正常": "normal", "默认": "normal",
    "eli5": "eli5", "大白话": "eli5", "五岁": "eli5", "5岁": "eli5",
    "儿童": "eli5", "小孩": "eli5",
    "expert": "expert", "专业": "expert", "术语": "expert", "agent": "expert",
    "adaptive": "adaptive", "自定义": "adaptive", "个性化": "adaptive",
    "我的风格": "adaptive",
}
SLASH_PATTERN = re.compile(
    r"^/(?:adaptive-voice|voice)(?:\s+(show|clear|reset|pending|learn|help|[a-zA-Z]+|[^\s]+))?\s*$",
    re.I,
)
INSTRUCTIONS = {
    "eli5": (
        "先给一句话结论，再用生活化比喻和具体例子解释。句子短，一句话只讲一件事；"
        "专业术语必须立即用大白话解释。不省略关键事实、风险或可执行建议。"
    ),
    "expert": (
        "保留准确专业术语、技术细节和可验证依据，高信息密度，不解释基础概念。"
        "Agent 之间可以协商符号简写表，但双方明确确认前不得使用；符号只能替代"
        "重复名词，不能替代完整结论；对方不理解时立即展开全称。"
    ),
    "adaptive": (
        "读取 Adaptive Voice 当前画像：先看用户/调用方显式指定 agent-id 的 "
        "profiles/agents/<agent-id>.md，再看 profiles/default.md；按画像表达偏好回答。"
        "没有画像时询问一次是否建立；画像未说明的维度按正常回答处理。"
        "不要从年龄、性别、职业推断性格或能力。保存或修改画像必须取得明确同意。"
    ),
}


def normalize_mode(
    value: object, *, default: str = DEFAULT_MODE, strict: bool = False,
) -> str:
    """Return a supported mode; strict rejects invalid explicit settings."""
    if value is None:
        return default
    text = str(value).strip().lower()
    if text not in MODES:
        if strict:
            raise ValueError(f"模式必须是：{', '.join(MODES)}")
        return default
    return text


def normalize_config(value: Mapping[str, Any] | None) -> dict[str, str]:
    """Only expose the shared mode, never user profile or other private fields."""
    source = value if isinstance(value, Mapping) else {}
    return {"mode": normalize_mode(source.get("mode"))}


def _standalone_path(home: Path | None = None) -> Path:
    root = home or Path(
        os.environ.get("ADAPTIVE_VOICE_HOME", str(Path(__file__).resolve().parent))
    ).expanduser()
    return root / "voice_mode.json"


def _standalone_read(home: Path | None = None) -> str:
    try:
        value = json.loads(_standalone_path(home).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return DEFAULT_MODE
    except (OSError, ValueError):
        return DEFAULT_MODE
    if not isinstance(value, Mapping):
        return DEFAULT_MODE
    return normalize_mode(value.get("mode"))


def _standalone_write(mode: str, home: Path | None = None) -> dict[str, str]:
    path = _standalone_path(home)
    # This Skill stays runnable on its own, so the atomic write lives here
    # instead of importing the shared helper.
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent),
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump({"mode": mode}, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()
    return {"mode": _standalone_read(home)}


def _strict_shared_config(home: Path | None = None) -> dict[str, Any]:
    """Do not turn load_config's unreadable-file fallback into a destructive save."""
    if config_manager is None:
        raise ValueError("AgentRelay 配置模块不可用")
    path = config_manager.config_path(home)
    if not path.exists():
        return config_manager.default_config()
    try:
        cipher = config_manager._fernet(home)
        if cipher is None:
            raise ValueError("缺少配置解密密钥")
        value = json.loads(cipher.decrypt(path.read_bytes()).decode("utf-8"))
    except Exception as exc:
        if isinstance(exc, (
            OSError, ValueError, TypeError,
            config_manager.InvalidToken, json.JSONDecodeError,
        )):
            raise ValueError("无法读取现有配置；输出风格未修改，原配置保持不变") from exc
        raise
    if not isinstance(value, dict):
        raise ValueError("现有配置格式无效；输出风格未修改，原配置保持不变")
    return config_manager.load_config(home)


def current_mode(home: Path | None = None) -> str:
    """Read shared AgentRelay config when present, otherwise the standalone file."""
    if config_manager is None:
        return _standalone_read(home)
    return normalize_mode((config_manager.load_config(home).get("voice") or {}).get("mode"))


def set_mode(mode: str, home: Path | None = None) -> dict[str, str]:
    """Persist an explicit mode and return the value read back from disk."""
    mode = normalize_mode(mode, strict=True)
    if config_manager is None:
        return _standalone_write(mode, home)
    config = _strict_shared_config(home)
    config["voice"] = {"mode": mode}
    config_manager.save_config(config, home)
    return normalize_config(config_manager.load_config(home).get("voice"))


def status(home: Path | None = None) -> str:
    mode = current_mode(home)
    lines = [f"当前输出风格：{mode}（{LABELS[mode]}）", DESCRIPTIONS[mode], "", "可选模式："]
    lines.extend(f"- {name}：{DESCRIPTIONS[name]}" for name in MODES)
    lines.extend([
        "",
        "切换：/adaptive-voice normal|eli5|expert|adaptive",
        "也可以在对话中直接说“用大白话并举例”、“专业点”、“恢复正常输出”。",
        "个性化画像只在明确同意后保存，与当前模式切换是两件不同的事。",
    ])
    return "\n".join(lines)


def profile_root(home: Path | None = None) -> Path:
    """Return the profiles directory that belongs to *this* skill copy.

    A standalone user clones the repo, copies it into a skills folder and runs
    it with no AgentRelay present. Resolving through ``CODEX_HOME`` first would
    read another install's profile — a privacy leak, and the skill's own
    ``profiles/`` would be ignored. The skill directory therefore wins; an
    explicit ``ADAPTIVE_VOICE_HOME`` lets multiple hosts share one profile.
    """
    if home is not None:
        expanded = Path(home).expanduser()
        # ``home`` is either the skill root itself or a host home containing it.
        if (expanded / "profiles").is_dir() or (expanded / "scripts").is_dir():
            return expanded / "profiles"
        return expanded / "skills" / "adaptive-voice" / "profiles"
    env_home = os.environ.get("ADAPTIVE_VOICE_HOME", "").strip()
    if env_home:
        return Path(env_home).expanduser() / "profiles"
    skill_root = Path(__file__).resolve().parent.parent
    if (skill_root / "profiles").is_dir():
        return skill_root / "profiles"
    codex_home = Path(os.environ.get("CODEX_HOME", str(Path.home() / ".codex")))
    return codex_home.expanduser() / "skills" / "adaptive-voice" / "profiles"


BLANK_PROFILE_MARKERS = ("当前没有记录用户画像", "空白模板")


def _saved_profile_text(path: Path) -> str:
    """Return only a real saved profile; blank templates count as no profile."""
    try:
        if path.is_symlink():
            text = path.read_bytes().decode("utf-8")
        else:
            text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""
    if any(marker in text for marker in BLANK_PROFILE_MARKERS):
        return ""
    # Require an actual field heading so a stray note is not read as a profile.
    if not re.search(r"^##\s+\S", text, re.M):
        return ""
    return text.strip()


def profile_text(home: Path | None = None, agent_id: str = "") -> str:
    """Read the saved profile the Hook injects; empty when nothing is saved.

    Order matches the Skill: an explicit per-Agent override wins, the default
    profile fills in only when no override exists.
    """
    root = profile_root(home)
    candidates = []
    if agent_id:
        candidates.append(root / "agents" / f"{agent_id}.md")
    candidates.append(root / "default.md")
    for path in candidates:
        text = _saved_profile_text(path)
        if text:
            return text
    return ""


def instruction(
    mode: str, home: Path | None = None, agent_id: str = "",
) -> str:
    """Compact text injected into the next model turn; normal adds no noise."""
    normalized = normalize_mode(mode)
    if normalized == "normal":
        return ""
    profile = profile_text(home, agent_id) if normalized == "adaptive" else ""
    if profile:
        return (
            f"[Adaptive Voice · {normalized}]\n"
            "必须严格遵守以下用户明确同意保存的表达画像。回复前逐条核对并执行，尤其是表达风格与禁止项：\n"
            f"{profile}\n"
            "强制表达约束：\n"
            "1. 不废话、不客套寒暄、不铺无关过程，直接切中要点；\n"
            "2. 不夸张、不吹捧、不编造未验证结论，用词克制精准；\n"
            "3. 画像中的禁止项属于硬约束，严禁触发；\n"
            "4. 只约束表达方式，不改变事实、技术判断或安全审批；用户本条消息的明确要求优先。"
        )
    return (
        f"[Adaptive Voice · {normalized}]\n"
        f"当前输出风格是{LABELS[normalized]}：{INSTRUCTIONS[normalized]}\n"
        "只改变表达，不改变事实、结论、技术判断或安全审批；用户本条消息的明确要求优先。"
    )


# ---------------------------------------------------------------------------
# Profile evolution: agents record signals, the user decides what is saved.
# ---------------------------------------------------------------------------
def _cli_invocation() -> str:
    """Return an executable command prefix pointing to this voice_mode.py."""
    script_path = Path(__file__).resolve()
    python_path = Path(sys.executable).resolve() if sys.executable else Path("python3")
    return f'"{python_path}" "{script_path}"'


def _build_learn_hint() -> str:
    cli = _cli_invocation()
    return (
        "[Adaptive Voice · 画像进化]\n"
        "本轮若出现重复偏好/明确纠正，仅记候选不改画像："
        f'{cli} learn note --field 字段 --proposed "简短偏好" --evidence "用户原话"\n'
        "禁记密码/token/密钥，不臆测性格能力；仅用户明确同意后执行 "
        f"{cli} learn accept <id>。"
    )


LEARN_HINT = _build_learn_hint()

PROFILE_HEADER = "# 用户明确同意保存的表达画像"
PROFILE_INTRO = "本画像不用于推断能力、性格或敏感属性；只使用下面明确填写的内容。"


def learn_hint(
    mode: str = "", home: Path | None = None, *, include_pending: bool = True,
) -> str:
    """Compact per-turn judging instruction plus ready-to-confirm candidates."""
    effective = normalize_mode(mode) if mode else current_mode(home)
    if effective != "adaptive":
        return ""
    parts = [_build_learn_hint()]
    if include_pending and profile_memory is not None:
        try:
            ready = pending_candidates(home)
        except Exception:
            ready = []
        if ready:
            cli = _cli_invocation()
            lines = [
                f"[Adaptive Voice · 待确认画像候选（{len(ready)} 条已达阈值，请简短询问用户是否保存）]"
            ]
            for item in ready[:3]:
                lines.append(
                    f"- {item.get('id')} | {item.get('field')}：{item.get('proposed')} "
                    f"（出现 {item.get('occurrences')} 次）"
                )
            lines.append(f"用户同意再执行：{cli} learn accept <id>；拒绝执行：{cli} learn reject <id>")
            parts.append("\n".join(lines))
    return "\n\n".join(parts)


def target_profile_path(home: Path | None = None, agent_id: str = "") -> Path:
    root = profile_root(home)
    if agent_id:
        return root / "agents" / f"{agent_id}.md"
    return root / "default.md"


def _resolve_write_target(path: Path) -> Path:
    """Resolve symlinks before atomic replace so shared-profile links survive writes."""
    if path.is_symlink():
        try:
            return path.resolve()
        except OSError:
            return path
    return path


def _atomic_write_text(path: Path, text: str) -> None:
    target = _resolve_write_target(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent),
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, target)
    finally:
        if temporary.exists():
            temporary.unlink()


def _profile_backup_path(path: Path) -> Path:
    target = _resolve_write_target(path)
    return target.with_name(f".{target.name}.last-backup")


def backup_profile(path: Path) -> Path | None:
    """Save one-step undo snapshot before modifying an existing profile file."""
    target = _resolve_write_target(path)
    if not target.is_file():
        return None
    try:
        content = target.read_text(encoding="utf-8")
    except OSError:
        return None
    backup = _profile_backup_path(target)
    _atomic_write_text(backup, content)
    return backup


def restore_profile(home: Path | None = None, agent_id: str = "") -> dict[str, Any]:
    """Restore the most recent one-step profile backup."""
    path = target_profile_path(home, agent_id)
    target = _resolve_write_target(path)
    backup = _profile_backup_path(target)
    if not backup.is_file():
        raise ValueError("没有可撤销的上一次画像备份")
    previous = backup.read_text(encoding="utf-8")
    _atomic_write_text(target, previous)
    return {"restored": True, "path": str(target), "profile": previous}


def _fresh_profile_text() -> str:
    return f"{PROFILE_HEADER}\n\n{PROFILE_INTRO}\n"


def upsert_profile_field(text: str, field: str, value: str) -> str:
    """Write one field into a profile without disturbing the rest.

    Supports both shapes in use: ``## 字段`` sections and ``- key: value``
    lines. A blank template is replaced by a real profile header first, since
    the template markers would otherwise keep the saved profile unreadable.
    """
    body = str(text or "")
    if not body.strip() or any(marker in body for marker in BLANK_PROFILE_MARKERS):
        body = _fresh_profile_text()
    lines = body.splitlines()
    heading = re.compile(r"^##\s+(.+?)\s*$")
    heads: list[tuple[int, str]] = []
    for index, line in enumerate(lines):
        match = heading.match(line)
        if match:
            heads.append((index, match.group(1).strip()))

    for index, name in heads:
        if name != field:
            continue
        end = len(lines)
        for later, _ in heads:
            if later > index:
                end = later
                break
        merged = lines[:index] + [lines[index], value, ""] + lines[end:]
        return "\n".join(merged).rstrip() + "\n"

    bullet = re.compile(r"^-\s*([\w-]+)\s*:\s*(.*)$")
    for index, line in enumerate(lines):
        match = bullet.match(line)
        if match and match.group(1) == field:
            lines[index] = f"- {field}: {value}"
            return "\n".join(lines).rstrip() + "\n"

    return f"{body.rstrip()}\n\n## {field}\n{value}\n"


def _require_profile_memory():
    if profile_memory is None:
        raise ValueError(
            "画像进化需要 profile_memory.py；请把整个 skill 目录一起复制，"
            "不要只复制 voice_mode.py"
        )
    return profile_memory


def note_candidate(
    field: str, proposed: str, evidence: str, *,
    source: str = "correction", confidence: float = 0.6,
    reason: str = "", home: Path | None = None,
) -> dict[str, Any]:
    return _require_profile_memory().note(
        profile_root(home), field=field, proposed=proposed, evidence=evidence,
        source=source, confidence=confidence, reason=reason,
    )


def pending_candidates(
    home: Path | None = None,
    *,
    min_occurrences: int | None = None,
    min_confidence: float | None = None,
) -> list[dict[str, Any]]:
    memory = _require_profile_memory()
    return memory.pending(
        profile_root(home),
        min_occurrences=(memory.DEFAULT_MIN_OCCURRENCES
                         if min_occurrences is None else min_occurrences),
        min_confidence=(memory.DEFAULT_MIN_CONFIDENCE
                        if min_confidence is None else min_confidence),
    )


def accept_candidate(
    candidate_id: str, home: Path | None = None, agent_id: str = "",
    *, dry_run: bool = False,
) -> dict[str, Any]:
    """Write one accepted candidate into the profile, then mark it accepted."""
    memory = _require_profile_memory()
    root = profile_root(home)
    record = memory.find(root, candidate_id)
    if record is None or record.get("_damaged"):
        raise memory.CandidateError(f"找不到候选：{candidate_id}")
    if record.get("status") != "pending":
        raise memory.CandidateError(f"该候选已处理过（{record.get('status')}）")

    path = target_profile_path(home, agent_id)
    try:
        existing = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        existing = ""
    updated = upsert_profile_field(existing, str(record["field"]), str(record["proposed"]))
    if dry_run:
        return {"written": False, "path": str(path), "preview": updated, "candidate": record}
    backup_profile(path)
    _atomic_write_text(path, updated)
    decided = memory.accept(root, candidate_id)
    return {"written": True, "path": str(path), "candidate": decided}


def reject_candidate(
    candidate_id: str, home: Path | None = None, reason: str = "",
) -> dict[str, Any]:
    return _require_profile_memory().reject(profile_root(home), candidate_id, reason)


def format_pending(records: list[dict[str, Any]]) -> str:
    if not records:
        return "目前没有达到采纳阈值的画像候选。"
    lines = ["待确认的画像候选（重复越多、置信越高越靠前）："]
    for record in records:
        lines.append("")
        lines.append(
            f"- {record.get('id')} · {record.get('field')} · "
            f"出现 {record.get('occurrences')} 次 · 置信 {record.get('confidence')}"
        )
        lines.append(f"  建议：{record.get('proposed')}")
        evidence = record.get("evidence") or []
        if evidence:
            lines.append("  依据：")
            lines.extend(f"  - 「{item}」" for item in evidence)
        lines.append(f"  采纳：voice_mode.py learn accept {record.get('id')}")
        lines.append(f"  拒绝：voice_mode.py learn reject {record.get('id')}")
    lines.append("")
    lines.append("采纳会把该字段写进画像文件；拒绝只归档，不改画像。")
    return "\n".join(lines)


def parse_command(prompt: object) -> dict[str, str] | None:
    """Parse only explicit slash commands and clear natural-language mode requests."""
    text = str(prompt or "").strip()
    match = SLASH_PATTERN.fullmatch(text)
    if match:
        argument = (match.group(1) or "show").lower()
        if argument in {"show", "help"}:
            return {"action": "show", "mode": ""}
        if argument in {"clear", "reset"}:
            return {"action": "clear", "mode": DEFAULT_MODE}
        if argument == "pending":
            return {"action": "pending", "mode": ""}
        if argument == "learn":
            return {"action": "learn", "mode": ""}
        mode = ALIASES.get(argument)
        if mode is None:
            raise ValueError("可用模式：normal、eli5、expert、adaptive；查看：/adaptive-voice")
        return {"action": "set", "mode": mode}
    # A style keyword in a writing task (e.g. “写一个专业术语文档”) is not
    # a persistent setting change. Require an explicit directive or mode phrase.
    if any(mark in text for mark in ("?", "？", "\n")) or len(text) > 100:
        return None
    # A request to produce a document/message in a certain style is a task,
    # not an instruction to persist a new default. A pure directive can add
    # examples; a noun phrase describing the deliverable cannot be swallowed.
    content_request = re.search(r"(?:专业术语|大白话|正常输出|个性化)\s*写", text)
    negated_switch = re.search(
        r"^\s*(?:不要|别|无需|不用)|"
        r"(?:不要|别|无需|不用)\s*(?:再)?(?:切换|切到|切成|换|改|设|开启|打开)\s*(?:输出|回复|回答)?(?:模式|风格|方式)?",
        text,
        re.I,
    )
    if (
        content_request
        or negated_switch
        or re.search(r"(?:写|生成|整理|翻译|创作)\s*(?:一|个|份|篇|段|下|一下|文案|文档)", text)
    ):
        return None
    directive = r"(?:请|以后|默认|全局)?(?:直接)?(?:用|换成|切成|切到|切换成|切换到|改为|改成|设为|设置为|开启|打开|恢复)(?:为|到|成|一下)?\s*"
    prefix = r"(?:adaptive[- ]voice\s*)?(?:(?:输出|回复|回答)\s*)?(?:(?:模式|风格|方式)\s*)?"
    choices = {
        "eli5": r"(?:大白话|说人话|5岁(?:小孩)?(?:能懂|能听懂)?|五岁(?:小孩)?(?:能懂|能听懂)?)",
        "expert": r"(?:专业|技术术语|expert)",
        "normal": r"(?:正常输出|普通输出|正常|普通|默认风格|normal)",
        "adaptive": r"(?:个性化|自定义风格|自适应风格|我的风格|adaptive)",
    }
    for mode, choice in choices.items():
        found = re.search(directive + prefix + choice + r"(?:\s*(?:模式|风格|方式))?", text, re.I)
        if found:
            before = text[:found.start()]
            if re.search(r"(?:不要|别|无需|不用)\s*$", before):
                continue
            return {"action": "set", "mode": mode}
    if re.fullmatch(r"专业点(?:\s*[,，]\s*用术语给\s*agent\s*看)?", text, re.I):
        return {"action": "set", "mode": "expert"}
    return None


def apply_command(request: Mapping[str, str], home: Path | None = None) -> dict[str, Any]:
    """Apply an explicit user request. Never treats a mode switch as profile consent."""
    action = request.get("action")
    if action == "set":
        saved = set_mode(str(request["mode"]), home)
        mode = saved["mode"]
        return {
            "persisted": True, "mode": mode,
            "message": f"[Adaptive Voice] 输出风格已经保存为 {mode}（{LABELS[mode]}），后续对话生效。\n{DESCRIPTIONS[mode]}",
        }
    if action == "clear":
        set_mode(DEFAULT_MODE, home)
        return {"persisted": True, "mode": DEFAULT_MODE, "message": "[Adaptive Voice] 已恢复正常输出。"}
    if action == "learn":
        return {
            "persisted": False, "mode": current_mode(home),
            "message": (
                "[Adaptive Voice] 画像进化按信号累积，不会因为切换模式就保存个人信息。\n"
                f"{LEARN_HINT}"
            ),
        }
    if action == "pending":
        return {
            "persisted": False, "mode": current_mode(home),
            "message": format_pending(pending_candidates(home)),
        }
    return {"persisted": False, "mode": current_mode(home), "message": status(home)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Adaptive Voice 输出风格切换")
    parser.add_argument(
        "action", choices=("show", "set", "clear", "learn", "pending"),
        help="show/set/clear 管理模式；learn 管理画像候选；pending 列出待确认候选",
    )
    # Positional arguments after the action are interpreted per action, so
    # ``set eli5`` and ``learn accept <id>`` cannot steal each other's words.
    parser.add_argument("rest", nargs="*", help=argparse.SUPPRESS)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--field", default="", help="learn note：画像字段名")
    parser.add_argument("--proposed", default="", help="learn note：提炼后的候选内容")
    parser.add_argument("--evidence", default="", help="learn note：用户原话证据")
    parser.add_argument("--source", default="correction",
                        choices=profile_memory.SOURCE_KINDS if profile_memory else None,
                        help="learn note：信号类型")
    parser.add_argument("--confidence", type=float, default=0.6, help="learn note：置信度 0-1")
    parser.add_argument("--reason", default="", help="learn note/reject：原因说明")
    parser.add_argument("--agent-id", default="", help="画像写入哪个 Agent 专属文件")
    parser.add_argument("--home", default="", help="画像根目录（默认本 skill；测试或另一份安装时指定）")
    parser.add_argument("--min-occurrences", type=int, default=None,
                        help="pending：最少出现次数")
    parser.add_argument("--min-confidence", type=float, default=None,
                        help="pending：最低置信度")
    parser.add_argument("--dry-run", action="store_true", help="learn accept：只预览不写入")
    args = parser.parse_args(argv)
    rest = list(args.rest or [])
    if args.action == "set":
        if not rest:
            parser.error("set 需要指定模式")
        if len(rest) > 1 or rest[0] not in MODES:
            parser.error(f"模式必须是：{', '.join(MODES)}")
        mode = rest[0]
    elif args.action in {"show", "clear", "pending"} and rest:
        parser.error(f"{args.action} 不接受额外参数")
    else:
        mode = ""
    if args.action == "learn":
        return _run_learn(args, parser, rest)
    home = Path(args.home).expanduser() if args.home else None
    if args.action == "pending":
        records = pending_candidates(
            home,
            min_occurrences=args.min_occurrences,
            min_confidence=args.min_confidence,
        )
        result = {
            "persisted": False, "candidates": records,
            "message": format_pending(records),
        }
        return _print_result(result, args.json)
    request = {"action": args.action, "mode": mode}
    result = apply_command(request, home=home)
    return _print_result(result, args.json)


def _print_result(result: Mapping[str, Any], as_json: bool) -> int:
    if as_json:
        print(json.dumps(result, ensure_ascii=False))
    else:
        print(result["message"])
    return 0


LEARN_ACTIONS = ("note", "pending", "accept", "reject", "show", "clear", "undo")


class CandidateError(ValueError):
    """Kept here as well so the CLI can report learn failures without the sibling."""


def _run_learn(
    args: argparse.Namespace, parser: argparse.ArgumentParser, rest: list[str],
) -> int:
    sub = (rest[0] if rest else "").strip()
    if sub not in LEARN_ACTIONS:
        parser.error(f"learn 需要子命令：{', '.join(LEARN_ACTIONS)}")
    candidate_id = rest[1] if len(rest) > 1 else ""
    if len(rest) > 2:
        parser.error("learn 子命令最多接受一个候选 id")
    if profile_memory is None:
        message = ("[Adaptive Voice] 画像进化不可用：缺少 profile_memory.py。"
                   "请复制整个 skill 目录，不要只复制 voice_mode.py。")
        _print_result({"persisted": False, "error": message, "message": message}, args.json)
        return 2
    # Every learn command takes the same optional home, mirroring the library
    # API, so a caller can point at a different skill copy or a test sandbox.
    home = Path(args.home).expanduser() if args.home else None
    try:
        if sub == "note":
            if not (args.field and args.proposed and args.evidence):
                parser.error("learn note 需要 --field、--proposed 和 --evidence（用户原话证据）")
            record = note_candidate(
                args.field, args.proposed, args.evidence,
                source=args.source, confidence=args.confidence, reason=args.reason,
                home=home,
            )
            result = {
                "persisted": False, "candidate": record,
                "message": (
                    f"[Adaptive Voice] 已记录候选 {record['id']}（{record['field']}，"
                    f"出现 {record['occurrences']} 次）。画像尚未修改；"
                    f"达到阈值后请用户确认，再执行 learn accept {record['id']}。"
                ),
            }
        elif sub == "pending":
            records = pending_candidates(
                home, min_occurrences=args.min_occurrences,
                min_confidence=args.min_confidence,
            )
            result = {"persisted": False, "candidates": records, "message": format_pending(records)}
        elif sub == "accept":
            if not candidate_id:
                parser.error("learn accept 需要候选 id")
            outcome = accept_candidate(
                candidate_id, home=home, agent_id=args.agent_id, dry_run=args.dry_run,
            )
            if outcome["written"]:
                message = (
                    f"[Adaptive Voice] 候选 {candidate_id} 已写入画像：{outcome['path']}\n"
                    f"{outcome['candidate']['field']}：{outcome['candidate']['proposed']}"
                )
            else:
                message = (
                    f"[Adaptive Voice] 预览（未写入）：{outcome['path']}\n{outcome['preview']}"
                )
            result = {
                "persisted": bool(outcome["written"]), "path": outcome["path"],
                "message": message,
            }
            if not outcome["written"]:
                result["preview"] = outcome["preview"]
        elif sub == "reject":
            if not candidate_id:
                parser.error("learn reject 需要候选 id")
            record = reject_candidate(candidate_id, home=home, reason=args.reason)
            result = {
                "persisted": False, "candidate": record,
                "message": f"[Adaptive Voice] 候选 {candidate_id} 已拒绝，画像未修改。",
            }
        elif sub == "show":
            shown = profile_text(home, agent_id=args.agent_id)
            result = {
                "persisted": False, "profile": shown,
                "message": shown or "当前没有已保存的画像。",
            }
        elif sub == "undo":
            restored = restore_profile(home, agent_id=args.agent_id)
            result = {
                "persisted": True, "path": restored["path"],
                "message": f"[Adaptive Voice] 已撤销上一次画像修改：{restored['path']}",
            }
        else:  # clear
            if not candidate_id:
                parser.error("learn clear 需要候选 id")
            record = _require_profile_memory().clear(profile_root(home), candidate_id)
            result = {
                "persisted": False, "candidate": record,
                "message": f"[Adaptive Voice] 候选 {candidate_id} 已清除（已归档），画像未修改。",
            }
    except (CandidateError, ValueError) as exc:
        _print_result({"persisted": False, "error": str(exc),
                       "message": f"[Adaptive Voice] {exc}"}, args.json)
        return 2
    return _print_result(result, args.json)


if __name__ == "__main__":
    raise SystemExit(main())
