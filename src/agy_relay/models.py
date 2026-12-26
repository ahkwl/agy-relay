"""agy-relay의 표준 데이터 모델 정의."""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field, fields
from datetime import datetime, timezone
from typing import Any


def utc_now_iso() -> str:
    """UTC 기준 RFC 3339 타임스탬프를 반환합니다."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


@dataclass
class RelayConfig:
    """프로젝트별 agy-relay 설정 (.agy-relay/config.json)."""

    project_name: str
    backend: str = "google_drive"  # "google_drive" | "local_mirror"
    drive_root_folder: str = "AI_Workspace_Handoff"
    local_mirror_dir: str = ""
    upload_google_doc: bool = True
    max_handoff_chars: int = 24000
    max_bundle_chars: int = 36000
    max_recent_turns: int = 12
    watch_debounce_seconds: float = 15.0
    include_code: bool = False
    include_conversation: bool = False
    include_artifacts: bool = False
    use_ai_summary: bool = False
    summary_model: str = "gemini-4-hydrogen"
    credentials_path: str = "~/.config/agy-relay/client_secret.json"
    token_path: str = "~/.config/agy-relay/token.json"
    context_roots: list[str] = field(default_factory=list)
    extra_exclude_globs: list[str] = field(default_factory=list)

    def collection_settings(self) -> dict[str, bool]:
        return {"include_code": self.include_code, "include_conversation": self.include_conversation,
                "include_artifacts": self.include_artifacts, "use_ai_summary": self.use_ai_summary}

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "RelayConfig":
        if not isinstance(data, dict) or not isinstance(data.get("project_name"), str):
            raise ValueError("project_name 문자열이 필요합니다.")
        defaults = cls(project_name="")
        values = {}
        for item in fields(cls):
            key = item.name
            if key not in data:
                continue
            value = data[key]
            expected = type(getattr(defaults, key))
            valid = type(value) is expected
            if expected is list:
                valid = valid and all(isinstance(entry, str) and entry for entry in value)
            elif expected is float:
                valid = type(value) in (int, float) and 0 <= value <= 86400 and math.isfinite(value)
            elif expected is int:
                valid = valid and value >= (0 if key == "max_recent_turns" else 1)
            if not valid:
                raise ValueError(f"잘못된 설정 항목: {key} ({item.type})")
            values[key] = value
        return cls(**values)


@dataclass
class SyncState:
    """Google Drive 파일 ID 및 마지막 동기화 해시 추적 상태."""

    destination: str = ""
    root_folder_id: str = ""
    project_folder_id: str = ""
    snapshots_folder_id: str = ""
    file_ids: dict[str, str] = field(default_factory=dict)
    last_content_hash: str = ""
    last_push_at: str = ""
    last_pull_at: str = ""
    last_inbox_hash: str = ""
    last_reviewed_inbox_hash: str = ""
    last_termination_reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "SyncState":
        valid_keys = {f.name for f in cls.__dataclass_fields__.values()}
        filtered = {k: v for k, v in data.items() if k in valid_keys}
        return cls(**filtered)


@dataclass
class TurnEntry:
    """대화 기록의 단일 턴 요약."""

    role: str
    text: str
    timestamp: str = ""


@dataclass
class ArtifactSummary:
    """Antigravity 아티팩트 문서 발췌."""

    name: str
    relative_path: str
    content: str


@dataclass
class FileSnippet:
    """변경된 워크스페이스 파일 발췌."""

    relative_path: str
    status: str
    content: str
    truncated: bool = False


@dataclass
class GitSnapshot:
    """워크스페이스 Git 상태 스냅샷."""

    is_git_repo: bool = False
    branch: str = ""
    head_commit: str = ""
    recent_commits: list[str] = field(default_factory=list)
    status_lines: list[str] = field(default_factory=list)
    diff_stat: str = ""
    diff_text: str = ""


@dataclass
class CollectedContext:
    """Collector가 수집한 원본(마스킹 완료) 컨텍스트."""

    project_name: str
    workspace_path: str
    collected_at: str = field(default_factory=utc_now_iso)
    source_tool: str = "cli"
    model_name: str = ""
    conversation_id: str = ""
    termination_reason: str = ""
    error_message: str = ""
    last_user_input: str = ""
    git: GitSnapshot = field(default_factory=GitSnapshot)
    recent_turns: list[TurnEntry] = field(default_factory=list)
    artifacts: list[ArtifactSummary] = field(default_factory=list)
    file_snippets: list[FileSnippet] = field(default_factory=list)
    manual_note: str = ""
    redaction_count: int = 0
    skipped_sensitive_files: list[str] = field(default_factory=list)


@dataclass
class HandoffBundle:
    """Compactor가 생성한 업로드용 최종 문서 번들."""

    handoff_markdown: str
    context_bundle_markdown: str
    state_json: str
    content_hash: str
    snapshot_name: str = ""
    ai_summary_used: bool = False


@dataclass
class SyncResult:
    """Push/Pull 동기화 실행 결과."""

    action: str  # "pushed" | "skipped" | "pulled"
    backend: str
    content_hash: str = ""
    uploaded_files: dict[str, str] = field(default_factory=dict)
    pulled_files: list[str] = field(default_factory=list)
    snapshot_uploaded: str = ""
    drive_hint: str = ""
    message: str = ""
