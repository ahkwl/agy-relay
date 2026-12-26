"""agy-relay 명령줄 인터페이스 (CLI)."""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path
from typing import Sequence

from agy_relay import __version__
from agy_relay.setup import register as register_setup
from agy_relay.config import (
    approval_digest,
    approval_path,
    auto_sync_allowed,
    private_write,
    config_exists,
    expand_user_path,
    get_config_path,
    load_config,
    load_sync_state,
    save_config,
    save_sync_state,
)
from agy_relay.drive_sync import (
    StorageBackendError,
    authenticate_google_drive,
    pull_handoff,
    push_handoff,
    read_pending_inbox,
)
from agy_relay.hooks import HOOK_ENTRY_NAME, handle_session_start_hook, handle_stop_hook, install_antigravity_hooks
from agy_relay.models import RelayConfig
from agy_relay.plugin_installer import install_plugin_bundle
from agy_relay.watcher import run_watch_loop


def _context_hint(config: RelayConfig) -> str:
    if config.context_roots or not (config.include_conversation or config.include_artifacts):
        return ""
    return (
        "외부 Antigravity 대화·아티팩트는 현재 수집되지 않습니다. "
        "실제 세션 전용 폴더를 확인한 후 초기화 시 --context-root 옵션을 지정하세요. "
        '예: --context-root "$HOME/.gemini/antigravity/brain/<conversation-id>" '
        "기존 설정은 .agy-relay/config.json의 context_roots 배열을 수정하고 승인을 갱신하세요."
    )


def _cmd_init(args: argparse.Namespace) -> int:
    workspace = Path(args.workspace).resolve()
    project_name = args.name or workspace.name.strip()

    handoff = args.preset == "handoff"
    config = RelayConfig(
        project_name=project_name,
        context_roots=[str(expand_user_path(root).resolve()) for root in args.context_root],
        backend=args.backend,
        drive_root_folder=args.drive_folder,
        local_mirror_dir=str(expand_user_path(args.mirror_dir)) if args.mirror_dir else "",
        upload_google_doc=not args.no_google_doc,
        use_ai_summary=args.ai_summary,
        include_code=handoff or args.include_code,
        include_conversation=handoff or args.include_conversation,
        include_artifacts=handoff or args.include_artifacts,
    )
    config_path = save_config(workspace, config)
    approval = approval_path(workspace)
    if args.allow_auto_sync:
        private_write(approval, approval_digest(config))
    else:
        approval.unlink(missing_ok=True)
    print(f"[agy-relay] 설정 저장 완료: {config_path}")
    print(f"  - 수집 옵션: {config.collection_settings()}")
    if hint := _context_hint(config):
        print(f"[안내] {hint}")
    print(f"  - 프로젝트: {config.project_name}")
    print(f"  - 백엔드: {config.backend}")
    if config.backend == "local_mirror":
        mirror_desc = config.local_mirror_dir or str(workspace / ".agy-relay" / "mirror")
        print(f"  - 미러 경로: {mirror_desc}")
    else:
        print(f"  - Drive 폴더: {config.drive_root_folder}/{config.project_name}")

    if args.install_hooks:
        hooks_path = install_antigravity_hooks(workspace)
        print(f"[agy-relay] Antigravity 훅 설치 완료: {hooks_path}")

    return 0


def _cmd_auth(args: argparse.Namespace) -> int:
    workspace = Path(args.workspace).resolve()
    config = load_config(workspace)

    cred_path = expand_user_path(args.credentials or config.credentials_path)
    token_path = expand_user_path(args.token or config.token_path)

    try:
        authenticate_google_drive(cred_path, token_path, interactive=True)
    except StorageBackendError as exc:
        print(f"[오류] {exc}", file=sys.stderr)
        return 1

    print(f"[agy-relay] Google Drive 인증 완료! 토큰 저장 경로: {token_path}")
    return 0


