# Changelog

## [0.1.0] - 2026-12-24

### Added
- **Google Drive 공유 컨텍스트 허브 엔진 (`agy-relay`)** 최초 릴리스
  - `collector.py`: Git 상태/diff, Antigravity `transcript.jsonl` (`user_input`, `planner_response`, `generic` 압축), 아티팩트, 최근 수정 파일 수집
  - `sanitizer.py`: `.env`/키 파일/바이너리/`*.egg-info` 제외 및 주요 API 키·토큰·Private Key 자동 `[REDACTED]` 마스킹
  - `compactor.py`: 토큰 예산 제어 핸드오프 문서(`HANDOFF_LATEST.md`, `context_bundle.md`, `state.json`) 및 선택적 Gemini 요약
  - `drive_sync.py`: `drive.file` 최소 권한 Google Drive API 백엔드(Google Docs 변환 + 동일 File ID 덮어쓰기 + 스냅샷 + 인박스 Pull) 및 `local_mirror` 백엔드
  - `watcher.py`: 파일 변경 감지 + 디바운스 자동 푸시 데몬
  - `hooks.py`: Antigravity `.agents/hooks.json` 자동 설치 및 `Stop` / `SessionStart` 훅 핸들러
  - `plugin_installer.py`: 패키지 내장 Antigravity 플러그인(`SKILL.md` + `hooks.json` + `logo.svg`)을 한 번에 설치하는 `agy-relay install-plugin` 커맨드
  - `cli.py`: `init`, `auth`, `push`, `pull`, `watch`, `status`, `doctor`, `install-hooks`, `install-plugin`, `hook` 커맨드
- GitHub Actions 크로스플랫폼 CI 및 PyPI Trusted Publishing 릴리스 워크플로우 추가
