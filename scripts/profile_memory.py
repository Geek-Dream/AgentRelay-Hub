"""Candidate pool for Adaptive Voice profile evolution.

Agents observe signals and write *candidates* here; only an explicit user
acceptance writes to the profile itself. This module is pure standard library
and never imports AgentRelay, so the skill keeps working when installed alone.

Storage layout, next to the profile it feeds::

    profiles/default.md                  the profile (user-approved content only)
    profiles/.candidates.jsonl           pending + rejected candidates
    profiles/.candidates-archive.jsonl   decided candidates, append-only

Each line is one JSON object. The pool is append-only in practice: an existing
candidate with the same field+proposed value gains an occurrence instead of
being duplicated, so repeated signals strengthen one entry.
"""
from __future__ import annotations

import difflib
import json
import os
import re
import tempfile
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping

try:
    import fcntl
except ImportError:  # pragma: no cover - Windows
    fcntl = None

try:
    import msvcrt
except ImportError:  # pragma: no cover - POSIX
    msvcrt = None

CANDIDATES_NAME = ".candidates.jsonl"
ARCHIVE_NAME = ".candidates-archive.jsonl"

# Signals an agent may report. Identity is deliberately its own category so a
# caller can refuse it wholesale without touching the others.
SOURCE_KINDS = (
    "correction",      # user told the agent to stop/redo something
    "repetition",      # same request three or more times
    "wording",         # how the user phrases their own requests
    "task_type",       # different needs per kind of work
    "preference",      # user stated a like or dislike
    "habit",           # rhythm, working hours, pace
    "identity",        # names, avatars, screenshots - opt-in only
)

DEFAULT_MIN_OCCURRENCES = 3
DEFAULT_MIN_CONFIDENCE = 0.6
MAX_EVIDENCE_PER_CANDIDATE = 8
EVIDENCE_MAX_CHARS = 200
SIMILARITY_MERGE_THRESHOLD = 0.72

FIELD_PATTERN = re.compile(r"^[A-Za-z一-鿿][\w一-鿿 -]{0,31}$")
SECRET_PATTERNS = (
    re.compile(r"\b(?:sk-[A-Za-z0-9_-]{12,}|gh[pousr]_[A-Za-z0-9]{16,}|AIza[0-9A-Za-z_-]{20,})\b"),
    re.compile(r"\b(?:Bearer\s+[A-Za-z0-9._-]{12,}|AKIA[0-9A-Z]{16})\b", re.I),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(
        r"(?:api[_-]?key|access[_-]?token|refresh[_-]?token|secret[_-]?key|password|passwd|cookie|密码|口令|密钥|私钥)"
        r"\s*[:=：是]\s*\S{3,}",
        re.I,
    ),
)
SECRET_FIELD_PATTERN = re.compile(r"(?:密码|口令|密钥|私钥|token|secret|password|cookie|apikey)", re.I)


class CandidateError(ValueError):
    """A candidate cannot be recorded or decided as requested."""


@contextmanager
def _pool_lock(profile_root: Path):
    """Cross-platform advisory file lock for .candidates.jsonl mutations."""
    root = Path(profile_root)
    root.mkdir(parents=True, exist_ok=True)
    lock_path = root / ".candidates.lock"
    with lock_path.open("a+", encoding="utf-8") as handle:
        locked = False
        try:
            if fcntl is not None:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
                locked = True
            elif msvcrt is not None:  # pragma: no cover - Windows
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
                locked = True
        except OSError:
            locked = False
        try:
            yield
        finally:
            if locked:
                try:
                    if fcntl is not None:
                        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
                    elif msvcrt is not None:  # pragma: no cover - Windows
                        handle.seek(0)
                        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
                except OSError:
                    pass


def _contains_secret(text: str) -> bool:
    sample = str(text or "")
    return any(pattern.search(sample) for pattern in SECRET_PATTERNS)


def _compact_similarity_text(text: str) -> str:
    return re.sub(r"[\s,，。！？!?.、;；:：\"'“”‘’()（）【】\[\]-]+", "", str(text or "").casefold())


