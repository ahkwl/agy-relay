"""Antigravity Lifecycle Hooks (.agents/hooks.json) 설치 및 실행 핸들러."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from agy_relay.config import (
    config_exists,
    get_relay_dir,
    load_config,
    load_sync_state,
    save_sync_state,
)
from agy_relay.drive_sync import (
    StorageBackend,
    pull_handoff,
    push_handoff,
    read_pending_inbox,
)
from agy_relay.models import utc_now_iso

HOOK_ENTRY_NAME = "agy-relay-handoff"


def _log_hook_error(workspace: Path, message: str) -> None:
    try:
        relay_dir = get_relay_dir(workspace)
        relay_dir.mkdir(parents=True, exist_ok=True)
        log_path = relay_dir / "hook_errors.log"
        with log_path.open("a", encoding="utf-8") as fh:
            fh.write(f"[{utc_now_iso()}] {message}\n")
    except OSError:
        pass


def _resolve_workspace_from_payload(payload: dict[str, Any], fallback_cwd: Path | None = None) -> Path:
    cwd = payload.get("cwd")
    if isinstance(cwd, str) and cwd.strip():
        candidate = Path(cwd)
        if candidate.is_dir():
            return candidate.resolve()

    ws_paths = payload.get("workspacePaths")
    if isinstance(ws_paths, list) and ws_paths:
        first = ws_paths[0]
        if isinstance(first, str) and first.strip():
            candidate = Path(first)
            if candidate.is_dir():
                return candidate.resolve()

    return (fallback_cwd or Path.cwd()).resolve()


def install_antigravity_hooks(
    workspace: Path,
    *,
    command_prefix: str | None = None,
    stop_timeout: int = 20,
    start_timeout: int = 10,
) -> Path:
    """워크스페이스의 .agents/hooks.json에 agy-relay Stop 및 SessionStart 훅을 설치/병합합니다."""
    workspace = workspace.resolve()
    agents_dir = workspace / ".agents"
    agents_dir.mkdir(parents=True, exist_ok=True)
    hooks_path = agents_dir / "hooks.json"

    existing: dict[str, Any] = {}
    if hooks_path.is_file():
        try:
            loaded = json.loads(hooks_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                existing = loaded
        except json.JSONDecodeError:
            existing = {}

    cmd = command_prefix or f'"{sys.executable}" -m agy_relay.cli'

    # hooks.json은 .agents/ 디렉토리에서 실행되므로 워크스페이스 경로를 명시적으로 전달합니다.
    existing[HOOK_ENTRY_NAME] = {
        "enabled": True,
        "Stop": [
            {
                "type": "command",
                "command": f'{cmd} hook stop --workspace "{workspace}"',
                "timeout": stop_timeout,
            }
        ],
        "SessionStart": [
            {
                "type": "command",
                "command": f'{cmd} hook session-start --workspace "{workspace}"',
                "timeout": start_timeout,
            }
        ],
    }

    hooks_path.write_text(
        json.dumps(existing, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return hooks_path


def handle_stop_hook(
    payload: dict[str, Any],
    *,
    workspace_override: Path | None = None,
    backend: StorageBackend | None = None,
) -> dict[str, Any]:
    """Antigravity Stop 훅 페이로드를 받아 최신 핸드오프를 동기화하고 표준 응답을 반환합니다."""
    workspace = workspace_override.resolve() if workspace_override else _resolve_workspace_from_payload(payload)

    if not config_exists(workspace):
        return {"decision": "stop"}

    config = load_config(workspace)
    transcript_raw = payload.get("transcriptPath")
    artifact_raw = payload.get("artifactDirectoryPath")
    transcript_path = Path(transcript_raw) if isinstance(transcript_raw, str) and transcript_raw else None
    artifact_dir = Path(artifact_raw) if isinstance(artifact_raw, str) and artifact_raw else None

    try:
        push_handoff(
            workspace,
            config,
            backend=backend,
            source_tool="antigravity-hook",
            model_name=str(payload.get("modelName") or ""),
            conversation_id=str(payload.get("conversationId") or ""),
            termination_reason=str(payload.get("terminationReason") or ""),
            error_message=str(payload.get("error") or ""),
            last_user_input=str(payload.get("lastUserInput") or ""),
            transcript_path=transcript_path,
            artifact_dir=artifact_dir,
        )
    except Exception as exc:  # fail-open: 에이전트 종료를 절대 막지 않음
        _log_hook_error(workspace, f"Stop hook push failed: {exc}")

    # Stop 훅 protojson 계약 준수: 항상 정상 종료 허용
    return {"decision": "stop"}


def handle_session_start_hook(
    payload: dict[str, Any],
    *,
    workspace_override: Path | None = None,
    backend: StorageBackend | None = None,
    pull_remote: bool = True,
) -> dict[str, Any]:
    """Antigravity SessionStart 훅: Drive 인박스에 새 작업 기록이 있으면 시스템 메시지로 자동 주입합니다."""
    workspace = workspace_override.resolve() if workspace_override else _resolve_workspace_from_payload(payload)

    if not config_exists(workspace):
        return {}

    config = load_config(workspace)

    if pull_remote:
        try:
            pull_handoff(workspace, config, backend=backend)
        except Exception as exc:
            _log_hook_error(workspace, f"SessionStart remote pull failed: {exc}")

    inbox_text, inbox_hash = read_pending_inbox(workspace)
    if not inbox_text:
        return {}

    state = load_sync_state(workspace)
    state.last_injected_inbox_hash = inbox_hash
    save_sync_state(workspace, state)

    injected_message = (
        "[agy-relay 복귀 컨텍스트]\n"
        "Google Drive 인박스(`inbox_from_web.md`)에서 외부 도구(Gemini 앱 / Google AI Studio)로 "
        "이어서 진행한 작업 내용이 감지되었습니다. 아래 내용을 반영해 작업을 이어가세요.\n\n"
        f"{inbox_text}"
    )

    return {
        "injectSteps": [
            {
                "systemMessage": {
                    "systemMessage": injected_message,
                }
            }
        ]
    }
