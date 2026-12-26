"""Antigravity Lifecycle Hooks (.agents/hooks.json) 설치 및 실행 핸들러."""

from __future__ import annotations

import json
import os
import shlex
import sys
from pathlib import Path
from typing import Any

from agy_relay.config import (
    check_install_path,
    private_write,
    config_exists,
    get_relay_dir,
    load_config,
    auto_sync_allowed,
)
from agy_relay.drive_sync import (
    StorageBackend,
    pull_handoff,
    push_handoff,
)
from agy_relay.models import utc_now_iso

HOOK_ENTRY_NAME = "agy-relay-handoff"


def _log_hook_error(workspace: Path, message: str) -> None:
    try:
        relay_dir = get_relay_dir(workspace)
        relay_dir.mkdir(parents=True, exist_ok=True)
        log_path = relay_dir / "hook_errors.log"
        if log_path.is_symlink():
            return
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
    hooks_path = agents_dir / "hooks.json"
    check_install_path(workspace, hooks_path)

    existing: dict[str, Any] = {}
    if hooks_path.is_file():
        existing = json.loads(hooks_path.read_text(encoding="utf-8"))
        if not isinstance(existing, dict):
            raise ValueError("기존 hooks.json 형식을 확인하세요.")

    # Never interpolate the workspace into a shell command. Read it from stdin.
    executable = command_prefix or sys.executable
    if os.name == "nt":
        if any(ch in executable for ch in '"%!^&|<>\r\n'):
            raise ValueError("지원하지 않는 Windows 실행 경로입니다.")
        cmd = f'"{executable}"'
    else:
        cmd = shlex.quote(executable)
    if not command_prefix:
        cmd += " -m agy_relay.cli"

    existing[HOOK_ENTRY_NAME] = {
        "enabled": True,
        "Stop": [
            {
                "type": "command",
                "command": f'{cmd} hook stop',
                "timeout": stop_timeout,
            }
        ],
        "SessionStart": [
            {
                "type": "command",
                "command": f'{cmd} hook session-start',
                "timeout": start_timeout,
            }
        ],
    }

    private_write(hooks_path, json.dumps(existing, ensure_ascii=False, indent=2) + "\n")
    return hooks_path


def handle_stop_hook(
    payload: dict[str, Any],
    *,
    workspace_override: Path | None = None,
    backend: StorageBackend | None = None,
) -> dict[str, Any]:
    """Antigravity Stop 훅 페이로드를 받아 최신 핸드오프를 동기화하고 표준 응답을 반환합니다."""
    workspace = workspace_override.resolve() if workspace_override else _resolve_workspace_from_payload(payload)

    try:
        if not config_exists(workspace):
            return {"decision": "stop"}
        config = load_config(workspace)
        if not auto_sync_allowed(workspace, config):
            return {"decision": "stop"}
    except (OSError, ValueError, TypeError, AttributeError):
        return {"decision": "stop"}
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
            warn=lambda reason: _log_hook_error(workspace, f"Stop: {reason}"),
            model_name=str(payload.get("modelName") or ""),
            conversation_id=str(payload.get("conversationId") or ""),
            termination_reason=str(payload.get("terminationReason") or ""),
            error_message=str(payload.get("error") or ""),
            last_user_input=str(payload.get("lastUserInput") or ""),
            transcript_path=transcript_path,
            artifact_dir=artifact_dir,
        )
    except Exception as exc:  # fail-open: 에이전트 종료를 절대 막지 않음
        _log_hook_error(workspace, f"Stop hook push failed: {type(exc).__name__}")

    # Stop 훅 protojson 계약 준수: 항상 정상 종료 허용
    return {"decision": "stop"}


def handle_session_start_hook(
    payload: dict[str, Any],
    *,
    workspace_override: Path | None = None,
    backend: StorageBackend | None = None,
    pull_remote: bool = True,
) -> dict[str, Any]:
    """Antigravity SessionStart 훅: 승인된 워크스페이스에서만 다운로드하고 외부 본문은 전달하지 않습니다."""
    workspace = workspace_override.resolve() if workspace_override else _resolve_workspace_from_payload(payload)

    try:
        if pull_remote and config_exists(workspace):
            config = load_config(workspace)
            if auto_sync_allowed(workspace, config):
                pull_handoff(workspace, config, backend=backend)
    except Exception as exc:
        _log_hook_error(workspace, f"SessionStart remote pull failed: {type(exc).__name__}")
    return {}