def _cmd_push(args: argparse.Namespace) -> int:
    workspace = Path(args.workspace).resolve()
    config = load_config(workspace)

    if not args.approve and not args.preview:
        print("미리보기는 push --preview, 전송 승인은 push --approve 를 사용하세요.", file=sys.stderr)
        return 2
    try:
        result = push_handoff(
            workspace,
            config,
            source_tool="cli",
            manual_note=args.note or "",
            transcript_path=Path(args.transcript) if args.transcript else None,
            artifact_dir=Path(args.artifacts) if args.artifacts else None,
            preview=args.preview,
            warn=lambda reason: print(f"[안내] {reason}", file=sys.stderr),
            force=args.force,
            force_snapshot=args.snapshot,
            snapshot_tag=args.tag or "",
        )
    except StorageBackendError as exc:
        print(f"[오류] {exc}", file=sys.stderr)
        return 1

    if args.preview:
        print(result.message)
        return 0

    if args.json:
        print(
            json.dumps(
                {
                    "action": result.action,
                    "backend": result.backend,
                    "content_hash": result.content_hash,
                    "uploaded_files": result.uploaded_files,
                    "snapshot_uploaded": result.snapshot_uploaded,
                    "drive_hint": result.drive_hint,
                    "message": result.message,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    print(f"[agy-relay] {result.message} (action={result.action}, backend={result.backend})")
    for name, loc in result.uploaded_files.items():
        print(f"  - {name}: {loc}")
    if result.drive_hint:
        print("\n[다른 도구에서 이어하기]")
        print(f'  Gemini 앱: "{result.drive_hint} 읽고 다음 작업을 이어서 진행해줘"')
        print(
            "  Google AI Studio (Playground): "
            f"입력창 왼쪽 아래 ⊕ 버튼 → Google Drive → {config.drive_root_folder}/{config.project_name}/HANDOFF_LATEST 첨부"
        )
    return 0


def _cmd_pull(args: argparse.Namespace) -> int:
    workspace = Path(args.workspace).resolve()
    config = load_config(workspace)

    try:
        result = pull_handoff(workspace, config)
    except StorageBackendError as exc:
        print(f"[오류] {exc}", file=sys.stderr)
        return 1

    pending_text, _ = read_pending_inbox(workspace)

    if args.json:
        print(
            json.dumps(
                {
                    "action": result.action,
                    "backend": result.backend,
                    "pulled_files": result.pulled_files,
                    "drive_hint": result.drive_hint,
                    "has_pending_inbox": bool(pending_text),
                    "message": result.message,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    print(f"[agy-relay] {result.message} (backend={result.backend})")
    for path in result.pulled_files:
        print(f"  - {path}")
    if pending_text:
        print("\n[새 복귀 인박스(inbox_from_web.md) 감지됨]")
        print("외부 자료입니다. 로컬 파일을 직접 검토한 후 필요한 작업만 승인하세요. 읽음 표시는 agy-relay ack-inbox 로 합니다.")
    return 0


def _cmd_watch(args: argparse.Namespace) -> int:
    workspace = Path(args.workspace).resolve()
    config = load_config(workspace)
    if not auto_sync_allowed(workspace, config):
        print("자동 동기화가 승인되지 않았습니다. 설정 검토 후 auto-sync --enable 을 사용하세요.", file=sys.stderr)
        return 2
    debounce = args.debounce if args.debounce is not None else config.watch_debounce_seconds
    print(
        f"[agy-relay] 감시 시작: {workspace} "
        f"(backend={config.backend}, poll={args.interval}s, debounce={debounce}s)"
    )
    print("중지하려면 Ctrl+C를 누르세요.")

    def _on_sync(result) -> None:
        print(f"[agy-relay] 자동 동기화: {result.action} - {result.message}")

    try:
        run_watch_loop(
            workspace,
            config,
            poll_interval=args.interval,
            debounce_seconds=debounce,
            on_sync=_on_sync,
        )
    except KeyboardInterrupt:
        print("\n[agy-relay] 감시를 종료했습니다.")
    except StorageBackendError as exc:
        print(f"[오류] {exc}", file=sys.stderr)
        return 1
    return 0


def _cmd_auto_sync(args: argparse.Namespace) -> int:
    workspace = Path(args.workspace).resolve()
    approval = approval_path(workspace)
    if args.disable:
        approval.unlink(missing_ok=True)
        print("자동 동기화 승인을 해제했습니다.")
        return 0
    if not config_exists(workspace):
        raise ValueError("먼저 프로젝트를 초기화하세요.")
    config = load_config(workspace)
    private_write(approval, approval_digest(config))
    if hint := _context_hint(config):
        print(f"[안내] {hint}")
    print(f"현재 설정으로 자동 동기화를 승인했습니다. {config.collection_settings()}")
    return 0


def _cmd_ack_inbox(args: argparse.Namespace) -> int:
    workspace = Path(args.workspace).resolve()
    _, digest = read_pending_inbox(workspace)
    if digest:
        state = load_sync_state(workspace)
        state.last_reviewed_inbox_hash = digest
        save_sync_state(workspace, state)
        print("현재 로컬 인박스를 읽음으로 표시했습니다.")
    else:
        print("새 인박스 내용이 없습니다.")
    return 0


def _cmd_status(args: argparse.Namespace) -> int:
    workspace = Path(args.workspace).resolve()
    initialized = config_exists(workspace)
    config = load_config(workspace)
    state = load_sync_state(workspace)
    pending_text, _ = read_pending_inbox(workspace)

    hooks_file = workspace / ".agents" / "hooks.json"
    hooks_installed = False
    if hooks_file.is_file():
        try:
            hooks_data = json.loads(hooks_file.read_text(encoding="utf-8"))
            hooks_installed = HOOK_ENTRY_NAME in hooks_data
        except json.JSONDecodeError:
            hooks_installed = False

    info = {
        "collection": config.collection_settings(),
        "context_roots": config.context_roots,
        "workspace": str(workspace),
        "initialized": initialized,
        "config_path": str(get_config_path(workspace)),
        "project_name": config.project_name,
        "backend": config.backend,
        "drive_folder": f"{config.drive_root_folder}/{config.project_name}",
        "hooks_installed": hooks_installed,
        "last_push_at": state.last_push_at or "(없음)",
        "last_pull_at": state.last_pull_at or "(없음)",
        "last_termination_reason": state.last_termination_reason or "(없음)",
        "has_pending_inbox": bool(pending_text),
        "auto_sync_allowed": auto_sync_allowed(workspace, config),
    }

    if args.json:
        print(json.dumps(info, ensure_ascii=False, indent=2))
        return 0

    print(f"agy-relay v{__version__} 상태")
    for k, v in info.items():
        print(f"  - {k}: {v}")
    return 0


def _cmd_doctor(args: argparse.Namespace) -> int:
    workspace = Path(args.workspace).resolve()
    config = load_config(workspace)
    initialized = config_exists(workspace)

    pkgs = {
        "googleapiclient": bool(importlib.util.find_spec("googleapiclient")),
        "google_auth_oauthlib": bool(importlib.util.find_spec("google_auth_oauthlib")),
        "google_genai": bool(importlib.util.find_spec("google") and importlib.util.find_spec("google.genai")),
        "watchdog": bool(importlib.util.find_spec("watchdog")),
    }

    cred_path = expand_user_path(config.credentials_path)
    token_path = expand_user_path(config.token_path)
    plugin_manifest = workspace / ".agents" / "plugins" / "agy-relay" / "plugin.json"
    hooks_file = workspace / ".agents" / "hooks.json"

    recommendations: list[str] = []
    if hint := _context_hint(config):
        recommendations.append(hint)
    if config.backend == "google_drive":
        if not (pkgs["googleapiclient"] and pkgs["google_auth_oauthlib"]):
            recommendations.append("pip install -e .  # Google Drive API 의존성 설치")
        if not cred_path.is_file():
            recommendations.append(
                f"Google Cloud Console에서 OAuth 데스크톱 클라이언트 JSON을 받아 {cred_path}에 두거나 "
                "`agy-relay auth --credentials /경로/client_secret.json` 실행"
            )
        elif not token_path.is_file():
            recommendations.append("agy-relay auth  # 최초 1회 Google Drive OAuth 로그인")
    if not initialized:
        recommendations.append("agy-relay init --install-hooks  # 현재 프로젝트 초기화")

    report = {
        "collection": config.collection_settings(),
        "context_roots": config.context_roots,
        "auto_sync_allowed": auto_sync_allowed(workspace, config),
        "python_version": sys.version.split()[0],
        "workspace": str(workspace),
        "initialized": initialized,
        "backend": config.backend,
        "packages": pkgs,
        "credentials_path": str(cred_path),
        "credentials_exists": cred_path.is_file(),
        "token_path": str(token_path),
        "token_exists": token_path.is_file(),
        "workspace_hooks_exists": hooks_file.is_file(),
        "workspace_plugin_exists": plugin_manifest.is_file(),
        "ready_for_google_drive": bool(
            pkgs["googleapiclient"] and pkgs["google_auth_oauthlib"] and token_path.is_file()
        ),
        "ready_for_local_mirror": True,
        "recommendations": recommendations,
    }

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0

    print(f"agy-relay v{__version__} 환경 진단 (doctor)")
    print(f"  - 수집 옵션: {report['collection']}")
    print(f"  - 자동 동기화 승인: {report['auto_sync_allowed']}")
    print(f"  - Python: {report['python_version']}")
    print(f"  - 워크스페이스 초기화: {'OK' if initialized else '미초기화'} (backend={config.backend})")
    print(
        f"  - Google Drive 패키지: "
        f"{'OK' if (pkgs['googleapiclient'] and pkgs['google_auth_oauthlib']) else '미설치'}"
    )
    print(f"  - Gemini AI 요약 패키지(google-genai): {'OK' if pkgs['google_genai'] else '미설치(선택)'}")
    print(f"  - OAuth 클라이언트 시크릿: {'OK' if report['credentials_exists'] else '없음'} ({cred_path})")
    print(f"  - OAuth 인증 토큰: {'OK' if report['token_exists'] else '없음'} ({token_path})")
    print(f"  - 워크스페이스 플러그인: {'OK' if report['workspace_plugin_exists'] else '없음'}")
    print(f"  - 워크스페이스 훅: {'OK' if report['workspace_hooks_exists'] else '없음'}")

    if recommendations:
        print("\n[권장 다음 단계]")
        for idx, rec in enumerate(recommendations, start=1):
            print(f"  {idx}. {rec}")
    else:
        print("\n[완료] Google Drive 연동 준비가 모두 끝났습니다!")
    return 0


def _cmd_install_hooks(args: argparse.Namespace) -> int:
    workspace = Path(args.workspace).resolve()
    hooks_path = install_antigravity_hooks(workspace, command_prefix=args.command_prefix)
    print(f"[agy-relay] Antigravity 훅 설치/업데이트 완료: {hooks_path}")
    return 0


def _cmd_install_plugin(args: argparse.Namespace) -> int:
    workspace = Path(args.workspace).resolve()
    target_dir = Path(args.target) if args.target else None
    dest_root, copied = install_plugin_bundle(
        scope=args.scope,
        workspace=workspace,
        target_dir=target_dir,
    )
    print(f"[agy-relay] Antigravity 플러그인 설치 완료: {dest_root}")
    for path in copied:
        print(f"  - {path.relative_to(dest_root).as_posix()}")
    print("Antigravity의 Customizations / Plugins 목록에서 'AGY Relay' 플러그인을 확인할 수 있습니다.")
    return 0


def _configure_utf8(stream: object) -> None:
    reconfigure = getattr(stream, "reconfigure", None)
    if callable(reconfigure):
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (OSError, ValueError):
            # Some redirected streams cannot be reconfigured after reading.
            pass


def _cmd_hook(args: argparse.Namespace) -> int:
    _configure_utf8(sys.stdin)
    raw_stdin = sys.stdin.read().strip() if not sys.stdin.isatty() else ""
    payload: dict = {}
    if raw_stdin:
        try:
            parsed = json.loads(raw_stdin)
            if isinstance(parsed, dict):
                payload = parsed
        except json.JSONDecodeError:
            payload = {}

    ws_override = Path(args.workspace).resolve() if args.workspace else None

    if args.event == "stop":
        response = handle_stop_hook(payload, workspace_override=ws_override)
    else:
        response = handle_session_start_hook(
            payload,
            workspace_override=ws_override,
            pull_remote=not args.no_remote_pull,
        )

    print(json.dumps(response, ensure_ascii=False))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="agy-relay",
        description="Google Drive 기반 Antigravity ↔ Gemini ↔ Google AI Studio 작업 컨텍스트 이어달리기 도구",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")

    sub = parser.add_subparsers(dest="command", required=True)
    register_setup(sub)

    # init
    p_init = sub.add_parser("init", help="현재 워크스페이스에 agy-relay 설정을 초기화합니다.")
    p_init.add_argument("--workspace", default=".", help="대상 워크스페이스 경로 (기본값: 현재 디렉토리)")
    p_init.add_argument("--name", default="", help="Google Drive에 표시할 프로젝트 이름")
    p_init.add_argument(
        "--backend",
        choices=["google_drive", "local_mirror"],
        default="google_drive",
        help="동기화 백엔드 (google_drive 또는 local_mirror)",
    )
    p_init.add_argument("--drive-folder", default="AI_Workspace_Handoff", help="Drive 루트 폴더명")
    p_init.add_argument(
        "--mirror-dir",
        default="",
        help="local_mirror 백엔드 사용 시 동기화 경로 (예: Google Drive 데스크톱 마운트 폴더)",
    )
    p_init.add_argument("--no-google-doc", action="store_true", help="Google Docs 변환 업로드를 비활성화합니다.")
    p_init.add_argument("--ai-summary", action="store_true", help="GEMINI_API_KEY가 있을 때 AI 압축 요약을 추가합니다.")
    p_init.add_argument("--install-hooks", action="store_true", help="Antigravity .agents/hooks.json도 함께 설치합니다.")
    p_init.add_argument("--preset", choices=["minimal", "handoff"], default="minimal",
                        help="handoff는 코드·대화·아티팩트 수집을 켭니다. 자동 전송은 별도 승인입니다.")
    p_init.add_argument("--context-root", action="append", default=[],
                        help="외부 대화·아티팩트에 허용할 전용 폴더 (반복 가능)")
    p_init.add_argument("--include-code", action="store_true", help="변경 코드와 Git diff 포함")
    p_init.add_argument("--include-conversation", action="store_true", help="대화, 마지막 요청, 오류 포함")
    p_init.add_argument("--include-artifacts", action="store_true", help="마크다운 아티팩트 포함")
    p_init.add_argument("--allow-auto-sync", action="store_true", help="현재 설정으로 훅과 watch의 자동 전송 승인")
    p_init.set_defaults(func=_cmd_init)

    # auth
    p_auth = sub.add_parser("auth", help="Google Drive OAuth 2.0 최초 인증을 수행합니다.")
    p_auth.add_argument("--workspace", default=".", help="워크스페이스 경로")
    p_auth.add_argument("--credentials", default="", help="Google OAuth client_secret.json 경로")
    p_auth.add_argument("--token", default="", help="발급된 토큰을 저장할 경로")
    p_auth.set_defaults(func=_cmd_auth)

    # push
    p_push = sub.add_parser("push", help="현재 작업 컨텍스트를 압축해 Google Drive로 업로드합니다.")
    p_push.add_argument("--workspace", default=".", help="워크스페이스 경로")
    p_push.add_argument("--note", default="", help="다음 AI 도구에 전달할 한 줄/단락 메모")
    p_push.add_argument("--transcript", default="", help="Antigravity transcript.jsonl 경로 (선택)")
    p_push.add_argument("--artifacts", default="", help="Antigravity 아티팩트 디렉토리 경로 (선택)")
    p_push.add_argument("--force", action="store_true", help="변경 사항이 없어도 강제로 업로드합니다.")
    p_push.add_argument("--snapshot", action="store_true", help="snapshots/ 폴더에 타임스탬프 백업을 함께 저장합니다.")
    p_push.add_argument("--tag", default="", help="스냅샷 파일명 태그 (예: quota, milestone)")
    p_push.add_argument("--json", action="store_true", help="결과를 JSON으로 출력합니다.")
    mode = p_push.add_mutually_exclusive_group()
    mode.add_argument("--preview", action="store_true", help="외부 요청 없이 요약 전 문서 JSON 출력")
    mode.add_argument("--approve", action="store_true", help="현재 내용 전송 및 설정된 AI 요약 승인")
    p_push.set_defaults(func=_cmd_push)

    # pull
    p_pull = sub.add_parser("pull", help="Google Drive 인박스 및 최신 핸드오프를 로컬로 가져옵니다.")
    p_pull.add_argument("--workspace", default=".", help="워크스페이스 경로")
    p_pull.add_argument("--json", action="store_true", help="결과를 JSON으로 출력합니다.")
    p_pull.set_defaults(func=_cmd_pull)

    # watch
    p_watch = sub.add_parser("watch", help="파일 변경을 감시하다 자동으로 Drive에 핸드오프를 동기화합니다.")
    p_watch.add_argument("--workspace", default=".", help="워크스페이스 경로")
    p_watch.add_argument("--interval", type=float, default=2.0, help="폴링 간격(초)")
    p_watch.add_argument("--debounce", type=float, default=None, help="변경 후 업로드 대기 시간(초)")
    p_watch.set_defaults(func=_cmd_watch)

    auto = sub.add_parser("auto-sync", help="현재 설정을 유지하며 자동 동기화 승인 관리")
    auto.add_argument("--workspace", default=".")
    consent = auto.add_mutually_exclusive_group(required=True)
    consent.add_argument("--enable", action="store_true", help="현재 설정에 대해 자동 동기화 승인")
    consent.add_argument("--disable", action="store_true", help="이 작업공간의 자동 동기화 승인 해제")
    auto.set_defaults(func=_cmd_auto_sync)

    ack = sub.add_parser("ack-inbox", help="검토한 로컬 인박스를 읽음으로 표시합니다.")
    ack.add_argument("--workspace", default=".")
    ack.set_defaults(func=_cmd_ack_inbox)

    # status
    p_status = sub.add_parser("status", help="현재 워크스페이스의 agy-relay 동기화 상태를 표시합니다.")
    p_status.add_argument("--workspace", default=".", help="워크스페이스 경로")
    p_status.add_argument("--json", action="store_true", help="결과를 JSON으로 출력합니다.")
    p_status.set_defaults(func=_cmd_status)

    # doctor
    p_doctor = sub.add_parser("doctor", help="Google Drive 연동 패키지·인증·플러그인 상태를 진단합니다.")
    p_doctor.add_argument("--workspace", default=".", help="워크스페이스 경로")
    p_doctor.add_argument("--json", action="store_true", help="결과를 JSON으로 출력합니다.")
    p_doctor.set_defaults(func=_cmd_doctor)

    # install-hooks
    p_hooks = sub.add_parser("install-hooks", help="Antigravity .agents/hooks.json을 설치하거나 업데이트합니다.")
    p_hooks.add_argument("--workspace", default=".", help="워크스페이스 경로")
    p_hooks.add_argument("--command-prefix", default=None, help="훅에서 실행할 단일 실행 파일 경로 (기본값: 현재 python -m agy_relay.cli)")
    p_hooks.set_defaults(func=_cmd_install_hooks)

    # install-plugin
    p_plugin = sub.add_parser(
        "install-plugin",
        help="패키지에 동봉된 Antigravity 플러그인(스킬 + 훅)을 전역 또는 워크스페이스에 설치합니다.",
    )
    p_plugin.add_argument(
        "--scope",
        choices=["global", "workspace"],
        default="global",
        help="설치 범위: global(~/.gemini/config/plugins/agy-relay) 또는 workspace(.agents/plugins/agy-relay)",
    )
    p_plugin.add_argument("--workspace", default=".", help="workspace 스코프일 때 대상 프로젝트 경로")
    p_plugin.add_argument("--target", default="", help="직접 설치 경로를 지정할 때 사용")
    p_plugin.set_defaults(func=_cmd_install_plugin)

    # hook
    p_hook = sub.add_parser("hook", help="Antigravity Lifecycle Hook 내부 엔트리포인트")
    p_hook.add_argument("event", choices=["stop", "session-start"], help="훅 이벤트 종류")
    p_hook.add_argument("--workspace", default="", help="대상 워크스페이스 경로")
    p_hook.add_argument("--no-remote-pull", action="store_true", help="SessionStart 시 원격 pull 없이 로컬 인박스만 확인")
    p_hook.set_defaults(func=_cmd_hook)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    # argparse can print help or exit before dispatching a command. Configure
    # real CLI streams early without changing callers' streams for main(argv).
    if argv is None:
        _configure_utf8(sys.stdout)
        _configure_utf8(sys.stderr)
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except (OSError, ValueError, StorageBackendError) as exc:
        print(f"[오류] {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
