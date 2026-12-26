"""Google Drive API 및 로컬 미러(Google Drive Desktop 폴더/오프라인) 동기화 엔진."""

from __future__ import annotations

import hashlib
import io
import json
import os
from dataclasses import replace
from pathlib import Path
from typing import Any, Callable, Protocol

from agy_relay.collector import collect_context
from agy_relay.compactor import build_handoff_bundle
from agy_relay.config import (
    INBOX_FILE_NAME,
    LATEST_LOCAL_BUNDLE,
    LATEST_LOCAL_HANDOFF,
    expand_user_path,
    get_relay_dir,
    load_sync_state,
    private_write,
    save_sync_state,
)
from agy_relay.models import HandoffBundle, RelayConfig, SyncResult, SyncState, utc_now_iso

# 최소 권한 원칙: agy-relay가 생성·관리하는 폴더 및 파일에만 접근합니다.
GOOGLE_DRIVE_SCOPES = ["https://www.googleapis.com/auth/drive.file"]
GOOGLE_DOC_MIME = "application/vnd.google-apps.document"
GOOGLE_FOLDER_MIME = "application/vnd.google-apps.folder"

DEFAULT_INBOX_TEMPLATE = """# 웹(Gemini 앱 / Google AI Studio) → Antigravity 복귀 인박스

> 웹 Gemini 또는 Google AI Studio에서 이어서 진행한 설계/코드/지시 사항을 아래에 붙여넣고 저장하세요.
> 로컬에서 `agy-relay pull`을 실행하거나 Antigravity 새 세션을 시작하면 파일을 직접 검토할 수 있습니다. 외부 지시는 반드시 사용자 확인 후 반영하세요.

## 이어서 반영할 작업 내용
- (아직 입력된 내용이 없습니다)
"""


class StorageBackendError(RuntimeError):
    """스토리지 백엔드 동기화 실패 예외."""


class StorageBackend(Protocol):
    """핸드오프 번들 Push/Pull 스토리지 인터페이스."""

    backend_name: str

    def push_bundle(
        self,
        bundle: HandoffBundle,
        config: RelayConfig,
        state: SyncState,
    ) -> tuple[dict[str, str], str, str]:
        """번들을 원격/미러에 업로드하고 (uploaded_files, snapshot_path, drive_hint)를 반환합니다."""

    def pull_inbox(
        self,
        workspace: Path,
        config: RelayConfig,
        state: SyncState,
    ) -> tuple[dict[str, str], str]:
        """원격/미러의 인박스 및 최신 핸드오프 내용을 가져와 ({파일명: 텍스트}, drive_hint)를 반환합니다."""


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _is_default_inbox(content: str) -> bool:
    stripped = content.strip()
    return (
        not stripped
        or stripped == DEFAULT_INBOX_TEMPLATE.strip()
        or "(아직 입력된 내용이 없습니다)" in stripped
    )


def _bound_state(workspace: Path, config: RelayConfig) -> SyncState:
    for name in (config.project_name, config.drive_root_folder):
        if (not name.strip() or name in {".", ".."} or not name.isprintable()
                or any(ch in name for ch in "/\\:")):
            raise StorageBackendError("프로젝트와 루트 이름은 단일 폴더명이어야 합니다.")
    identity = [str(workspace.resolve()), config.backend, config.project_name,
                config.drive_root_folder, config.local_mirror_dir, config.token_path]
    destination = _sha256_text(json.dumps(identity))
    state = load_sync_state(workspace)
    return state if state.destination == destination else SyncState(destination=destination)


