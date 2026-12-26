"""워크스페이스 변경 감지 및 디바운스 자동 푸시 워처."""

from __future__ import annotations

import hashlib
import time
from pathlib import Path
from typing import Callable

from agy_relay.config import auto_sync_allowed, config_exists, load_config
from agy_relay.drive_sync import StorageBackend, push_handoff
from agy_relay.models import RelayConfig, SyncResult
from agy_relay.sanitizer import is_sensitive_path


def compute_workspace_fingerprint(workspace: Path, extra_exclude_globs: list[str] | None = None) -> str:
    """워크스페이스 내 추적 대상 파일들의 경로·수정시각·크기 기반 지문을 계산합니다."""
    hasher = hashlib.sha256()
    entries: list[str] = []

    for path in workspace.rglob("*"):
        if path.is_symlink() or not path.is_file():
            continue
        rel = path.relative_to(workspace).as_posix()
        if is_sensitive_path(rel, extra_exclude_globs):
            continue
        try:
            st = path.stat()
        except OSError:
            continue
        entries.append(f"{rel}:{st.st_mtime_ns}:{st.st_size}")

    entries.sort()
    for entry in entries:
        hasher.update(entry.encode("utf-8"))
        hasher.update(b"\n")
    return hasher.hexdigest()


def run_watch_loop(
    workspace: Path,
    config: RelayConfig,
    *,
    backend: StorageBackend | None = None,
    poll_interval: float = 2.0,
    debounce_seconds: float | None = None,
    max_cycles: int | None = None,
    on_sync: Callable[[SyncResult], None] | None = None,
) -> int:
    """워크스페이스 변경을 감시하다 디바운스 후 자동으로 push_handoff를 실행합니다."""
    workspace = workspace.resolve()
    debounce = config.watch_debounce_seconds if debounce_seconds is None else debounce_seconds

    last_fingerprint = compute_workspace_fingerprint(workspace, config.extra_exclude_globs)
    pending_since: float | None = None
    sync_count = 0
    cycles = 0

    def verify_consent() -> None:
        if (not config_exists(workspace) or not auto_sync_allowed(workspace, config)
                or load_config(workspace) != config):
            raise ValueError("설정 또는 자동 동기화 승인이 변경되었습니다.")

    while True:
        verify_consent()
        cycles += 1
        current = compute_workspace_fingerprint(workspace, config.extra_exclude_globs)
        now = time.monotonic()

        if current != last_fingerprint:
            last_fingerprint = current
            pending_since = now

        if pending_since is not None and (now - pending_since) >= debounce:
            verify_consent()
            result = push_handoff(
                workspace,
                config,
                backend=backend,
                source_tool="watcher",
            )
            pending_since = None
            sync_count += 1
            if on_sync:
                on_sync(result)

        if max_cycles is not None and cycles >= max_cycles:
            break

        time.sleep(poll_interval)

    return sync_count
