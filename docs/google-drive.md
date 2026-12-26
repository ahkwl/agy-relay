# Google Drive 인증 준비

[← 빠른 시작으로 돌아가기](../README.md#google-drive-빠른-시작)

**목표** · Google Cloud에서 데스크톱 앱용 JSON 파일 한 개를 내려받고, agy-relay에서 사용할 Google 계정으로 로그인합니다. 이 과정은 프로젝트를 바꿀 때마다 반복할 필요가 없습니다.

| 현재 상태 | 다음 단계 |
| --- | --- |
| 처음 사용함 | [1. 프로젝트 선택](#1-프로젝트-선택) |
| 데스크톱 앱 JSON이 있음 | [5. 로그인](#5-로그인) |
| 이 PC에서 이미 agy-relay로 로그인함 | [README 3단계](../README.md#3-pc-초기-설정)에서 기존 토큰 사용 |
| 인증 절차 없이 먼저 사용해 보고 싶음 | [로컬 체험](../README.md#로컬-체험) |

여기서는 개인 Google 계정으로 본인만 사용하는 **외부 테스트 앱**을 설정합니다. Google Cloud 프로젝트는 API와 로그인을 관리하는 단위입니다. 컴퓨터에서 `agy`를 실행하는 작업 폴더와는 별개입니다.

## 1. 프로젝트 선택

[Google Cloud 콘솔](https://console.cloud.google.com/) 상단의 프로젝트 선택기를 여세요. 본인이 관리하는 적절한 프로젝트를 선택하거나 **새 프로젝트**를 만드세요. 이름은 예를 들어 `my-agy-relay`로 지정합니다.

**확인** · 다음 단계에서 링크를 열 때마다 콘솔 상단에 같은 프로젝트가 선택되어 있는지 확인하세요. 결제 계정 선택이 표시되면 내용을 확인하고 원하지 않는 결제 설정은 진행하지 마세요.

## 2. Drive API 사용 설정

[Google Drive API 라이브러리](https://console.cloud.google.com/apis/library/drive.googleapis.com)에서 **사용(Enable)** 버튼을 클릭합니다. 이미 **관리(Manage)** 버튼이 표시되면 다음 단계로 넘어가세요.

## 3. 본인 계정에 테스트 권한 부여

[Google 인증 플랫폼](https://console.cloud.google.com/auth/overview)에서 **시작하기(Get started)** 를 선택합니다. 이미 설정된 앱은 해당 메뉴에서 필요한 항목만 확인하세요.

| 화면 | 입력하거나 선택할 값 |
| --- | --- |
| 브랜딩(Branding) | 앱 이름 예시 `My AGY Relay`와 사용자 지원 이메일. 지원 이메일은 사용자에게 표시될 수 있습니다. |
| 대상(Audience) | 개인 Gmail로 테스트할 때는 **외부(External)** 를 선택합니다. |
| 연락처 정보 | Google에서 보낸 안내를 받을 이메일을 입력합니다. |
| 완료 | 정책을 직접 확인하고 동의하면 앱을 만듭니다. |
| [대상](https://console.cloud.google.com/auth/audience) → 테스트 사용자 | **사용자 추가**에서 실제로 Drive에 로그인할 Google 계정을 입력하고 저장합니다. |
| [데이터 액세스](https://console.cloud.google.com/auth/scopes) | 범위를 등록할 때는 `https://www.googleapis.com/auth/drive.file`을 선택합니다. 전체 Drive 권한은 필요하지 않습니다. |

**확인** · 게시 상태가 테스트 중이고 본인 이메일이 테스트 사용자 목록에 있으면 됩니다. 개인 테스트를 위해 앱을 프로덕션으로 게시할 필요는 없습니다.

## 4. 데스크톱 앱 JSON 다운로드

1. [클라이언트(Clients)](https://console.cloud.google.com/auth/clients)에서 **클라이언트 만들기**를 선택합니다.
2. 애플리케이션 유형을 **데스크톱 앱(Desktop app)** 으로 지정합니다. 이름 예시는 `agy-relay-desktop`입니다.
3. **만들기**를 누르고 생성 화면에서 **JSON 다운로드**를 선택합니다. 파일을 프로젝트 밖에 보관하세요.

> [!CAUTION]
> 필요한 것은 OAuth **데스크톱 앱** JSON입니다. 서비스 계정 키나 API 키로 대체할 수 없습니다. JSON 내용, `~/.config/agy-relay/token.json`, 셸 백업 `setup.json`은 GitHub, 채팅, 이슈에 올리지 마세요.

## 5. 로그인

```bash
agy-relay setup
```

표시되는 변경 사항을 확인하고 `y`를 입력하세요. 경로를 물어보면 **파일 내용이 아닌 전체 파일 경로**를 입력합니다. 아래 예시는 다운로드한 파일의 이름을 `client_secret.json`으로 바꾼 경우입니다. 실제 경로에 맞춰 사용하세요.

**Bash 또는 Zsh**

```bash
agy-relay setup --credentials "$HOME/Downloads/client_secret.json"
```

**PowerShell**

```powershell
agy-relay setup --credentials "$HOME\Downloads\client_secret.json"
```

위 세 가지 중 한 가지 방법으로 실행하면 됩니다. 브라우저에서 테스트 사용자로 등록한 계정을 선택하세요. 본인이 만든 앱 이름과 요청 권한을 확인한 뒤 동의하세요. 다른 앱이거나 예상 밖의 권한을 요구하면 취소하세요.

**완료** · 터미널에 Google Drive 인증 완료와 전역 플러그인 활성화 확인이 표시되면 새 터미널에서 [프로젝트별 승인](../README.md#4-프로젝트별-승인)으로 넘어가세요.

## 로그인이 안 될 때

| 증상 | 해결 방법 |
| --- | --- |
| `access_denied` 또는 접근 차단 | 브라우저의 로그인 계정과 테스트 사용자 목록이 일치하는지 확인하세요. 조직 계정은 관리자 정책이 적용될 수 있습니다. |
| `redirect_uri_mismatch` | 클라이언트 유형이 데스크톱 앱인지 확인한 뒤 해당 JSON으로 다시 시도하세요. |
| API가 사용 중지됐다는 메시지 | JSON을 발급한 프로젝트에서 Drive API를 켰는지 확인하세요. |
| 며칠 후 `invalid_grant` 발생 | 외부 테스트 앱은 Drive 권한을 요청할 경우 승인 후 7일에 토큰이 만료될 수 있습니다. 기존 JSON을 이용해 `agy-relay auth --credentials "실제 파일 경로"`로 다시 인증하세요. |
| 인증을 나중에 하고 싶음 | `agy-relay setup --skip-auth`로 셸과 플러그인을 설정하고, Google Drive 사용 전 `agy-relay auth --credentials "실제 파일 경로"`를 실행하세요. |

Google 공식 자료 · [Drive API 시작하기](https://developers.google.com/workspace/drive/api/quickstart/python) · [동의 화면 설정](https://developers.google.com/workspace/guides/configure-oauth-consent) · [테스트 사용자와 만료](https://support.google.com/cloud/answer/15549945) · [파일별 접근 권한](https://developers.google.com/workspace/drive/api/guides/api-specific-auth)