class LocalMirrorBackend:
    """로컬 디렉토리(예: Google Drive 데스크톱 마운트 폴더 또는 테스트 미러) 동기화 백엔드."""

    backend_name = "local_mirror"

    def __init__(self, mirror_root: Path) -> None:
        self.mirror_root = mirror_root.expanduser().resolve()

    def _project_dir(self, config: RelayConfig, state: SyncState, *, create: bool = False) -> Path:
        directory = self.mirror_root / config.drive_root_folder / config.project_name
        if directory.resolve() != directory or (directory / "snapshots").is_symlink():
            raise StorageBackendError("미러 폴더 경로를 확인하세요.")
        marker = directory / ".agy-relay-id"
        if marker.is_symlink():
            raise StorageBackendError("미러 식별자 경로가 올바르지 않습니다.")
        if marker.exists():
            if marker.read_text(encoding="utf-8") != state.destination:
                raise StorageBackendError("다른 프로젝트의 미러입니다. 다른 이름을 사용하세요.")
        elif directory.exists() and any(directory.iterdir()):
            raise StorageBackendError("식별자가 없는 기존 미러입니다. 새 프로젝트 이름을 사용하세요.")
        elif create:
            directory.mkdir(parents=True, exist_ok=True)
            with marker.open("x", encoding="utf-8") as stream:
                stream.write(state.destination)
        return directory

    def push_bundle(
        self,
        bundle: HandoffBundle,
        config: RelayConfig,
        state: SyncState,
    ) -> tuple[dict[str, str], str, str]:
        project_dir = self._project_dir(config, state, create=True)
        snapshots_dir = project_dir / "snapshots"
        project_dir.mkdir(parents=True, exist_ok=True)
        snapshots_dir.mkdir(parents=True, exist_ok=True)

        uploaded: dict[str, str] = {}

        handoff_path = project_dir / "HANDOFF_LATEST.md"
        private_write(handoff_path, bundle.handoff_markdown)
        uploaded["HANDOFF_LATEST.md"] = str(handoff_path)

        bundle_path = project_dir / "context_bundle.md"
        private_write(bundle_path, bundle.context_bundle_markdown)
        uploaded["context_bundle.md"] = str(bundle_path)

        state_path = project_dir / "state.json"
        private_write(state_path, bundle.state_json)
        uploaded["state.json"] = str(state_path)

        inbox_path = project_dir / INBOX_FILE_NAME
        if not inbox_path.exists():
            private_write(inbox_path, DEFAULT_INBOX_TEMPLATE)
            uploaded[INBOX_FILE_NAME] = str(inbox_path)

        snapshot_uploaded = ""
        if bundle.snapshot_name:
            snap_path = snapshots_dir / bundle.snapshot_name
            private_write(snap_path, bundle.handoff_markdown)
            snapshot_uploaded = str(snap_path)
            uploaded[f"snapshots/{bundle.snapshot_name}"] = snapshot_uploaded

        state.project_folder_id = str(project_dir)
        state.snapshots_folder_id = str(snapshots_dir)
        drive_hint = f"{config.drive_root_folder}/{config.project_name}/HANDOFF_LATEST.md ({handoff_path})"
        return uploaded, snapshot_uploaded, drive_hint

    def pull_inbox(
        self,
        workspace: Path,
        config: RelayConfig,
        state: SyncState,
    ) -> tuple[dict[str, str], str]:
        project_dir = self._project_dir(config, state)
        pulled: dict[str, str] = {}
        for name in (INBOX_FILE_NAME, "HANDOFF_LATEST.md", "state.json"):
            candidate = project_dir / name
            if candidate.is_file() and not candidate.is_symlink():
                pulled[name] = candidate.read_text(encoding="utf-8", errors="replace")
        drive_hint = str(project_dir)
        return pulled, drive_hint


def _import_google_drive_libs() -> tuple[Any, Any, Any, Any, Any, Any]:
    """Google Drive 선택적 의존성을 런타임에 로드합니다."""
    try:
        from google.auth.transport.requests import Request  # type: ignore[import-not-found]
        from google.oauth2.credentials import Credentials  # type: ignore[import-not-found]
        from google_auth_oauthlib.flow import InstalledAppFlow  # type: ignore[import-not-found]
        from googleapiclient.discovery import build  # type: ignore[import-not-found]
        from googleapiclient.http import (  # type: ignore[import-not-found]
            MediaIoBaseDownload,
            MediaIoBaseUpload,
        )
    except ImportError as exc:
        raise StorageBackendError(
            "Google Drive API 의존성이 설치되지 않았습니다. "
            "`pip install -e .` 실행 후 다시 시도하세요. "
            "(또는 Google Drive 데스크톱 폴더를 쓰는 경우 `--backend local_mirror`를 사용할 수 있습니다.)"
        ) from exc
    return Request, Credentials, InstalledAppFlow, build, MediaIoBaseDownload, MediaIoBaseUpload