def _is_similar_proposal(left: str, right: str) -> bool:
    if left == right:
        return True
    a = _compact_similarity_text(left)
    b = _compact_similarity_text(right)
    if not a or not b:
        return False
    if a == b:
        return True
    shorter, longer = (a, b) if len(a) <= len(b) else (b, a)
    if len(shorter) >= 4 and shorter in longer and len(shorter) / len(longer) >= 0.55:
        return True
    if len(a) < 2 or len(b) < 2:
        return False
    grams_a = {a[i:i + 2] for i in range(len(a) - 1)}
    grams_b = {b[i:i + 2] for i in range(len(b) - 1)}
    dice = (2.0 * len(grams_a & grams_b)) / (len(grams_a) + len(grams_b))
    if dice >= SIMILARITY_MERGE_THRESHOLD:
        return True
    if len(shorter) >= 4:
        return difflib.SequenceMatcher(None, a, b).ratio() >= SIMILARITY_MERGE_THRESHOLD
    return False


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def candidates_path(profile_root: Path) -> Path:
    return Path(profile_root) / CANDIDATES_NAME


def archive_path(profile_root: Path) -> Path:
    return Path(profile_root) / ARCHIVE_NAME


def _atomic_write_lines(path: Path, lines: Iterable[str]) -> None:
    """Write the whole file atomically; readers never see a half-written pool."""
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent),
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            for line in lines:
                handle.write(line if line.endswith("\n") else line + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def _append_line(path: Path, record: Mapping[str, Any]) -> None:
    """Append one record without rewriting the pool (concurrent-safe enough)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n"
    with path.open("a", encoding="utf-8") as handle:
        handle.write(line)
        handle.flush()
        os.fsync(handle.fileno())


def _read_records(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    records: list[dict[str, Any]] = []
    for number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not raw.strip():
            continue
        try:
            value = json.loads(raw)
        except json.JSONDecodeError:
            # A damaged line must not make the whole pool unreadable.
            records.append({"_damaged": True, "_line": number})
            continue
        if isinstance(value, dict):
            records.append(value)
    return records


def _normalize_field(field: str) -> str:
    text = str(field or "").strip()
    if not FIELD_PATTERN.match(text):
        raise CandidateError(
            "字段名只能是中文或字母开头的短名称，例如 称呼、表达风格、structure"
        )
    return text


def _normalize_proposed(proposed: str) -> str:
    text = str(proposed or "").strip()
    if not text:
        raise CandidateError("候选内容不能为空")
    if len(text) > 120:
        raise CandidateError("候选内容过长（上限 120 字），请提炼后再记录")
    return text


def note(
    profile_root: Path,
    *,
    field: str,
    proposed: str,
    evidence: str,
    source: str = "correction",
    confidence: float = 0.6,
    reason: str = "",
) -> dict[str, Any]:
    """Record one observed signal. Never touches the profile itself.

    ``evidence`` must be something the user actually said or sent; an empty
    value is refused so a guess cannot become a candidate.
    """
    field_text = _normalize_field(field)
    if SECRET_FIELD_PATTERN.search(field_text):
        raise CandidateError("禁止记录密码、token、密钥或认证信息相关字段")
    proposed_text = _normalize_proposed(proposed)
    evidence_text = str(evidence or "").strip()
    if not evidence_text:
        raise CandidateError("必须提供用户的真实原话作为证据，不能凭推断记录")
    if _contains_secret(proposed_text) or _contains_secret(evidence_text):
        raise CandidateError("检测到疑似密码、token 或密钥，已拒绝记录候选")
    evidence_text = evidence_text[:EVIDENCE_MAX_CHARS]
    kind = str(source or "").strip()
    if kind not in SOURCE_KINDS:
        raise CandidateError(f"未知信号类型：{kind}；可用：{', '.join(SOURCE_KINDS)}")
    try:
        weight = float(confidence)
    except (TypeError, ValueError) as exc:
        raise CandidateError("confidence 必须是 0 到 1 之间的数字") from exc
    if not 0.0 <= weight <= 1.0:
        raise CandidateError("confidence 必须在 0 到 1 之间")

    root = Path(profile_root)
    pending = candidates_path(root)
    with _pool_lock(root):
        existing = _find_pending(
            _read_records(pending), field_text, proposed_text,
        )
        if existing is not None:
            return _strengthen(pending, existing, evidence_text, weight)

        record = {
            "id": f"cand_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:4]}",
            "created_at": _now(),
            "field": field_text,
            "proposed": proposed_text,
            "source": kind,
            "confidence": round(weight, 2),
            "occurrences": 1,
            "evidence": [evidence_text],
            "reason": str(reason or "").strip()[:200],
            "status": "pending",
        }
        _append_line(pending, record)
        return record


def _find_pending(records: Iterable[Mapping[str, Any]], field: str, proposed: str):
    pending_same_field: list[Mapping[str, Any]] = []
    for record in records:
        if record.get("_damaged"):
            continue
        if record.get("status") != "pending":
            continue
        if record.get("field") != field:
            continue
        if record.get("proposed") == proposed:
            return record
        pending_same_field.append(record)
    for record in pending_same_field:
        if _is_similar_proposal(str(record.get("proposed") or ""), proposed):
            return record
    return None


def _strengthen(
    path: Path, record: Mapping[str, Any], evidence: str, confidence: float,
) -> dict[str, Any]:
    """Add an occurrence to an existing pending candidate."""
    updated = dict(record)
    evidence_list = list(updated.get("evidence") or [])
    if evidence not in evidence_list:
        evidence_list.append(evidence)
    updated["evidence"] = evidence_list[-MAX_EVIDENCE_PER_CANDIDATE:]
    updated["occurrences"] = int(updated.get("occurrences") or 1) + 1
    previous = float(updated.get("confidence") or 0.6)
    updated["confidence"] = round(min(1.0, max(previous, confidence) + 0.05), 2)
    updated["updated_at"] = _now()

    records = _read_records(path)
    for index, item in enumerate(records):
        if item.get("id") == updated.get("id"):
            records[index] = updated
            break
    _atomic_write_lines(
        path, (json.dumps(r, ensure_ascii=False, sort_keys=True) for r in records),
    )
    return updated


def pending(
    profile_root: Path,
    *,
    min_occurrences: int = DEFAULT_MIN_OCCURRENCES,
    min_confidence: float = DEFAULT_MIN_CONFIDENCE,
) -> list[dict[str, Any]]:
    """Candidates strong enough to show the user, newest signal first."""
    eligible = []
    for record in _read_records(candidates_path(Path(profile_root))):
        if record.get("_damaged") or record.get("status") != "pending":
            continue
        if int(record.get("occurrences") or 0) < min_occurrences:
            continue
        if float(record.get("confidence") or 0) < min_confidence:
            continue
        eligible.append(record)
    eligible.sort(key=lambda r: (r.get("occurrences", 0), r.get("created_at", "")), reverse=True)
    return eligible


def find(profile_root: Path, candidate_id: str) -> dict[str, Any] | None:
    for record in _read_records(candidates_path(Path(profile_root))):
        if record.get("id") == candidate_id:
            return record
    return None


def _decide(
    profile_root: Path, candidate_id: str, status: str, note: str = "",
) -> dict[str, Any]:
    root = Path(profile_root)
    path = candidates_path(root)
    with _pool_lock(root):
        records = _read_records(path)
        target = None
        for record in records:
            if record.get("id") == candidate_id and not record.get("_damaged"):
                target = record
                break
        if target is None:
            raise CandidateError(f"找不到候选：{candidate_id}")
        if target.get("status") != "pending":
            raise CandidateError(f"该候选已处理过（{target.get('status')}）")

        target["status"] = status
        target["decided_at"] = _now()
        if note:
            target["reject_reason"] = str(note)[:200]
        _atomic_write_lines(
            path, (json.dumps(r, ensure_ascii=False, sort_keys=True) for r in records),
        )
        _append_line(archive_path(root), target)
        return target


def accept(profile_root: Path, candidate_id: str) -> dict[str, Any]:
    """Mark accepted; the caller writes the profile field from the record."""
    return _decide(profile_root, candidate_id, "accepted")


def reject(profile_root: Path, candidate_id: str, reason: str = "") -> dict[str, Any]:
    # The reason must be on the record before archiving copies it.
    record = _decide(profile_root, candidate_id, "rejected", note=reason)
    return record


def clear(profile_root: Path, candidate_id: str) -> dict[str, Any]:
    """Drop a candidate without a reason: it is archived, not silently lost."""
    return _decide(profile_root, candidate_id, "cleared")