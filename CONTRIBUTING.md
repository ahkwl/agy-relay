# 기여 가이드 (Contributing)

`agy-relay` 오픈소스 프로젝트에 기여해 주셔서 감사합니다!

## 로컬 개발 환경 설정

```bash
git clone https://github.com/ahkwl/agy-relay.git
cd agy-relay
python3 -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
pytest -v
```

## 개발 및 PR 규칙

1. **보안 규칙 준수**: `client_secret*.json`, `token.json`, `.agy-relay/`, `.env`는 절대 커밋하지 마세요.
2. **플러그인 번들 동기화**: `src/agy_relay/plugin_bundle/`을 수정했다면 `agy-relay install-plugin --scope workspace`로 `.agents/plugins/agy-relay/`와 동기화한 뒤 테스트를 실행하세요.
3. **테스트 통과 필수**: PR을 열기 전 `pytest -v`가 모든 항목 통과하는지 확인해 주세요.
4. **새로운 시크릿 패턴 추가**: `src/agy_relay/sanitizer.py`에 패턴을 추가할 때는 `tests/test_sanitizer.py`에 가짜 토큰 단위 테스트를 함께 작성하세요.
