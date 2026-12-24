# 보안 정책 (Security Policy)

`agy-relay`는 로컬 개발 워크스페이스의 작업 맥락을 Google Drive로 동기화하는 도구이므로 보안을 최우선 원칙으로 설계합니다.

## 기본 내장 보안 가드레일

1. **최소 권한 OAuth 스코프 (`drive.file`)**:
   * Google Drive 전체 파일을 읽지 않고, `agy-relay`가 생성·관리하는 폴더 및 파일에만 접근합니다.
2. **민감 파일 자동 제외 (`sanitizer.py`)**:
   * `.env`, `.env.*` (`.env.example` 제외), `*.pem`, `*.key`, `*client_secret*.json`, `*credentials*.json`, `token.json`, `.git/`, `.agy-relay/`, `.venv/`, `node_modules/`, `*.egg-info/`, 바이너리 파일은 업로드 대상에서 자동 제외됩니다.
3. **시크릿 패턴 자동 마스킹**:
   * Google API Key(`AIza...`), OAuth 토큰(`ya29...`), GitHub Token, AWS Access Key, OpenAI/Anthropic Key, JWT, Bearer 토큰, Private Key 블록, 일반 `*_API_KEY`/`*_SECRET`/`PASSWORD` 대입문을 클라우드 전송 전 `[REDACTED:<LABEL>]`로 치환합니다.
4. **로컬 자격 증명 분리**:
   * OAuth 클라이언트 시크릿과 발급 토큰은 프로젝트 외부(`~/.config/agy-relay/`)에 저장되며, `.gitignore`에 의해 저장소에 커밋되지 않도록 차단됩니다.

## 취약점 제보

보안 취약점이나 시크릿 누출 우회 패턴을 발견하셨다면 공개 이슈 대신 저장소의 **GitHub Security Advisories**를 통해 비공개로 제보해 주세요.
