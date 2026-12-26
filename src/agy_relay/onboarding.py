"""Interactive setup before agy starts. Hook stdin remains reserved for JSON."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from agy_relay.config import (
    approval_digest, approval_path, check_install_path, private_write, save_config,
)
from agy_relay.models import RelayConfig


def offer(workspace: Path, *, retry: bool = False) -> None:
    home = Path.home().resolve()
    workspace = workspace.resolve()
    if workspace == home or workspace in home.parents or not workspace.name.strip():
        return
    directory = workspace / ".agy-relay"
    if directory.exists() or directory.is_symlink():
        return
    approval = approval_path(workspace)
    declined = approval.parent.parent / "declined" / approval.name
    if declined.exists() and not retry:
        return

    # Never reuse a previous approval when re-creating a deleted workspace.
    check_install_path(Path.home(), approval)
    check_install_path(Path.home(), declined)
    if approval.exists():
        print("[agy-relay] 이전 승인이 남아 있습니다. auto-sync --disable 후 다시 시도하세요.", file=sys.stderr)
        return
    plugin = home / ".gemini/config/plugins/agy-relay/hooks.json"
    if not plugin.is_file():
        print("[agy-relay] 먼저 agy-relay install-plugin 을 실행하세요.", file=sys.stderr)
        return
    if not (home / ".config/agy-relay/token.json").is_file():
        print("[agy-relay] 먼저 agy-relay auth 로 Google Drive에 로그인하세요.", file=sys.stderr)
        return
    roots = [home / ".gemini" / app / "brain" for app in ("antigravity-cli", "antigravity")]
    for root in roots:
        check_install_path(home, root)
    config = RelayConfig(
        project_name=workspace.name.strip(), context_roots=[str(r) for r in roots],
        include_code=True, include_conversation=True, include_artifacts=True,
    )
    print(
        f"\n[agy-relay] {str(workspace)!r}\n"
        f"Google Drive → {config.drive_root_folder}/{config.project_name!r}\n"
        "시작 시 인박스와 최신 자료를 받고, 응답 후 변경 코드·Git diff·대화·아티팩트를 전송합니다.\n"
        f"허용할 세션 폴더(다른 프로젝트 세션 포함 가능): {config.context_roots!r}\n"
        "신뢰하는 프로젝트에서만 승인하세요. 이 폴더의 자동 동기화를 켤까요? [y/N] ",
        end="", file=sys.stderr, flush=True,
    )
    line = sys.stdin.readline()
    if not line:
        return
    answer = line.strip().casefold()
    if answer in ("", "n", "no", "아니요"):
        private_write(declined, "no\n")
        print("[agy-relay] 동기화하지 않습니다. 다시 선택하려면 agy-relay-onboard --retry", file=sys.stderr)
        return
    if answer not in ("y", "yes", "예"):
        print("[agy-relay] 선택을 저장하지 않았습니다.", file=sys.stderr)
        return

    # Claim a fresh directory exclusively. Never approve a config read from the project.
    directory.mkdir(mode=0o700)
    try:
        private_write(directory / ".gitignore", "*\n")
        save_config(workspace, config)
        private_write(approval, approval_digest(config))
    except (OSError, ValueError):
        # Leave concurrent files untouched. An incomplete setup must not be approved.
        print("[agy-relay] 설정과 승인을 확인하세요. agy-relay doctor", file=sys.stderr)
        raise
    declined.unlink(missing_ok=True)
    print("[agy-relay] 자동 동기화 승인 완료. 해제하려면 agy-relay auto-sync --disable", file=sys.stderr)


def main() -> int:
    parser = argparse.ArgumentParser(description="현재 프로젝트의 자동 동기화 설정")
    parser.add_argument("--retry", action="store_true", help="이전에 거절한 폴더에서 다시 묻기")
    args = parser.parse_args()
    if not (sys.stdin.isatty() and sys.stdout.isatty() and sys.stderr.isatty()):
        return 0
    try:
        offer(Path.cwd(), retry=args.retry)
    except KeyboardInterrupt:
        return 130
    except (OSError, ValueError) as exc:
        print(f"[agy-relay] 설정 실패: {exc!r}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
