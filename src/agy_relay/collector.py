"""워크스페이스 Git 정보, Antigravity 트랜스크립트, 아티팩트, 수정 파일 수집기."""

from __future__ import annotations

import json
from dataclasses import replace
import subprocess
from pathlib import Path
from typing import Any, Callable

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


def collect_git_snapshot(
    workspace: Path, config: RelayConfig, *, protect_root_notes: bool = False,
) -> tuple[GitSnapshot, int]:
    ok, prefix = _run_git(workspace, ["rev-parse", "--show-prefix"])
    if not ok:
        return GitSnapshot(is_git_repo=False), 0

    _, head = _run_git(workspace, ["rev-parse", "--short", "HEAD"])
    snapshot = GitSnapshot(is_git_repo=True, head_commit=head)
    if config.include_code is not True:
        return snapshot, 0

    _, branch = _run_git(workspace, ["rev-parse", "--abbrev-ref", "HEAD"])
    snapshot.branch = redact_secrets(branch).text
    # Scope history to this workspace and omit free-form commit subjects.
    if head:
        _, history = _run_git(workspace, ["log", "-5", "--format=%h", "--", "."])
        snapshot.recent_commits = history.splitlines()
    ok, raw = _run_git(workspace, ["status", "--porcelain=v1", "-z", "--no-renames",
                                   "--untracked-files=all", "--", "."], preserve_leading=True)
    if not ok:
        raise ValueError("Git 변경 목록을 검사할 수 없습니다.")
    patches = []
    redactions = 0
    remaining = MAX_DIFF_CHARS
    for record in raw.split("\0"):
        if not record:
            continue
        if not record[3:].startswith(prefix):
            continue
        name = record[3 + len(prefix):]
        if protect_root_notes and record[:2] == "??" and is_root_markdown(name):
            continue
        if not safe_code(workspace, name, config.extra_exclude_globs):
            continue
        snapshot.status_lines.append(record[:3] + name)
        if record[:2] == "??" or remaining <= 0:
            continue
        for flags in (["--cached"], []):
            ok, patch = _run_git(workspace, [
                "--literal-pathspecs", "diff", "--no-color", "--no-renames",
                "--no-ext-diff", "--no-textconv", "--relative", *flags, "--", name,
            ])
            if not ok:
                raise ValueError("Git 변경 내용을 검사할 수 없습니다.")
            if patch:
                clean = redact_secrets(patch)
                redactions += clean.count
                patches.append(clean.text[:remaining])
                remaining -= len(patches[-1])
                if remaining <= 0:
                    break
    snapshot.diff_text = "\n".join(patches)
    return snapshot, redactions


CODE_SUFFIXES = frozenset(
    ".py .pyi .js .jsx .ts .tsx .mjs .cjs .go .rs .java .kt .swift .c .h .cpp .hpp .cs "
    ".rb .php .scala .dart .lua .gd .vue .svelte .css .scss .html .sql .sh .ps1 .r .ex .exs "
    ".md .toml .yaml .yml .json .xml .ini .cfg .txt".split()
)


def is_root_markdown(name: str) -> bool:
    return "/" not in name and name.lower().endswith(".md")


def safe_code(root: Path, name: str, exclusions: list[str] | None) -> bool:
    return safe_source(root, name, exclusions) and (
        Path(name).suffix.lower() in CODE_SUFFIXES or Path(name).name in {"Dockerfile", "Makefile"}
    )


def safe_source(root: Path, name: str, exclusions: list[str] | None) -> bool:
    if (is_sensitive_path(name, exclusions) or not name.isprintable()
            or "\\" in name or ".." in Path(name).parts or Path(name).is_absolute()):
        return False
    current = root.resolve()
    for part in Path(name).parts:
        current /= part
        if current.is_symlink() or getattr(current, "is_junction", lambda: False)():
            return False
    return True


