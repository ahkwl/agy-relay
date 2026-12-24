"""프로젝트 로컬 설정(.agy-relay/) 로드 및 저장 관리."""

from __future__ import annotations

import json
from pathlib import Path

from agy_relay.models import RelayConfig, SyncState

RELAY_DIR_NAME = ".agy-relay"
CONFIG_FILE_NAME = "config.json"
STATE_FILE_NAME = "sync_state.json"
INBOX_FILE_NAME = "inbox_from_web.md"
LATEST_LOCAL_HANDOFF = "HANDOFF_LATEST.md"
LATEST_LOCAL_BUNDLE = "context_bundle.md"


def get_relay_dir(workspace: Path) -> Path:
    return workspace.resolve() / RELAY_DIR_NAME


def get_config_path(workspace: Path) -> Path:
    return get_relay_dir(workspace) / CONFIG_FILE_NAME


def get_state_path(workspace: Path) -> Path:
    return get_relay_dir(workspace) / STATE_FILE_NAME


def expand_user_path(raw: str) -> Path:
    return Path(raw).expanduser().resolve()


def config_exists(workspace: Path) -> bool:
    return get_config_path(workspace).is_file()


def load_config(workspace: Path) -> RelayConfig:
    """워크스페이스 설정을 로드합니다. 설정이 없으면 기본값을 생성해 반환합니다."""
    path = get_config_path(workspace)
    if not path.is_file():
        return RelayConfig(project_name=workspace.resolve().name)
    data = json.loads(path.read_text(encoding="utf-8"))
    return RelayConfig.from_dict(data)


def save_config(workspace: Path, config: RelayConfig) -> Path:
    relay_dir = get_relay_dir(workspace)
    relay_dir.mkdir(parents=True, exist_ok=True)
    path = get_config_path(workspace)
    path.write_text(
        json.dumps(config.to_dict(), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return path


def load_sync_state(workspace: Path) -> SyncState:
    path = get_state_path(workspace)
    if not path.is_file():
        return SyncState()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return SyncState.from_dict(data)
    except (json.JSONDecodeError, OSError):
        return SyncState()


def save_sync_state(workspace: Path, state: SyncState) -> Path:
    relay_dir = get_relay_dir(workspace)
    relay_dir.mkdir(parents=True, exist_ok=True)
    path = get_state_path(workspace)
    path.write_text(
        json.dumps(state.to_dict(), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return path