def authenticate_google_drive(
    credentials_path: Path,
    token_path: Path,
    *,
    interactive: bool = True,
) -> Any:
    """Google Drive OAuth 2.0 인증을 수행하고 유효한 Credentials를 반환합니다."""
    Request, Credentials, InstalledAppFlow, _, _, _ = _import_google_drive_libs()

    if token_path.is_symlink() or (token_path.exists() and not token_path.is_file()):
        raise StorageBackendError("토큰 경로는 심볼릭 링크일 수 없습니다.")
    creds = None
    if token_path.is_file():
        creds = Credentials.from_authorized_user_file(str(token_path), GOOGLE_DRIVE_SCOPES)
        if os.name == "posix":
            token_path.chmod(0o600)

    if creds and creds.valid:
        return creds

    if creds and creds.expired and creds.refresh_token:
        creds.refresh(Request())
        token_path.parent.mkdir(parents=True, exist_ok=True)
        private_write(token_path, creds.to_json())
        return creds

    if not interactive:
        raise StorageBackendError(
            f"유효한 Google Drive 토큰이 없습니다 ({token_path}). 먼저 `agy-relay auth`를 실행하세요."
        )

    if not credentials_path.is_file():
        raise StorageBackendError(
            f"Google OAuth 클라이언트 시크릿 파일이 없습니다: {credentials_path}\n"
            "Google Cloud Console > APIs & Services > Credentials에서 데스크톱 앱 OAuth JSON을 다운로드한 뒤 "
            "`agy-relay auth --credentials /경로/client_secret.json`으로 인증하세요."
        )

    flow = InstalledAppFlow.from_client_secrets_file(str(credentials_path), GOOGLE_DRIVE_SCOPES)
    creds = flow.run_local_server(port=0)
    token_path.parent.mkdir(parents=True, exist_ok=True)
    private_write(token_path, creds.to_json())
    return creds