def context_path(
    path: Path | None, workspace: Path, config: RelayConfig, *,
    field: str = "context", warn: Callable[[str], None] | None = None,
) -> Path | None:
    """Normalize aliases above a trusted root, never links below it."""
    if not path:
        return None
    if ".." in path.parts:
        if warn:
            warn(f"{field}: 상위 경로 참조 차단")
        return None
    path = path.absolute()
    roots = [workspace]
    for entry in config.context_roots:
        root = Path(entry).expanduser()
        if not root.is_absolute():
            raise ValueError("context_roots에는 절대 경로가 필요합니다.")
        roots.append(root.resolve())
    for root in roots:
        # Match the outermost alias before checking components inside the root.
        for ancestor in (*reversed(path.parents), path):
            if ancestor.resolve() != root:
                continue
            rel = path.relative_to(ancestor)
            if not rel.parts and not path.is_symlink():
                return root
            if rel.parts and safe_source(root, rel.as_posix(), config.extra_exclude_globs):
                return root / rel
            if warn:
                warn(f"{field}: 심볼릭 링크 또는 제외 규칙으로 차단")
            return None
    if warn:
        warn(f"{field}: 허용 범위 밖의 경로 차단 (context_roots 미등록, --context-root 확인)")
    return None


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
        summary = " ".join(raw.split()) if raw else "(completed)"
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

    return TurnEntry(role=normalized_role, text=text, timestamp=timestamp)


def collect_transcript_turns(
    transcript_path: Path | None,
    max_turns: int = 12,
) -> tuple[list[TurnEntry], int]:
    """Antigravity transcript.jsonl에서 최근 대화 턴을 수집합니다."""
    if not transcript_path or transcript_path.is_symlink() or not transcript_path.is_file() or max_turns <= 0:
        return [], 0

    entries: list[TurnEntry] = []
    redactions = 0

    try:
        with transcript_path.open("rb") as stream:
            size = stream.seek(0, 2)
            offset = max(0, size - 2 * 1024 * 1024)
            stream.seek(offset)
            tail = stream.read(2 * 1024 * 1024)
            if offset:
                tail = tail.partition(b"\n")[2]
            lines = tail.decode("utf-8", errors="replace").splitlines()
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
        limit = 180 if parsed.role.startswith("tool:") else 1600
        entries.append(TurnEntry(role=parsed.role, text=red.text[:limit], timestamp=parsed.timestamp))

    return entries[-max_turns:] if max_turns > 0 else [], redactions


