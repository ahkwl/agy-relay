# agy-relay

**Google Drive를 공유 컨텍스트 버스(Shared Context Bus)로 활용하여 Antigravity ↔ Gemini 앱 ↔ Google AI Studio 간 작업 기록을 손실 없이 이어달리기(Handoff)하는 오픈소스 CLI & Antigravity 플러그인**입니다.

작업 도중 한 환경의 토큰·쿼터가 소진되거나 다른 AI 도구로 전환해야 할 때, 현재 워크스페이스의 Git 변경 사항·최근 대화 흐름·아티팩트·변경 코드를 **자동으로 시크릿 마스킹 및 압축**하여 Google Drive의 단일 문서(`HANDOFF_LATEST`)에 최신 상태로 유지합니다.

---

## 동작 흐름

```text
[Antigravity (로컬)]
   │  Stop Hook (턴 종료 / 토큰 예산 초과 시 자동 실행) 또는 `agy-relay push`
   ▼
[Google Drive / AI_Workspace_Handoff / <project-name>]
   ├── HANDOFF_LATEST (Google Doc)   ← Gemini 앱 · AI Studio 읽기 최적화 (동일 ID 덮어쓰기)
   ├── HANDOFF_LATEST.md             ← 에이전트·CLI 정밀 파싱용 원문 마크다운
   ├── context_bundle.md             ← 핵심 수정 파일 및 git diff 발췌 (토큰 예산 제어)
   ├── state.json                    ← 기계 판독용 메타데이터
   ├── inbox_from_web.md             ← 웹 Gemini / AI Studio 작업 결과를 로컬로 회수하는 인박스
   └── snapshots/                    ← 토큰 한도 도달 또는 수동 마일스톤 백업
   │
   ├─▶ [Gemini 앱]        "@Google Drive AI_Workspace_Handoff/<project>/HANDOFF_LATEST 읽고 이어서 진행해줘"
   └─▶ [Google AI Studio] Playground 입력창 왼쪽 아래 `⊕` → Google Drive → `HANDOFF_LATEST` 첨부
```

---

## 설치 (2줄로 CLI + Antigravity 플러그인 완료)

```bash
pipx install agy-relay          # 또는 uv tool install agy-relay / pip install agy-relay
agy-relay install-plugin        # ~/.gemini/config/plugins/agy-relay/에 스킬 + 훅 자동 설치
```

> 소스 저장소에서 직접 설치하는 경우:
> ```bash
> git clone https://github.com/ahkwl/agy-relay.git
> cd agy-relay
> pip install -e .
> agy-relay install-plugin
> ```

---

## 빠른 시작

### 0. 환경 진단
```bash
agy-relay doctor
```

### 방법 A. Google Drive API 직접 연동 (권장)

1. [Google Cloud Console](https://console.cloud.google.com/apis/library/drive.googleapis.com)에서 **Google Drive API**를 활성화합니다.
2. **Google 인증 플랫폼 > 대상(Audience)**에서 **테스트 사용자**에 본인 Google 이메일을 추가합니다.
   *(팁: 앱 이름에 `Google`, `Gemini`, `Drive` 등 상표명을 넣지 말고 `agy-relay`처럼 일반 이름을 사용하세요.)*
3. **클라이언트 > 클라이언트 만들기 > 데스크톱 앱**을 생성하고 **JSON 다운로드**를 받습니다.
4. 최초 1회 로그인 및 프로젝트 초기화:
   ```bash
   agy-relay auth --credentials ~/Downloads/client_secret.json
   agy-relay init --install-hooks
   agy-relay push --note "첫 번째 체크포인트"
   ```

### 방법 B. Google Drive 데스크톱 폴더 연동 (OAuth 설정 불필요 — 30초 시작)

Google Drive 데스크톱 앱이 로컬 폴더(예: `~/GoogleDrive`)에 동기화되고 있다면 OAuth 없이 바로 쓸 수 있습니다:

```bash
agy-relay init --backend local_mirror --mirror-dir ~/GoogleDrive --install-hooks
agy-relay push
```

---

## 다른 도구에서 이어달리기 & 복귀

1. **Gemini 앱 (웹/모바일)**
   > `@Google Drive AI_Workspace_Handoff/<프로젝트명>/HANDOFF_LATEST 읽고 다음 작업을 이어서 진행해줘`
2. **Google AI Studio**
   > 좌측 **EXPLORE → Playground** 화면에서 입력창 왼쪽 아래 **`⊕` 버튼 → Google Drive** 클릭 → `AI_Workspace_Handoff/<프로젝트명>/HANDOFF_LATEST`(필요 시 `context_bundle.md` 포함) 첨부 후 계속 진행
3. **Antigravity로 복귀**
   > 웹에서 정리한 결과·수정 지침을 같은 Drive 폴더의 `inbox_from_web.md`에 저장 → 로컬에서 `agy-relay pull` 실행 또는 새 Antigravity 세션을 시작하면 `SessionStart` 훅이 자동으로 내용을 주입합니다.

---

## 주요 커맨드

| 커맨드 | 설명 |
| :--- | :--- |
| `agy-relay doctor` | 패키지·OAuth 파일·토큰·플러그인·훅 상태 종합 진단 |
| `agy-relay install-plugin` | 내장 Antigravity 플러그인(`SKILL.md` + `hooks.json`)을 전역 또는 워크스페이스에 설치 |
| `agy-relay auth` | Google Drive OAuth 2.0 최초 로그인 (`drive.file` 최소 권한) |
| `agy-relay init --install-hooks` | 현재 프로젝트 초기화 및 `.agents/hooks.json` 설치 |
| `agy-relay push [--note ...]` | 마스킹·압축 후 Google Drive 업로드 (변경 없으면 자동 스킵, `--snapshot` 지원) |
| `agy-relay pull` | Google Drive 인박스(`inbox_from_web.md`) 및 최신 핸드오프 회수 |
| `agy-relay watch` | 워크스페이스 파일 변경 감지 + 디바운스 자동 푸시 데몬 |
| `agy-relay status` | 현재 프로젝트 동기화 상태 확인 |

---

## 보안 및 프라이버시

* **최소 권한(`drive.file`)**: `agy-relay`가 생성·관리하는 폴더 및 파일에만 접근합니다.
* **자동 제외 & 시크릿 마스킹**: `.env`, 키 파일(`*.pem`, `*.key`), `client_secret*.json`, 바이너리, `*.egg-info`는 업로드에서 자동 제외되며, 코드/로그 내 API 키·OAuth·JWT·Bearer 토큰은 전송 전 `[REDACTED]`로 치환됩니다. 자세한 내용은 [SECURITY.md](SECURITY.md)를 참조하세요.

## 라이선스

[MIT License](LICENSE)
