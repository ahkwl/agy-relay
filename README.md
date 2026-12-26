# agy-relay

**Google Drive를 공유 컨텍스트 버스(Shared Context Bus)로 활용하여 Antigravity ↔ Gemini 앱 ↔ Google AI Studio 간 작업 기록을 손실 없이 이어달리기(Handoff)하는 오픈소스 CLI & Antigravity 플러그인**입니다.

프로젝트 메타데이터와 직접 작성한 메모를 Google Drive 또는 로컬 미러에 저장해 다른 도구에서 작업을 이어갈 수 있습니다. 코드, 대화, 아티팩트는 각각 선택할 수 있습니다.

---

## 동작 흐름

```text
[Antigravity (로컬)]
   │  승인된 Stop Hook 또는 `agy-relay push --approve`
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

## 설치와 초기 설정 (0.1.2 개발 버전)

Python 3.11 이상과 Antigravity CLI가 필요합니다. 현재 PyPI의 0.1.1에는 `setup`과 `uninstall`이 없습니다. 0.1.2 소스가 있는 폴더에서 다음 명령을 실행하세요.

```bash
pipx install .                 # 또는 활성화된 가상환경에서 pip install .
agy-relay setup
```

배포 후에는 `pipx install agy-relay` 또는 `pip install agy-relay`로 설치할 수 있습니다. 새 터미널에서도 `agy`, `agy-relay`, `agy-relay-onboard` 세 명령이 PATH에 있어야 합니다. 가상환경을 쓴다면 매번 활성화하세요.

1. `setup`이 감지한 실행 파일과 셸 프로필, 전역 플러그인 위치를 확인하고 동의하세요. 기본 응답은 취소입니다.
2. 처음이라면 아래 **방법 A**의 1~3단계에 따라 Google Drive API를 켜고 데스크톱 앱 OAuth JSON을 발급하세요. 경로를 입력하거나 `agy-relay setup --credentials ~/Downloads/client_secret.json`을 실행한 뒤 브라우저에서 로그인하세요. 기존 기본 토큰은 재사용합니다. 인증을 미루려면 `--skip-auth`로 설치한 뒤 `agy-relay auth --credentials 파일경로`를 실행하세요.
3. 전역 플러그인과 셸 함수가 설치됩니다. 활성화 확인에 실패하면 `agy plugin list`와 Antigravity의 플러그인 설정을 확인한 뒤 다시 실행하세요. 새 터미널을 열어 적용하세요.

기본 프로필은 Bash의 `~/.bashrc`, Zsh의 `~/.zshrc`, PowerShell의 현재 사용자용 `Microsoft.PowerShell_profile.ps1`입니다. Windows 기본 Documents 폴더와 Linux·macOS 기본 경로를 지원합니다. 로그인 Bash가 `.bashrc`를 읽지 않거나 프로필 경로를 변경한 경우 셸 설정을 확인하세요. 자동 감지가 다르면 `--shell bash`, `zsh`, `pwsh` 또는 `powershell`로 지정하세요. 한 번에 한 셸을 관리합니다.

### 설정 복구

```bash
agy-relay uninstall
```

- 설치 전 파일은 `~/.config/agy-relay/setup.json`에 보관됩니다. 셸 프로필 내용이 포함될 수 있으므로 공유하지 마세요.
- 여러 번 실행해도 함수나 백업이 중복되지 않습니다. 기존 수동 연동 함수는 유지합니다. 셸을 바꾸려면 먼저 복구한 뒤 설정하세요.
- 복구하면 관리 블록을 제거하고 이전 플러그인 파일을 복원합니다. 블록 바깥의 편집은 유지합니다. 관리 블록이나 플러그인 파일이 변경됐다면 복구를 중단하고 백업을 남깁니다. 새 터미널에서 결과를 확인하세요.
- 패키지, Google 로그인 정보, 프로젝트 설정과 승인, 기존 수동 훅은 유지됩니다. 전송도 중단하려면 각 프로젝트에서 `agy-relay auto-sync --disable`을 실행하세요. 패키지까지 제거하려면 복구 후 설치에 사용한 도구로 삭제하세요.
- 두 명령의 `--yes`는 설치 또는 복구 확인만 생략합니다. 프로젝트 자동 전송은 별도로 승인해야 합니다.

## 빠른 시작

### 처음 실행할 때 자동 동기화 선택하기

프로젝트 루트에서 인자 없이 `agy`를 실행하세요. 현재 폴더의 실제 경로를 기준으로 선택을 저장합니다. 홈과 그 상위 폴더, 기존 `.agy-relay` 폴더, 인자가 있는 명령과 비대화형 실행은 건너뜁니다.

- **y**를 입력하면 폴더명으로 Google Drive 프로젝트를 설정하고 변경 코드·Git diff·대화·아티팩트 자동 전송을 승인합니다. CLI와 IDE의 `~/.gemini/{antigravity-cli,antigravity}/brain` 두 경로를 허용합니다. 다른 프로젝트의 세션도 이 경로에 있으므로 신뢰하는 프로젝트에서만 승인하세요. 범위를 좁히려면 거절한 뒤 아래 수동 설정을 이용하세요.
- **n 또는 Enter**를 입력하면 프로젝트에 파일을 만들지 않고 홈에 거절을 기억합니다. 다시 선택하려면 해당 폴더에서 `agy-relay-onboard --retry`를 실행하세요.
- 기존 승인 해제는 `agy-relay auto-sync --disable`, 설정 변경 후 재승인은 `agy-relay auto-sync --enable`을 사용하세요. 전역 플러그인을 쓰는 경우 중복 실행을 피하려면 워크스페이스 훅을 추가하지 마세요.


### 수집 범위 선택

기본값인 `minimal`은 메타데이터와 직접 작성한 메모를 공유합니다. 아래 빠른 시작은 코드와 작업 맥락을 함께 전달하는 `--preset handoff`를 사용합니다. 이 옵션은 `--include-code --include-conversation --include-artifacts`와 같습니다. 세 옵션 중 원하는 것만 지정할 수도 있습니다. Gemini 요약과 자동 동기화는 별도로 켜야 합니다.

- `init`은 설정을 새로 씁니다. 기존 프로젝트라면 아래 전환 절차를 먼저 읽으세요.
- `push --preview`는 외부 요청이나 캐시 갱신 없이 JSON을 출력합니다. `collection`에서 수집 설정을, `included`에서 실제 발췌 파일·대화·아티팩트 개수를 확인하세요. `push --approve`는 현재 자료를 다시 수집하므로 파일이나 설정이 바뀌면 재검토하세요. `--ai-summary`를 별도로 켜면 승인 시 Gemini에도 일부 자료가 전송되고 미리보기에는 요약이 포함되지 않습니다.
- 수동 실행 시 대화와 아티팩트는 `push --preview --transcript session.jsonl --artifacts notes`처럼 경로를 넘겨야 합니다. 승인할 때도 동일한 경로를 사용하세요. 자동 훅은 입력 데이터에서 경로를 받습니다. 워크스페이스 외부에 있는 자료는 초기화할 때 전용 디렉터리를 `--context-root "/경로/세션폴더"`로 추가해야 합니다. 여러 번 지정할 수 있습니다. 홈 전체를 허용하지 마세요.
- 훅 설치만으로는 전송되지 않습니다. `status`와 `doctor`로 설정을 확인하고 신뢰하는 작업공간에서만 `auto-sync --enable`로 자동 동기화를 승인하세요. 승인 후에는 개별 미리보기 없이 전송됩니다. `auto-sync --disable`로 해제할 수 있습니다.

### Antigravity 대화와 아티팩트가 0건이면

`--preset handoff`는 수집 항목을 선택합니다. 외부 폴더는 별도로 허용해야 합니다. Stop 훅이 넘기는 `transcriptPath`와 `artifactDirectoryPath`의 실제 위치를 확인하세요. 아래 경로는 예시입니다. 실제 세션의 전용 폴더로 바꾸고 서로 다른 폴더면 `--context-root`를 반복하세요.

```bash
# 새 프로젝트에서만 실행합니다. 실제 세션 ID를 사용하세요.
SESSION_DIR="$HOME/.gemini/antigravity/brain/<conversation-id>"
agy-relay init --preset handoff --install-hooks --context-root "$SESSION_DIR"
agy-relay doctor
agy-relay push --preview --transcript "$SESSION_DIR/transcript.jsonl" --artifacts "$SESSION_DIR"
```

기존 프로젝트는 `init`을 다시 실행하지 않고 `.agy-relay/config.json`의 `context_roots` 배열에 해당 절대 경로를 등록합니다. `push --preview`의 `warnings`와 `included`를 확인하고 자동 전송을 원할 경우에만 `agy-relay auto-sync --enable`로 다시 승인하세요. 승인된 Stop 훅이 경로를 차단하면 `.agy-relay/hook_errors.log`에 입력 필드와 사유만 남깁니다. 차단된 자료를 제외한 나머지는 동기화될 수 있습니다.

아티팩트 폴더가 프로젝트 루트와 같으면 Git 변경 내역과 발췌에 포함된 문서를 아티팩트에서 중복 수집하지 않습니다. 아티팩트 수집을 끈 경우 루트의 미추적 Markdown은 제외하고 Git이 추적하는 문서의 변경 사항은 유지합니다.

### 이전 버전에서 전환하기

1. 기존 `.agy-relay/config.json`을 백업하고 `agy-relay auto-sync --disable`로 자동 동기화를 멈춥니다. 새로 추가한 옵션 때문에 이전 승인은 다시 확인해야 합니다.
2. 식별자가 없는 기존 Drive 폴더나 미러는 자동으로 인수하지 않습니다. 기존 설정에서 `project_name`만 새로운 고유 이름으로 바꾸면 나머지 옵션을 유지할 수 있습니다. 이전 파일과 스냅샷은 그대로 남습니다. 새 폴더에 공유 권한을 부여하기 전에 대상과 전송 내용을 확인하세요.
3. 기존 설정에서 필요한 `include_code`, `include_conversation`, `include_artifacts`를 JSON 불리언으로 지정하세요. 외부 자료 폴더가 필요하면 `context_roots`에 절대 경로 문자열 배열을 지정하세요. `extra_exclude_globs`도 문자열 배열입니다.
4. 과거 워크스페이스 경로를 참조하는 가상환경은 현재 위치에서 새로 설치해야 합니다. 정상 동작하는 환경에서 기존 설치 방식에 맞춰 `agy-relay install-hooks` 또는 `agy-relay install-plugin`을 실행하세요. 코드 업데이트만으로 이미 설치된 훅 명령은 바뀌지 않습니다.
5. `agy-relay push --preview`로 검토하고 `agy-relay push --approve`로 첫 전송을 합니다. 필요한 경우에만 자동 동기화를 다시 승인합니다.

### 0. 환경 진단
```bash
agy-relay doctor
```

외부 대화·아티팩트를 포함하려면 아래 두 방법의 초기화 명령에 앞에서 확인한 `--context-root "$SESSION_DIR"`를 추가하세요. 경로를 지정하지 않으면 워크스페이스 내부만 허용합니다.

### 방법 A. Google Drive API 직접 연동 (권장)

1. [Google Cloud Console](https://console.cloud.google.com/apis/library/drive.googleapis.com)에서 **Google Drive API**를 활성화합니다.
2. **Google 인증 플랫폼 > 대상(Audience)**에서 **테스트 사용자**에 본인 Google 이메일을 추가합니다.
   *(팁: 앱 이름에 `Google`, `Gemini`, `Drive` 등 상표명을 넣지 말고 `agy-relay`처럼 일반 이름을 사용하세요.)*
3. **클라이언트 > 클라이언트 만들기 > 데스크톱 앱**을 생성하고 **JSON 다운로드**를 받습니다.
4. 최초 1회 로그인 및 프로젝트 초기화:
   ```bash
   agy-relay auth --credentials ~/Downloads/client_secret.json
   agy-relay init --preset handoff --install-hooks
   agy-relay push --preview --note "첫 번째 체크포인트"
   agy-relay push --approve --note "첫 번째 체크포인트"
   ```

### 방법 B. Google Drive 데스크톱 폴더 연동 (OAuth 설정 불필요 — 30초 시작)

Google Drive 데스크톱 앱이 로컬 폴더(예: `~/GoogleDrive`)에 동기화되고 있다면 OAuth 없이 바로 쓸 수 있습니다:

```bash
agy-relay init --preset handoff --backend local_mirror --mirror-dir ~/GoogleDrive --install-hooks
agy-relay push --preview
agy-relay push --approve
```

---

## 다른 도구에서 이어달리기 & 복귀

1. **Gemini 앱 (웹/모바일)**
   > `@Google Drive AI_Workspace_Handoff/<프로젝트명>/HANDOFF_LATEST 읽고 다음 작업을 이어서 진행해줘`
2. **Google AI Studio**
   > 좌측 **EXPLORE → Playground** 화면에서 입력창 왼쪽 아래 **`⊕` 버튼 → Google Drive** 클릭 → `AI_Workspace_Handoff/<프로젝트명>/HANDOFF_LATEST`(필요 시 `context_bundle.md` 포함) 첨부 후 계속 진행
3. **Antigravity로 복귀**
   > 웹에서 정리한 결과를 `inbox_from_web.md`에 저장한 뒤 `agy-relay pull`로 내려받습니다. 로컬의 `.agy-relay/inbox_from_web.md`를 직접 검토하고 원하는 작업을 에이전트에 별도로 요청하세요.

---

## 주요 커맨드

| 커맨드 | 설명 |
| :--- | :--- |
| `agy-relay setup` | 전역 플러그인·셸·Google 인증 설정 및 진단 |
| `agy-relay uninstall` | setup 변경 복구 |
| `agy-relay doctor` | 패키지·OAuth 파일·토큰·플러그인·훅 상태 종합 진단 |
| `agy-relay install-plugin` | 내장 Antigravity 플러그인(`SKILL.md` + `hooks.json`)을 전역 또는 워크스페이스에 설치 |
| `agy-relay auth` | Google Drive OAuth 2.0 최초 로그인 (`drive.file` 최소 권한) |
| `agy-relay init --preset handoff --install-hooks` | 현재 프로젝트 초기화 및 `.agents/hooks.json` 설치 |
| `agy-relay push --preview` / `push --approve` | 오프라인 미리보기 / 현재 내용 전송 승인 |
| `agy-relay pull` | Google Drive 인박스(`inbox_from_web.md`) 및 최신 핸드오프 회수 |
| `agy-relay ack-inbox` | 직접 검토한 현재 로컬 인박스를 읽음으로 표시합니다. 변경되면 다시 미확인 상태가 됩니다. |
| `agy-relay auto-sync --enable` / `--disable` | 기존 설정을 유지하며 자동 동기화를 승인하거나 해제합니다. |
| `agy-relay watch` | 자동 동기화 승인 후 파일 변경 감시 |
| `agy-relay status` | 현재 프로젝트 동기화 상태 확인 |

---

## 보안 및 프라이버시

* **최소 권한(`drive.file`)**: `agy-relay`가 생성·관리하는 폴더 및 파일에만 접근합니다.
* 제외 규칙과 정규식 검사의 범위 및 한계는 [SECURITY.md](SECURITY.md)를 참조하세요.

## 라이선스

[MIT License](LICENSE)
