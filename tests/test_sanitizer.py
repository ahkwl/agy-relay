"""sanitizer 모듈 단위 테스트."""

from agy_relay.sanitizer import is_probably_binary, is_sensitive_path, redact_secrets


def test_is_sensitive_path_blocks_secrets_and_dirs() -> None:
    assert is_sensitive_path(".env")
    assert is_sensitive_path("config/.env.local")
    assert is_sensitive_path("certs/private.pem")
    assert is_sensitive_path("client_secret_1234.json")
    assert is_sensitive_path("node_modules/pkg/index.js")
    assert is_sensitive_path("src/agy_relay.egg-info/SOURCES.txt")
    assert is_sensitive_path(".agy-relay/sync_state.json")
    assert is_sensitive_path("assets/logo.png")
    assert is_sensitive_path("custom.secret.txt", extra_globs=["*.secret.txt"])


def test_is_sensitive_path_allows_normal_code_and_env_example() -> None:
    assert not is_sensitive_path("src/app.py")
    assert not is_sensitive_path("README.md")
    assert not is_sensitive_path(".env.example")


def test_redact_secrets_masks_known_tokens() -> None:
    google_key = "AIza" + "A" * 35
    gh_token = "ghp_" + "b" * 36
    sample = (
        f"GEMINI_API_KEY={google_key}\n"
        f"GITHUB_TOKEN={gh_token}\n"
        "Authorization: Bearer super_secret_bearer_token_12345\n"
        "MY_PASSWORD = 'verySecretPassword123'\n"
        "-----BEGIN PRIVATE KEY-----\nMIIEvAIBADANBgkqhkiG9w0\n-----END PRIVATE KEY-----\n"
    )
    res = redact_secrets(sample)
    assert google_key not in res.text
    assert gh_token not in res.text
    assert "super_secret_bearer_token_12345" not in res.text
    assert "verySecretPassword123" not in res.text
    assert "MIIEvAIBADANBgkqhkiG9w0" not in res.text
    assert "[REDACTED:GOOGLE_API_KEY]" in res.text
    assert "[REDACTED:GITHUB_TOKEN]" in res.text
    assert "[REDACTED:BEARER_TOKEN]" in res.text
    assert "[REDACTED:PRIVATE_KEY]" in res.text
    assert res.count >= 5


def test_is_probably_binary() -> None:
    assert is_probably_binary(b"\x89PNG\r\n\x1a\n\x00\x00\x00IHDR")
    assert not is_probably_binary("안녕하세요 UTF-8 텍스트".encode("utf-8"))