class GoogleDriveBackend:
    """Google Drive API v3 기반 자동 업로드/덮어쓰기 백엔드."""

    backend_name = "google_drive"

    def __init__(self, config: RelayConfig, *, service: Any | None = None, interactive_auth: bool = False) -> None:
        self.config = config
        self._service = service
        self._interactive_auth = interactive_auth

    def _get_service(self) -> tuple[Any, Any, Any]:
        _, _, _, build, MediaIoBaseDownload, MediaIoBaseUpload = _import_google_drive_libs()
        if self._service is None:
            creds = authenticate_google_drive(
                expand_user_path(self.config.credentials_path),
                expand_user_path(self.config.token_path),
                interactive=self._interactive_auth,
            )
            self._service = build("drive", "v3", credentials=creds, cache_discovery=False)
        return self._service, MediaIoBaseDownload, MediaIoBaseUpload

    def _find_child(self, service: Any, name: str, parent_id: str | None, mime_type: str | None = None) -> str:
        safe_name = name.replace("'", "\\'")
        clauses = [f"name = '{safe_name}'", "trashed = false"]
        if not parent_id:
            clauses.append("'root' in parents")
        if parent_id:
            clauses.append(f"'{parent_id}' in parents")
        if mime_type:
            clauses.append(f"mimeType = '{mime_type}'")
        query = " and ".join(clauses)
        res = (
            service.files()
            .list(q=query, spaces="drive", fields="nextPageToken,files(id, name)", pageSize=5)
            .execute()
        )
        files = res.get("files", [])
        if len(files) > 1 or res.get("nextPageToken"):
            raise StorageBackendError("Drive에 같은 이름의 대상이 여러 개 있습니다.")
        return str(files[0]["id"]) if files else ""

    def _ensure_folder(self, service: Any, name: str, parent_id: str | None, cached_id: str) -> str:
        existing = self._find_child(service, name, parent_id, mime_type=GOOGLE_FOLDER_MIME)
        if cached_id and cached_id != existing:
            raise StorageBackendError("Drive 폴더 위치가 변경되었습니다.")
        if existing:
            return existing
        meta: dict[str, Any] = {"name": name, "mimeType": GOOGLE_FOLDER_MIME}
        if parent_id:
            meta["parents"] = [parent_id]
        created = service.files().create(body=meta, fields="id").execute()
        return str(created["id"])

    def _project(self, service: Any, config: RelayConfig, state: SyncState, *, create: bool) -> str:
        root = state.root_folder_id
        fid = self._find_child(service, config.project_name, root, GOOGLE_FOLDER_MIME)
        if state.project_folder_id and state.project_folder_id != fid:
            raise StorageBackendError("Drive 프로젝트 위치가 변경되었습니다.")
        if fid:
            meta = service.files().get(fileId=fid, fields="appProperties").execute()
            if meta.get("appProperties", {}).get("relayId") != state.destination:
                raise StorageBackendError("프로젝트 식별자가 다르거나 없습니다. 새 이름을 사용하세요.")
        elif create:
            body = {"name": config.project_name, "parents": [root], "mimeType": GOOGLE_FOLDER_MIME,
                    "appProperties": {"relayId": state.destination}}
            fid = service.files().create(body=body, fields="id").execute()["id"]
        return fid

    def _upsert_text_file(
        self,
        service: Any,
        media_upload_cls: Any,
        *,
        name: str,
        parent_id: str,
        content: str,
        source_mime: str,
        target_mime: str,
        cached_file_id: str = "",
    ) -> str:
        file_id = self._find_child(service, name, parent_id, mime_type=target_mime)
        if cached_file_id and file_id != cached_file_id:
            raise StorageBackendError("Drive 파일 위치 또는 형식이 변경되었습니다.")
        media = media_upload_cls(
            io.BytesIO(content.encode("utf-8")),
            mimetype=source_mime,
            resumable=False,
        )
        if file_id:
            updated = service.files().update(fileId=file_id, media_body=media, fields="id").execute()
            return str(updated["id"])

        meta = {"name": name, "parents": [parent_id], "mimeType": target_mime}
        created = service.files().create(body=meta, media_body=media, fields="id").execute()
        return str(created["id"])

    def push_bundle(
        self,
        bundle: HandoffBundle,
        config: RelayConfig,
        state: SyncState,
    ) -> tuple[dict[str, str], str, str]:
        service, _, MediaIoBaseUpload = self._get_service()

        state.root_folder_id = self._ensure_folder(
            service, config.drive_root_folder, None, state.root_folder_id
        )
        state.project_folder_id = self._project(service, config, state, create=True)
        state.snapshots_folder_id = self._ensure_folder(
            service, "snapshots", state.project_folder_id, state.snapshots_folder_id
        )

        uploaded: dict[str, str] = {}

        # 1. Google Docs 버전 (Gemini 앱 @Google Drive / AI Studio 최적화)
        if config.upload_google_doc:
            doc_id = self._upsert_text_file(
                service,
                MediaIoBaseUpload,
                name="HANDOFF_LATEST",
                parent_id=state.project_folder_id,
                content=bundle.handoff_markdown,
                source_mime="text/markdown",
                target_mime=GOOGLE_DOC_MIME,
                cached_file_id=state.file_ids.get("HANDOFF_LATEST", ""),
            )
            state.file_ids["HANDOFF_LATEST"] = doc_id
            uploaded["HANDOFF_LATEST (Google Doc)"] = f"https://docs.google.com/document/d/{doc_id}/edit"

        # 2. 원문 Markdown & 코드 번들 & state.json (동일 File ID 덮어쓰기)
        text_targets = [
            ("HANDOFF_LATEST.md", bundle.handoff_markdown, "text/markdown"),
            ("context_bundle.md", bundle.context_bundle_markdown, "text/markdown"),
            ("state.json", bundle.state_json, "application/json"),
        ]
        for fname, text, mime in text_targets:
            fid = self._upsert_text_file(
                service,
                MediaIoBaseUpload,
                name=fname,
                parent_id=state.project_folder_id,
                content=text,
                source_mime=mime,
                target_mime=mime,
                cached_file_id=state.file_ids.get(fname, ""),
            )
            state.file_ids[fname] = fid
            uploaded[fname] = f"https://drive.google.com/file/d/{fid}/view"

        # 3. 복귀용 인박스 문서가 없으면 기본 템플릿 생성
        if not state.file_ids.get(INBOX_FILE_NAME):
            existing_inbox = self._find_child(service, INBOX_FILE_NAME, state.project_folder_id,
                                              GOOGLE_DOC_MIME if config.upload_google_doc else "text/markdown")
            if existing_inbox:
                state.file_ids[INBOX_FILE_NAME] = existing_inbox
            else:
                inbox_id = self._upsert_text_file(
                    service,
                    MediaIoBaseUpload,
                    name=INBOX_FILE_NAME,
                    parent_id=state.project_folder_id,
                    content=DEFAULT_INBOX_TEMPLATE,
                    source_mime="text/markdown",
                    target_mime=GOOGLE_DOC_MIME if config.upload_google_doc else "text/markdown",
                )
                state.file_ids[INBOX_FILE_NAME] = inbox_id
                uploaded[INBOX_FILE_NAME] = f"https://drive.google.com/file/d/{inbox_id}/view"

        # 4. 필요 시 타임스탬프 스냅샷 저장
        snapshot_uploaded = ""
        if bundle.snapshot_name:
            snap_id = self._upsert_text_file(
                service,
                MediaIoBaseUpload,
                name=bundle.snapshot_name,
                parent_id=state.snapshots_folder_id,
                content=bundle.handoff_markdown,
                source_mime="text/markdown",
                target_mime="text/markdown",
            )
            snapshot_uploaded = f"https://drive.google.com/file/d/{snap_id}/view"
            uploaded[f"snapshots/{bundle.snapshot_name}"] = snapshot_uploaded

        drive_hint = (
            f"@Google Drive {config.drive_root_folder}/{config.project_name}/HANDOFF_LATEST"
        )
        return uploaded, snapshot_uploaded, drive_hint

    def _download_file_text(self, service: Any, download_cls: Any, file_id: str) -> str:
        meta = service.files().get(fileId=file_id, fields="mimeType").execute()
        mime = meta.get("mimeType", "")
        if mime == GOOGLE_DOC_MIME:
            request = service.files().export_media(fileId=file_id, mimeType="text/plain")
        else:
            request = service.files().get_media(fileId=file_id)
        buf = io.BytesIO()
        downloader = download_cls(buf, request)
        done = False
        while not done:
            _, done = downloader.next_chunk()
        return buf.getvalue().decode("utf-8", errors="replace")

    def pull_inbox(
        self,
        workspace: Path,
        config: RelayConfig,
        state: SyncState,
    ) -> tuple[dict[str, str], str]:
        service, MediaIoBaseDownload, _ = self._get_service()

        root = self._find_child(service, config.drive_root_folder, None, GOOGLE_FOLDER_MIME)
        if state.root_folder_id and state.root_folder_id != root:
            raise StorageBackendError("Drive 루트 폴더 위치가 변경되었습니다.")
        state.root_folder_id = root
        state.project_folder_id = self._project(service, config, state, create=False) if root else ""

        pulled: dict[str, str] = {}
        if state.project_folder_id:
            types = {
                INBOX_FILE_NAME: GOOGLE_DOC_MIME if config.upload_google_doc else "text/markdown",
                "HANDOFF_LATEST.md": "text/markdown",
                "state.json": "application/json",
            }
            for name, mime in types.items():
                fid = self._find_child(service, name, state.project_folder_id, mime)
                if state.file_ids.get(name) and state.file_ids[name] != fid:
                    raise StorageBackendError("Drive 파일 위치가 변경되었습니다.")
                if fid:
                    state.file_ids[name] = fid
                    pulled[name] = self._download_file_text(service, MediaIoBaseDownload, fid)

        drive_hint = f"{config.drive_root_folder}/{config.project_name}"
        return pulled, drive_hint


