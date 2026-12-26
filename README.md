# agy-relay

Antigravity에서 하던 작업을 **Gemini나 Google AI Studio에서 이어가고**, 웹에서 정리한 결과를 다시 프로젝트로 가져오세요. agy-relay는 작업 요약과 선택한 자료를 Google Drive에 저장하는 CLI와 Antigravity 플러그인입니다.

[PyPI](https://pypi.org/project/agy-relay/) · [최신 릴리스](https://github.com/ahkwl/agy-relay/releases/latest) · [Google 인증 안내](docs/google-drive.md) · [문제 해결](#문제-해결) · [보안](SECURITY.md)

| 하고 싶은 일 | 시작할 곳 |
| --- | --- |
| Google Drive와 자동으로 동기화하기 | [1단계부터 시작](#1-설치) · 개인용 OAuth JSON 필요 |
| Google 계정 연결 없이 먼저 써 보기 | [1단계 설치](#1-설치) 후 [로컬 체험](#로컬-체험) |
| 이미 설치한 PC에서 새 프로젝트 연결하기 | [4단계로 이동](#4-프로젝트별-승인) |
| 자동 전송을 끄거나 설정을 되돌리기 | [중지와 복구](#중지와-복구) |

## Google Drive 빠른 시작

1~3단계는 PC에서 한 번만 진행하세요. 새 프로젝트를 열 때는 4~5단계만 따라가면 됩니다.

### 1. 설치

Python 3.11 이상과 Antigravity CLI(`agy`)를 준비하세요. [pipx](https://pipx.pypa.io/stable/installation/)를 사용하면 다른 프로젝트에서도 같은 설치본을 쓸 수 있습니다.

```bash
pipx install agy-relay
```

활성화된 Python 가상환경을 사용한다면 대신 `pip install agy-relay`를 실행하세요. 새 터미널에서도 해당 환경을 활성화해야 합니다.

```bash
agy --help
agy-relay --version
agy-relay-onboard --help
```

세 명령이 모두 실행되고 **agy-relay 0.1.2 이상**이 표시되면 준비됐습니다. 이전 버전은 설치 방식에 따라 `pipx upgrade agy-relay` 또는 `pip install --upgrade agy-relay`로 업데이트하세요.

### 2. Google 인증 준비

> [!IMPORTANT]
> **처음 Google Drive를 연결할 때는 본인이 발급한 데스크톱 앱용 OAuth JSON이 필요합니다.** 기존 agy-relay 로그인 정보가 있다면 3단계에서 재사용할 수 있습니다.

[Google Cloud 설정 가이드 열기 →](docs/google-drive.md)

1. Google Cloud에서 프로젝트를 선택하고 **Google Drive API**를 켭니다.
2. Google 인증 플랫폼에서 앱을 설정하고, 외부 테스트 앱이라면 로그인할 계정을 테스트 사용자로 등록합니다.
3. **클라이언트 → 클라이언트 만들기 → 데스크톱 앱**에서 JSON을 다운로드합니다. 파일은 프로젝트 폴더 밖에 두세요.

### 3. PC 초기 설정

평소 `agy`를 실행하는 터미널에서 아래 명령을 실행하세요.

```bash
agy-relay setup
```

1. 표시된 실행 경로와 셸 프로필을 확인하고 `y`를 입력합니다. Enter만 누르면 취소됩니다.
2. 요청이 나오면 다운로드한 JSON의 **파일 경로**를 입력하고 브라우저에서 Google 계정과 권한을 확인합니다.
3. **전역 플러그인 활성화 확인** 문구가 나오면 **새 터미널**을 엽니다. `agy plugin list`에서 `agy-relay (enabled, …)`를 확인하세요.

이 단계에서 전역 플러그인과 셸 함수가 설치됩니다. 프로젝트의 자동 전송 여부는 다음 단계에서 결정합니다. 전역 플러그인을 쓰는 경우 `install-hooks`를 추가로 실행하면 훅이 중복될 수 있습니다.

### 4. 프로젝트별 승인

신뢰하는 프로젝트의 **루트 폴더**에서 인자 없이 실행하세요. 예를 들어 폴더 이름이 `my-app`이라면 그 폴더에서 터미널을 엽니다.

```bash
agy
```

> **이 폴더의 자동 동기화를 켤까요? [y/N]**

| 입력 | 이후 동작 |
| --- | --- |
| `y` | 설정을 만들고 세션 시작 시 내려받기, 응답 종료 시 업로드를 승인합니다. |
| `n` 또는 Enter | 이 폴더에서는 전송하지 않습니다. 다시 선택하려면 `agy-relay-onboard --retry`를 실행하세요. |

> [!WARNING]
> `y`를 선택하면 변경 코드, Git diff, 대화와 아티팩트가 개별 미리보기 없이 전송됩니다. CLI와 IDE의 세션 폴더에는 다른 프로젝트의 대화도 있을 수 있습니다. 범위를 직접 정하려면 거절한 뒤 [수동 설정](docs/advanced.md)을 사용하세요. 비밀값을 모두 자동으로 걸러낼 수는 없습니다.

### 5. 첫 동기화 확인

민감한 내용이 없는 짧은 요청을 보내고 응답이 끝날 때까지 기다리세요. 같은 프로젝트 폴더의 다른 터미널에서 확인합니다.

```bash
agy-relay status
```

| 확인할 항목 | 정상 동작의 예 |
| --- | --- |
| `auto_sync_allowed` | `True` |
| `last_push_at` | 첫 업로드 시각이 표시됨 |
| `drive_folder` | `AI_Workspace_Handoff/my-app` |
| Google Drive | 해당 폴더의 `HANDOFF_LATEST` 문서에 방금 나눈 대화가 반영됨 |

다음 세션을 시작한 뒤 `last_pull_at`이 갱신되는지도 확인하세요. [동기화가 안 된다면 문제 해결로 이동](#문제-해결)

## 다른 도구에서 이어가기

1. **Antigravity → 웹** · Gemini에서 Drive 연동을 사용할 수 있으면 `HANDOFF_LATEST`를 지정하세요. Google AI Studio에서는 해당 문서를 첨부하거나 `HANDOFF_LATEST.md`의 내용을 붙여넣으세요. 코드가 필요할 때만 `context_bundle.md`를 검토한 뒤 추가하세요.
2. **웹에서 작업** · 예를 들어 “이 문서에서 완료한 변경과 남은 문제를 구분하고, 다음에 실행할 테스트를 정리해 줘”라고 요청하세요.
3. **웹 → Antigravity** · 결과를 같은 Drive 폴더의 기존 `inbox_from_web.md` 문서에 저장하세요. 다음 세션을 시작하거나 `agy-relay pull`을 실행합니다.
4. **직접 검토** · 로컬 `.agy-relay/inbox_from_web.md`를 읽고 필요한 작업만 에이전트에 요청하세요. 읽음 처리는 `agy-relay ack-inbox`로 합니다. 인박스 내용은 자동 실행되지 않습니다.

## 로컬 체험

Google Cloud 설정 없이 메모를 저장하고 확인할 수 있습니다. 1단계 설치 후 **기존 설정이 없는 빈 연습 폴더**에서 실행하세요. `init`은 기존 설정을 덮어씁니다.

```bash
agy-relay init --backend local_mirror --mirror-dir ../relay-demo-output
agy-relay push --preview --note "첫 번째 체크포인트"
```

미리보기에서 내용을 확인한 뒤 같은 메모를 저장하세요.

```bash
agy-relay push --approve --note "첫 번째 체크포인트"
agy-relay pull
```

상위 폴더의 `relay-demo-output/AI_Workspace_Handoff/<연습 폴더명>/HANDOFF_LATEST.md`를 열어 보세요. 기본 설정은 프로젝트 메타데이터와 메모만 담습니다. 클라우드 전송을 피하려면 연습 폴더와 출력 폴더 모두 동기화되지 않는 위치에 두세요.

## 문제 해결

| 증상 | 먼저 확인할 것 |
| --- | --- |
| `setup` 명령을 찾지 못함 | `agy-relay --version` 확인 후 업데이트하세요. pipx를 쓴다면 `pipx ensurepath` 실행 후 터미널을 다시 여세요. |
| Google 로그인이 차단됨 | [테스트 사용자, 앱 종류, 권한 확인](docs/google-drive.md#로그인이-안-될-때) |
| `agy`를 실행해도 질문이 안 뜸 | 새 대화형 터미널에서 인자 없이 실행하세요. 홈과 그 상위 폴더, 이미 `.agy-relay`가 있는 폴더는 건너뜁니다. 기존 프로젝트는 `agy-relay status`로 확인하세요. |
| 승인은 했지만 문서가 없음 | `agy-relay doctor`, `agy plugin list`, `.agy-relay/hook_errors.log`를 확인하세요. 전역 플러그인만 쓰면 `status`의 `hooks_installed`는 `False`일 수 있습니다. |
| 대화가 비었거나 같은 이름의 폴더 오류가 남 | [세션 경로와 기존 프로젝트 설정 확인](docs/advanced.md) |

## 중지와 복구

**현재 프로젝트의 자동 전송 중지** · 프로젝트 루트에서 실행하세요. 기존 문서와 설정은 남습니다.

```bash
agy-relay auto-sync --disable
```

**PC의 초기 설정 복구** · 패키지를 삭제하기 전에 실행하고 새 터미널을 여세요.

```bash
agy-relay uninstall
```

`uninstall`은 `setup`이 변경한 셸과 플러그인 파일을 복구합니다. 기존 수동 훅, Google 로그인 정보, 프로젝트별 승인, 설치 패키지는 유지됩니다. 전송을 중단할 프로젝트마다 먼저 위의 해제 명령을 실행하세요.

[고급 설정과 명령어](docs/advanced.md) · [보안 및 개인정보](SECURITY.md) · [변경 기록](CHANGELOG.md) · [기여 방법](CONTRIBUTING.md) · [MIT 라이선스](LICENSE)
