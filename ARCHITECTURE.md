# agy-relay 아키텍처 설계서

## 1. 목적 및 핵심 개념

`agy-relay`는 **Antigravity · Gemini 앱(웹/모바일) · Google AI Studio · Gemini API CLI** 사이에서 작업 도중 토큰/쿼터가 소진되거나 도구를 전환해야 할 때, **Google Drive를 공유 컨텍스트 버스(Shared Context Bus)**로 활용하여 작업 맥락을 손실 없이 이어갈 수 있게 해주는 도구입니다.

### 왜 Google Drive 허브인가?
* **Gemini 앱**: `@Google Drive` 확장으로 Google Docs/Markdown 문서를 직접 참조 가능
* **Google AI Studio**: `Insert from Drive`로 프롬프트/코드 컨텍스트 즉시 첨부 가능
* **Antigravity**: Lifecycle Hooks(`Stop`, `SessionStart`) 및 CLI를 통해 자동 Push/Pull 가능
* **NotebookLM / Gemini API**: Drive 문서를 소스로 추가하거나 Context Caching에 재사용 가능

---

## 2. 전체 데이터 흐름

```text
[로컬 워크스페이스 / Antigravity]
   │  트리거:
   │   - Antigravity `Stop` Hook (턴 종료 / MAX_TOKEN_BUDGET_EXCEEDED / ERROR)
   │   - 백그라운드 감시 (`agy-relay watch`)
   │   - 수동 명령 (`agy-relay push`)
   ▼
1. Collector (수집기)
   - Git 상태(브랜치, 최근 커밋, status, diff)
   - Antigravity transcript(.jsonl) 최근 대화 및 마지막 요청
   - Antigravity 아티팩트(.md) 요약
   - 프로젝트 주요 변경 파일 발췌
   ▼
2. Sanitizer (보안 마스킹 & 필터링)
   - .env, credentials, 키 파일, 바이너리 자동 제외
   - API 키(AIza..., sk-..., ghp_..., JWT, Bearer 등) 정규식 마스킹
   ▼
3. Compactor (표준 상태 압축기)
   - 지정된 문자/토큰 예산 내로 Canonical Handoff 문서 생성
   - (선택) Gemini 경량 모델로 구조화 요약 보강
   ▼
4. Storage Backend (Google Drive API / 로컬 미러 백엔드)
   - 콘텐츠 SHA-256 해시 비교로 변경 없을 시 불필요한 업로드 생략
   - 동일 File ID 덮어쓰기(Update-in-place)로 Drive 파일 난립 방지
   - Google Docs 변환 업로드 + 원문 Markdown(.md) 동시 유지
   - 토큰 한도 초과/마일스톤 시 `snapshots/` 폴더에 타임스탬프 백업
```

---

## 3. Google Drive 폴더 구조

```text
Google Drive/
└── AI_Workspace_Handoff/
    └── <project-name>/
        ├── HANDOFF_LATEST              (Google Doc — Gemini 앱 @Google Drive / AI Studio 최적화)
        ├── HANDOFF_LATEST.md           (Markdown — Antigravity / CLI / SDK 정밀 파싱용)
        ├── context_bundle.md           (핵심 변경 파일 및 git diff 발췌본)
        ├── state.json                  (기계 판독용 메타데이터: 브랜치, 해시, 종료 사유, 시각)
        ├── inbox_from_web.md           (웹 Gemini / AI Studio 작업 결과를 로컬로 회수하는 인박스)
        └── snapshots/
            └── 20261224_1610_quota.md  (토큰 한도 도달 또는 수동 스냅샷 아카이브)
```

---

## 4. Antigravity Lifecycle Hooks 연동 규격

`.agents/hooks.json`에 다음 두 훅을 설치하여 Antigravity와 네이티브로 연동합니다.

### 4.1 `Stop` Hook (자동 업로드)
* Antigravity 실행 루프가 종료될 때(`NO_TOOL_CALL`, `MAX_TOKEN_BUDGET_EXCEEDED`, `ERROR`, `MAX_INVOCATIONS` 등) `stdin`으로 전달되는 `transcriptPath`, `artifactDirectoryPath`, `cwd`, `terminationReason`, `lastUserInput`을 읽어 핸드오프 문서를 자동 갱신합니다.
* `MAX_TOKEN_BUDGET_EXCEEDED` 또는 `ERROR`로 종료된 경우 자동으로 `snapshots/` 백업까지 함께 남깁니다.
* 훅 실행 지연을 방지하기 위해 기본값은 짧은 타임아웃과 해시 기반 변경 감지(no-op 스킵)를 적용하며, 원격 업로드 시 비동기 백그라운드 모드(`--async-upload`)를 지원합니다.
* `stdout`에는 Antigravity `Stop` 훅 protojson 계약에 따라 `{"decision": "stop"}`을 반환하여 정상 종료를 방해하지 않습니다.

### 4.2 `SessionStart` Hook (복귀 시 인박스 자동 주입)
* 새 Antigravity 세션이 시작될 때 로컬에 동기화된 `inbox_from_web.md`(또는 최신 핸드오프 메모)에 미처리 내용이 있으면 `injectSteps`의 `systemMessage`로 자동 주입하여, 웹 Gemini/AI Studio에서 이어서 작업한 내용을 곧바로 이어받을 수 있습니다.

---

## 5. 모듈 구성

| 모듈 | 책임 |
| :--- | :--- |
| `models.py` | `HandoffState`, `CollectedContext`, `SyncResult` 등 표준 데이터 모델 |
| `config.py` | `.agy-relay/config.json` 및 `.agy-relay/sync_state.json` 로드/저장 |
| `sanitizer.py` | 민감 파일 제외 규칙 + 시크릿 패턴 탐지 및 `[REDACTED:...]` 마스킹 |
| `collector.py` | Git, Antigravity transcript(`.jsonl`), 아티팩트, 수정 파일 수집 |
| `compactor.py` | 토큰 예산 기반 마크다운(`HANDOFF_LATEST.md`, `context_bundle.md`) 렌더링 + 선택적 Gemini 요약 |
| `drive_sync.py` | `StorageBackend` 프로토콜, `GoogleDriveBackend`(OAuth2 + Docs 변환 + In-place Update), `LocalMirrorBackend`(오프라인/테스트용) |
| `watcher.py` | 폴링/Watchdog 기반 변경 감지 + 디바운스 자동 푸시 데몬 |
| `hooks.py` | `.agents/hooks.json` 생성·병합 및 `Stop` / `SessionStart` 훅 엔트리포인트 |
| `cli.py` | `init`, `auth`, `push`, `pull`, `watch`, `status`, `install-hooks`, `hook` 커맨드 |