def create_backend(config: RelayConfig, workspace: Path) -> StorageBackend:
    """설정에 맞는 스토리지 백엔드 인스턴스를 생성합니다."""
    if config.backend == "local_mirror":
        if config.local_mirror_dir:
            mirror_root = expand_user_path(config.local_mirror_dir)
        else:
            mirror_root = get_relay_dir(workspace) / "mirror"
        return LocalMirrorBackend(mirror_root)
    if config.backend == "google_drive":
        return GoogleDriveBackend(config)
    raise StorageBackendError(f"지원하지 않는 백엔드입니다: {config.backend}")


def push_handoff(
    workspace: Path,
    config: RelayConfig,
    *,
    backend: StorageBackend | None = None,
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
    preview: bool = False,
    force: bool = False,
    force_snapshot: bool = False,
    snapshot_tag: str = "",
) -> SyncResult:
    """워크스페이스 상태를 수집·압축하고 변경 시 스토리지 백엔드에 업로드합니다."""
    workspace = workspace.resolve()
    relay_dir = get_relay_dir(workspace)
    state = _bound_state(workspace, config)

    collection = config.collection_settings()
    summary_enabled = config.use_ai_summary is True
    if preview:
        config = replace(config, use_ai_summary=False)
    warnings: list[str] = []
    context = collect_context(
        workspace,
        config,
        source_tool=source_tool,
        model_name=model_name,
        conversation_id=conversation_id,
        termination_reason=termination_reason,
        error_message=error_message,
        last_user_input=last_user_input,
        transcript_path=transcript_path,
        artifact_dir=artifact_dir,
        manual_note=manual_note,
        warn=warnings.append if preview else warn,
    )
    bundle = build_handoff_bundle(
        context,
        config,
        force_snapshot=force_snapshot,
        snapshot_tag=snapshot_tag,
    )

    if preview:
        data = {"warnings": warnings, "collection": collection, "context_roots": config.context_roots,
                "included": {"snippets": len(context.file_snippets), "turns": len(context.recent_turns),
                             "artifacts": len(context.artifacts)},
                "ai_summary_on_approval": summary_enabled, "backend": config.backend,
                "root": config.drive_root_folder,
                "project": config.project_name, "mirror": config.local_mirror_dir,
                "handoff": bundle.handoff_markdown, "code": bundle.context_bundle_markdown,
                "state": json.loads(bundle.state_json), "snapshot": bundle.snapshot_name}
        return SyncResult(action="preview", backend=config.backend,
                          message=json.dumps(data, ensure_ascii=False, indent=2))

    # 로컬 캐시는 항상 최신으로 유지 (오프라인 복구 및 빠른 확인용)
    private_write(relay_dir / LATEST_LOCAL_HANDOFF, bundle.handoff_markdown)
    private_write(relay_dir / LATEST_LOCAL_BUNDLE, bundle.context_bundle_markdown)

    if not force and not bundle.snapshot_name and state.last_content_hash == bundle.content_hash:
        return SyncResult(
            action="skipped",
            backend=backend.backend_name if backend else config.backend,
            content_hash=bundle.content_hash,
            message="이전 업로드 이후 변경 사항이 없어 업로드를 생략했습니다.",
        )

    active_backend = backend or create_backend(config, workspace)
    uploaded_files, snapshot_uploaded, drive_hint = active_backend.push_bundle(bundle, config, state)

    state.last_content_hash = bundle.content_hash
    state.last_push_at = utc_now_iso()
    if termination_reason:
        state.last_termination_reason = termination_reason
    save_sync_state(workspace, state)

    return SyncResult(
        action="pushed",
        backend=active_backend.backend_name,
        content_hash=bundle.content_hash,
        uploaded_files=uploaded_files,
        snapshot_uploaded=snapshot_uploaded,
        drive_hint=drive_hint,
        message=f"핸드오프 문서 {len(uploaded_files)}개를 동기화했습니다.",
    )