def collect_artifacts(
    artifact_dir: Path | None,
    max_artifacts: int = 5,
    *,
    workspace: Path,
    exclusions: list[str] | None = None,
    represented: set[str] | None = None,
) -> tuple[list[ArtifactSummary], int]:
    """Antigravity 아티팩트 디렉토리의 최근 마크다운 문서를 수집합니다."""
    if not artifact_dir or artifact_dir.is_symlink() or not artifact_dir.is_dir():
        return [], 0

    md_files = sorted(
        (p for p in artifact_dir.glob("*.md") if p.is_file()
         and (not represented or p.name not in represented)
         and safe_source(artifact_dir, p.name, exclusions)
         and (not p.is_relative_to(workspace) or safe_source(workspace, p.relative_to(workspace).as_posix(), exclusions))),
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
        red = redact_secrets(raw)
        raw = red.text
        if len(raw) > MAX_ARTIFACT_CHARS:
            raw = raw[:MAX_ARTIFACT_CHARS] + "\n... (artifact truncated)"
        redactions += red.count
        summaries.append(
            ArtifactSummary(
                name=md_path.name,
                relative_path=md_path.name,
                content=raw,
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
        path_part = line[3:]
        items.append((status, path_part))
    return items


def collect_file_snippets(
    workspace: Path,
    git_snapshot: GitSnapshot,
    extra_exclude_globs: list[str] | None = None,
    max_files: int = 8,
    *,
    protect_root_notes: bool = False,
) -> tuple[list[FileSnippet], list[str], int]:
    """변경된 파일(또는 git 비저장소 시 최근 수정 파일)의 안전한 발췌본을 수집합니다."""
    candidates: list[tuple[str, str]] = []
    skipped_sensitive: list[str] = []
    redactions = 0

    if git_snapshot.is_git_repo:
        candidates = _extract_changed_files_from_status(git_snapshot.status_lines)
    else:
        # Git 저장소가 아니면 최근 수정 텍스트 파일 수집
        all_files: list[Path] = []
        for path in workspace.rglob("*"):
            if not path.is_file():
                continue
            rel = path.relative_to(workspace).as_posix()
            if protect_root_notes and is_root_markdown(rel):
                continue
            if not safe_code(workspace, rel, extra_exclude_globs):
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
        if not safe_code(workspace, rel_path, extra_exclude_globs):
            skipped_sensitive.append(rel_path)
            continue

        full_path = workspace / rel_path
        if not full_path.is_file():
            continue

        try:
            with full_path.open("rb") as stream:
                raw_bytes = stream.read(MAX_SINGLE_FILE_BYTES + 1)
        except OSError:
            continue

        if is_probably_binary(raw_bytes):
            continue

        if len(raw_bytes) > MAX_SINGLE_FILE_BYTES:
            continue
        truncated = False
        red = redact_secrets(raw_bytes.decode("utf-8", errors="replace"))
        text = red.text
        if len(text) > MAX_SNIPPET_CHARS:
            text = text[:MAX_SNIPPET_CHARS] + "\n... (file snippet truncated)"
            truncated = True

        redactions += red.count
        snippets.append(
            FileSnippet(
                relative_path=rel_path,
                status=status,
                content=text,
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
    warn: Callable[[str], None] | None = None,
) -> CollectedContext:
    """워크스페이스 및 에이전트 컨텍스트를 수집하고 시크릿을 마스킹하여 반환합니다."""
    workspace = workspace.resolve()
    total_redactions = 0

    transcript_path = context_path(
        transcript_path, workspace, config, field="transcriptPath",
        warn=warn if config.include_conversation else None,
    )
    artifact_dir = context_path(
        artifact_dir, workspace, config, field="artifactDirectoryPath",
        warn=warn if config.include_artifacts else None,
    )
    # An explicit context source must not be picked up again as a code file.
    excludes = list(config.extra_exclude_globs)
    if transcript_path and transcript_path.is_relative_to(workspace):
        excludes.append(transcript_path.relative_to(workspace).as_posix())
    shared_root = artifact_dir == workspace
    # With artifacts disabled, only tracked root documents are eligible as code.
    protect_root_notes = shared_root and not config.include_artifacts
    if artifact_dir and not shared_root and artifact_dir.is_relative_to(workspace):
        excludes.append((artifact_dir.relative_to(workspace) / "*.md").as_posix())
    code_config = replace(config, extra_exclude_globs=excludes)
    git_snapshot, git_redactions = collect_git_snapshot(
        workspace, code_config, protect_root_notes=protect_root_notes,
    )
    total_redactions += git_redactions

    if config.include_conversation is not True:
        transcript_path = None
        last_user_input = error_message = conversation_id = ""
    elif transcript_path and transcript_path.suffix.lower() != ".jsonl":
        transcript_path = None
    if config.include_artifacts is not True:
        artifact_dir = None

    recent_turns, turn_redactions = collect_transcript_turns(
        transcript_path, max_turns=config.max_recent_turns
    )
    total_redactions += turn_redactions

    snippets, skipped_sensitive, snippet_redactions = collect_file_snippets(
        workspace,
        git_snapshot,
        extra_exclude_globs=excludes,
        protect_root_notes=protect_root_notes,
    ) if config.include_code is True else ([], [], 0)
    total_redactions += snippet_redactions

    # At the workspace root, preserve Markdown diffs and collect each file once.
    represented: set[str] = set()
    if shared_root:
        represented.update(snippet.relative_path for snippet in snippets)
        represented.update(line[3:] for line in git_snapshot.status_lines if line[:2] != "??")
    artifacts, artifact_redactions = collect_artifacts(
        artifact_dir, exclusions=config.extra_exclude_globs,
        workspace=workspace, represented=represented,
    )
    total_redactions += artifact_redactions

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
