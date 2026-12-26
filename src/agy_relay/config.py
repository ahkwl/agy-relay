"""프로젝트 로컬 설정(.agy-relay/) 로드 및 저장 관리."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from pathlib import Path

from agy_relay.models import RelayConfig, SyncState

RELAY_DIR_NAME = ".agy-relay"
CONFIG_FILE_NAME = "config.json"
STATE_FILE_NAME = "sync_state.json"
INBOX_FILE_NAME = "inbox_from_web.md"
LATEST_LOCAL_HANDOFF = "HANDOFF_LATEST.md"
LATEST_LOCAL_BUNDLE = "context_bundle.md"


def get_relay_dir(workspace: Path) -> Path:
    directory = workspace.resolve() / RELAY_DIR_NAME
    if directory.is_symlink():
        raise ValueError("심볼릭 링크인 설정 폴더를 사용할 수 없습니다.")
    return directory


def get_config_path(workspace: Path) -> Path:
    return get_relay_dir(workspace) / CONFIG_FILE_NAME


def get_state_path(workspace: Path) -> Path:
    return get_relay_dir(workspace) / STATE_FILE_NAME


def expand_user_path(raw: str) -> Path:
    return Path(raw).expanduser().absolute()


def config_exists(workspace: Path) -> bool:
    return get_config_path(workspace).is_file()


def load_config(workspace: Path) -> RelayConfig:
    """워크스페이스 설정을 로드합니다. 설정이 없으면 기본값을 생성해 반환합니다."""
    path = get_config_path(workspace)
    if not path.is_file():
        return RelayConfig(project_name=workspace.resolve().name.strip())
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("project_name"), str):
        raise ValueError("프로젝트 설정을 확인하세요.")
    config = RelayConfig.from_dict(data)
    if config.local_mirror_dir and not Path(config.local_mirror_dir).expanduser().is_absolute():
        config.local_mirror_dir = str((workspace / config.local_mirror_dir).resolve())
    for value in (config.token_path, config.credentials_path):
        base = Path.home() / ".config" / "agy-relay"
        if not expand_user_path(value).resolve().is_relative_to(base.resolve()):
            raise ValueError("워크스페이스 OAuth 경로는 ~/.config/agy-relay 내부여야 합니다.")
    return config


def save_config(workspace: Path, config: RelayConfig) -> Path:
    relay_dir = get_relay_dir(workspace)
    relay_dir.mkdir(parents=True, exist_ok=True)
    path = get_config_path(workspace)
    private_write(path, json.dumps(config.to_dict(), ensure_ascii=False, indent=2) + "\n")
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
    private_write(path, json.dumps(state.to_dict(), ensure_ascii=False, indent=2) + "\n")
    return path


def check_install_path(root: Path, target: Path) -> None:
    """Reject linked installation paths before reading or replacing files."""
    current = root
    for part in target.relative_to(root).parts:
        if part == "..":
            raise ValueError("설치 경로에 상위 폴더 참조가 있습니다.")
        current /= part
        if current.is_symlink() or getattr(current, "is_junction", lambda: False)():
            raise ValueError(f"설치 경로에 심볼릭 링크가 있습니다: {str(current)!r}")


def private_write(path: Path, text: str | bytes) -> None:
    """Create a private file before publishing it, including on token refresh."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.is_symlink():
        raise ValueError("심볼릭 링크에는 저장할 수 없습니다.")
    fd, temp = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(text.encode("utf-8") if isinstance(text, str) else text)
        os.replace(temp, path)
    finally:
        Path(temp).unlink(missing_ok=True)


def approval_path(workspace: Path) -> Path:
    key = hashlib.sha256(str(workspace.resolve()).encode()).hexdigest()
    return Path.home() / ".config" / "agy-relay" / "approvals" / key


def approval_digest(config: RelayConfig) -> str:
    return hashlib.sha256(json.dumps(config.to_dict(), sort_keys=True).encode()).hexdigest()


def auto_sync_allowed(workspace: Path, config: RelayConfig) -> bool:
    path = approval_path(workspace)
    return path.is_file() and path.read_text(encoding="utf-8") == approval_digest(config)
