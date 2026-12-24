"""워크스페이스 Git 정보, Antigravity 트랜스크립트, 아티팩트, 수정 파일 수집기."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

from agy_relay.models import (
    ArtifactSummary,
    CollectedContext,
    FileSnippet,
    GitSnapshot,
    RelayConfig,
    TurnEntry,
)
from agy_relay.sanitizer import is_probably_binary, is_sensitive_path, redact_secrets

MAX_SINGLE_FILE_BYTES = 128 * 1024  # 128KB
MAX_SNIPPET_CHARS = 6000
MAX_ARTIFACT_CHARS = 5000
MAX_DIFF_CHARS = 12000


def _run_git(
    workspace: Path,
    args: list[str],
    timeout: int = 8,
    *,
    preserve_leading: bool = False,
) -> tuple[bool, str]:
    try:
        proc = subprocess.run(
            ["git", *args],
            cwd=str(workspace),
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        if proc.returncode != 0:
            return False, ""
        out = proc.stdout.rstrip("\r\n") if preserve_leading else proc.stdout.strip()
        return True, out
    except (OSError, subprocess.SubprocessError):
        return False, ""


def collect_git_snapshot(workspace: Path) -> tuple[GitSnapshot, int]:
    """워크스페이스의 Git 상태를 수집하고 시크릿을 마스킹합니다."""
    ok, is_inside = _run_git(workspace, ["rev-parse", "--is-inside-work-tree"])
    if not ok or is_inside != "true":
        return GitSnapshot(is_git_repo=False), 0

    _, branch = _run_git(workspace, ["rev-parse", "--abbrev-ref", "HEAD"])
    _, head_commit = _run_git(workspace, ["rev-parse", "--short", "HEAD"])
    _, log_out = _run_git(workspace, ["log", "-n", "5", "--oneline"])
    _, status_out = _run_git(workspace, ["status", "--short"], preserve_leading=True)
    _, diff_stat = _run_git(workspace, ["diff", "--stat"])
    _, staged_stat = _run_git(workspace, ["diff", "--cached", "--stat"])
    _, diff_raw = _run_git(workspace, ["diff", "--no-color"])
    _, staged_raw = _run_git(workspace, ["diff", "--cached", "--no-color"])

    combined_stat = "\n".join(part for part in [staged_stat, diff_stat] if part).strip()
    combined_diff = "\n".join(part for part in [staged_raw, diff_raw] if part).strip()
    if len(combined_diff) > MAX_DIFF_CHARS:
        combined_diff = combined_diff[:MAX_DIFF_CHARS] + "\n... (diff truncated)"

    redacted_diff = redact_secrets(combined_diff)
    recent_commits = [line for line in log_out.splitlines() if line.strip()]
    status_lines = [line for line in status_out.splitlines() if line.strip()]

    snapshot = GitSnapshot(
        is_git_repo=True,
        branch=branch or "HEAD",
        head_commit=head_commit,
        recent_commits=recent_commits,
        status_lines=status_lines,
        diff_stat=combined_stat,
        diff_text=redacted_diff.text,
    )
    return snapshot, redacted_diff.count


def _extract_text_from_value(value: Any) -> str:
    """다양한 JSONL 메시지 구조에서 사람이 읽을 텍스트를 안전하게 추출합니다."""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, list):
        chunks: list[str] = []
        for item in value:
            extracted = _extract_text_from_value(item)
            if extracted:
                chunks.append(extracted)
        return "\n".join(chunks).strip()
    if isinstance(value, dict):
        for key in ("text", "content", "message", "userMessage", "systemMessage", "output"):
            if key in value and value[key]:
                extracted = _extract_text_from_value(value[key])
                if extracted:
                    return extracted
        if "parts" in value:
            return _extract_text_from_value(value["parts"])
    return ""


def _parse_transcript_record(record: dict[str, Any]) -> TurnEntry | None:
    """Antigravity / 일반 JSONL 트랜스크립트 한 줄을 TurnEntry로 파싱합니다."""
    role = str(
        record.get("role")
        or record.get("author")
        or record.get("sender")
        or record.get("type")
        or ""
    ).strip().lower()

    timestamp = str(record.get("timestamp") or record.get("createdAt") or record.get("time") or "")

    # 도구 내부 대용량 출력이나 메타 이벤트는 노이즈 방지를 위해 축약
    if role in {"tool", "tool_result", "function", "tool_output", "generic"}:
        tool_name = str(record.get("name") or record.get("toolName") or role)
        raw = _extract_text_from_value(record)
        summary = " ".join(raw.split())[:180] if raw else "(completed)"
        return TurnEntry(role=f"tool:{tool_name}", text=summary, timestamp=timestamp)

    text = ""
    for key in ("text", "content", "message", "parts", "payload", "userMessage", "response"):
        if key in record and record[key]:
            text = _extract_text_from_value(record[key])
            if text:
                break

    if not text:
        return None

    normalized_role = role or "event"
    if "user" in normalized_role:
        normalized_role = "user"
    elif any(k in normalized_role for k in ("assistant", "model", "agent", "planner")):
        normalized_role = "assistant"

    if len(text) > 1600:
        text = text[:1600] + "\n... (turn truncated)"

    return TurnEntry(role=normalized_role, text=text, timestamp=timestamp)


def collect_transcript_turns(
    transcript_path: Path | None,
    max_turns: int = 12,
) -> tuple[list[TurnEntry], int]:
    """Antigravity transcript.jsonl에서 최근 대화 턴을 수집합니다."""
    if not transcript_path or not transcript_path.is_file():
        return [], 0

    entries: list[TurnEntry] = []
    redactions = 0

    try:
        lines = transcript_path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return [], 0

    # 파일이 매우 클 경우 끝부분 위주로 빠르게 파싱
    tail_lines = lines[-max(max_turns * 6, 80) :]
    for raw_line in tail_lines:
        raw_line = raw_line.strip()
        if not raw_line:
            continue
        try:
            obj = json.loads(raw_line)
        except json.JSONDecodeError:
            continue
        if not isinstance(obj, dict):
            continue
        parsed = _parse_transcript_record(obj)
        if parsed is None:
            continue
        red = redact_secrets(parsed.text)
        redactions += red.count
        entries.append(TurnEntry(role=parsed.role, text=red.text, timestamp=parsed.timestamp))

    return entries[-max_turns:], redactions


def collect_artifacts(artifact_dir: Path | None, max_artifacts: int = 5) -> tuple[list[ArtifactSummary], int]:
    """Antigravity 아티팩트 디렉토리의 최근 마크다운 문서를 수집합니다."""
    if not artifact_dir or not artifact_dir.is_dir():
        return [], 0

    md_files = sorted(
        (p for p in artifact_dir.glob("*.md") if p.is_file()),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )[:max_artifacts]

    summaries: list[ArtifactSummary] = []
    redactions = 0

    for md_path in md_files:
        try:
            raw = md_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if len(raw) > MAX_ARTIFACT_CHARS:
            raw = raw[:MAX_ARTIFACT_CHARS] + "\n... (artifact truncated)"
        red = redact_secrets(raw)
        redactions += red.count
        summaries.append(
            ArtifactSummary(
                name=md_path.name,
                relative_path=md_path.name,
                content=red.text,
            )
        )

    return summaries, redactions


def _extract_changed_files_from_status(status_lines: list[str]) -> list[tuple[str, str]]:
    """`git status --short` 결과에서 (상태코드, 상대경로) 목록을 추출합니다."""
    items: list[tuple[str, str]] = []
    for line in status_lines:
        if len(line) < 4:
            continue
        status = line[:2].strip() or "M"
        path_part = line[3:].strip()
        if " -> " in path_part:
            path_part = path_part.split(" -> ", 1)[1].strip()
        path_part = path_part.strip('"')
        items.append((status, path_part))
    return items


def collect_file_snippets(
    workspace: Path,
    git_snapshot: GitSnapshot,
    extra_exclude_globs: list[str] | None = None,
    max_files: int = 8,
) -> tuple[list[FileSnippet], list[str], int]:
    """변경된 파일(또는 git 비저장소 시 최근 수정 파일)의 안전한 발췌본을 수집합니다."""
    candidates: list[tuple[str, str]] = []
    skipped_sensitive: list[str] = []
    redactions = 0

    if git_snapshot.is_git_repo and git_snapshot.status_lines:
        candidates = _extract_changed_files_from_status(git_snapshot.status_lines)
    else:
        # Git 저장소가 아니거나 변경이 없으면 최상위/src의 최근 수정 텍스트 파일 수집
        all_files: list[Path] = []
        for path in workspace.rglob("*"):
            if not path.is_file():
                continue
            rel = path.relative_to(workspace).as_posix()
            if is_sensitive_path(rel, extra_exclude_globs):
                continue
            all_files.append(path)
        all_files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        candidates = [("recent", p.relative_to(workspace).as_posix()) for p in all_files[:max_files]]

    snippets: list[FileSnippet] = []
    for status, rel_path in candidates:
        if len(snippets) >= max_files:
            break
        if status.startswith("D"):
            continue
        if is_sensitive_path(rel_path, extra_exclude_globs):
            skipped_sensitive.append(rel_path)
            continue

        full_path = workspace / rel_path
        if not full_path.is_file():
            continue

        try:
            raw_bytes = full_path.read_bytes()
        except OSError:
            continue

        if is_probably_binary(raw_bytes):
            continue

        truncated = False
        if len(raw_bytes) > MAX_SINGLE_FILE_BYTES:
            raw_bytes = raw_bytes[:MAX_SINGLE_FILE_BYTES]
            truncated = True

        text = raw_bytes.decode("utf-8", errors="replace")
        if len(text) > MAX_SNIPPET_CHARS:
            text = text[:MAX_SNIPPET_CHARS] + "\n... (file snippet truncated)"
            truncated = True

        red = redact_secrets(text)
        redactions += red.count
        snippets.append(
            FileSnippet(
                relative_path=rel_path,
                status=status,
                content=red.text,
                truncated=truncated,
            )
        )

    return snippets, skipped_sensitive, redactions


def collect_context(
    workspace: Path,
    config: RelayConfig,
    *,
    source_tool: str = "cli",
    model_name: str = "",
    conversation_id: str = "",
    termination_reason: str = "",
    error_message: str = "",
    last_user_input: str = "",
    transcript_path: Path | None = None,
    artifact_dir: Path | None = None,
    manual_note: str = "",
) -> CollectedContext:
    """워크스페이스 및 에이전트 컨텍스트를 수집하고 시크릿을 마스킹하여 반환합니다."""
    workspace = workspace.resolve()
    total_redactions = 0

    git_snapshot, git_redactions = collect_git_snapshot(workspace)
    total_redactions += git_redactions

    recent_turns, turn_redactions = collect_transcript_turns(
        transcript_path, max_turns=config.max_recent_turns
    )
    total_redactions += turn_redactions

    artifacts, artifact_redactions = collect_artifacts(artifact_dir)
    total_redactions += artifact_redactions

    snippets, skipped_sensitive, snippet_redactions = collect_file_snippets(
        workspace,
        git_snapshot,
        extra_exclude_globs=config.extra_exclude_globs,
    )
    total_redactions += snippet_redactions

    red_input = redact_secrets(last_user_input)
    red_error = redact_secrets(error_message)
    red_note = redact_secrets(manual_note)
    total_redactions += red_input.count + red_error.count + red_note.count

    return CollectedContext(
        project_name=config.project_name,
        workspace_path=str(workspace),
        source_tool=source_tool,
        model_name=model_name,
        conversation_id=conversation_id,
        termination_reason=termination_reason,
        error_message=red_error.text,
        last_user_input=red_input.text,
        git=git_snapshot,
        recent_turns=recent_turns,
        artifacts=artifacts,
        file_snippets=snippets,
        manual_note=red_note.text,
        redaction_count=total_redactions,
        skipped_sensitive_files=skipped_sensitive,
    )