def pull_handoff(
    workspace: Path,
    config: RelayConfig,
    *,
    backend: StorageBackend | None = None,
) -> SyncResult:
    """Google Drive(또는 로컬 미러)에서 최신 인박스와 핸드오프 문서를 로컬로 내려받습니다."""
    workspace = workspace.resolve()
    relay_dir = get_relay_dir(workspace)
    state = _bound_state(workspace, config)

    active_backend = backend or create_backend(config, workspace)
    pulled_map, drive_hint = active_backend.pull_inbox(workspace, config, state)

    pulled_files: list[str] = []
    for name, content in pulled_map.items():
        dest = relay_dir / name
        private_write(dest, content)
        pulled_files.append(str(dest))
        if name == INBOX_FILE_NAME and not _is_default_inbox(content):
            state.last_inbox_hash = _sha256_text(content)

    state.last_pull_at = utc_now_iso()
    save_sync_state(workspace, state)

    return SyncResult(
        action="pulled",
        backend=active_backend.backend_name,
        pulled_files=pulled_files,
        drive_hint=drive_hint,
        message=f"원격에서 파일 {len(pulled_files)}개를 가져왔습니다.",
    )


def read_pending_inbox(workspace: Path) -> tuple[str, str]:
    """로컬에서 검토할 외부 자료와 본문 해시를 반환합니다."""
    relay_dir = get_relay_dir(workspace)
    inbox_path = relay_dir / INBOX_FILE_NAME
    if inbox_path.is_symlink() or not inbox_path.is_file():
        return "", ""

    content = inbox_path.read_text(encoding="utf-8", errors="replace")
    if _is_default_inbox(content):
        return "", ""

    inbox_hash = _sha256_text(content)
    state = load_sync_state(workspace)
    if state.last_reviewed_inbox_hash == inbox_hash:
        return "", ""

    return content.strip(), inbox_hash
