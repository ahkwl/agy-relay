# AGY Relay Plugin

Google Drive를 공유 컨텍스트 버스로 활용하여 **Antigravity ↔ Gemini 앱 ↔ Google AI Studio** 간에 작업 맥락을 손실 없이 이어갈 수 있도록 돕는 Antigravity 플러그인입니다.

## 포함된 구성요소

- **Skill (`agy-relay`)**: 에이전트가 `agy-relay` CLI로 핸드오프 문서를 생성·업로드(Push)하고, 웹(Gemini/AI Studio)에서 이어 작업한 인박스(`inbox_from_web.md`)를 내려받아(Pull) 작업을 재개하도록 안내합니다.
- **Hooks (`hooks.json`)**:
  - `Stop`: 턴 종료 또는 토큰 예산 초과(`MAX_TOKEN_BUDGET_EXCEEDED`) 시 `agy-relay`가 초기화된 워크스페이스의 최신 상태를 자동으로 동기화합니다.
  - `SessionStart`: 새 세션 시작 시 Google Drive 인박스(`inbox_from_web.md`)의 미처리 지시 사항을 자동으로 주입합니다.
