"""클라우드 업로드 전 시크릿 마스킹 및 민감 파일 필터링 모듈."""

from __future__ import annotations

import fnmatch
import re
from dataclasses import dataclass
from pathlib import Path

# 클라우드(Google Drive)로 절대 업로드하지 않을 파일/디렉토리 패턴
DEFAULT_EXCLUDED_DIRS: frozenset[str] = frozenset(
    {
        ".git",
        ".agy-relay",
        "node_modules",
        ".venv",
        "venv",
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        "dist",
        "build",
        ".next",
        ".nuxt",
        "target",
        ".idea",
        ".vscode",
    }
)

SENSITIVE_FILE_GLOBS: tuple[str, ...] = (
    ".env",
    ".env.*",
    "*.pem",
    "*.key",
    "*.p12",
    "*.pfx",
    "*.jks",
    "*.keystore",
    "*client_secret*.json",
    "*credentials*.json",
    "*service_account*.json",
    "*service-account*.json",
    "token.json",
    "*secrets.*",
    "*secret.json",
    "*token.json",
    "*credentials.*",
    "kubeconfig*",
    "application-private.*",
    "*.local.*",
    "transcript*.json",
    "id_rsa",
    "id_rsa.*",
    "id_ed25519",
    "id_ed25519.*",
    ".npmrc",
    ".pypirc",
    ".netrc",
    "secrets.yaml",
    "secrets.yml",
    "secrets.json",
)

BINARY_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".webp",
        ".ico",
        ".pdf",
        ".zip",
        ".tar",
        ".gz",
        ".7z",
        ".rar",
        ".exe",
        ".dll",
        ".so",
        ".dylib",
        ".bin",
        ".wasm",
        ".pyc",
        ".mp3",
        ".mp4",
        ".wav",
        ".mov",
        ".ttf",
        ".otf",
        ".woff",
        ".woff2",
        ".sqlite",
        ".db",
    }
)

# (라벨, 정규식) 목록 — 순서대로 적용하여 시크릿을 안전하게 치환합니다.
SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "PRIVATE_KEY",
        re.compile(
            r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z0-9 ]*PRIVATE KEY-----"
        ),
    ),
    ("GOOGLE_API_KEY", re.compile(r"\bAIza[0-9A-Za-z\-_]{35}\b")),
    ("GOOGLE_OAUTH_TOKEN", re.compile(r"\bya29\.[0-9A-Za-z\-_]{20,}\b")),
    ("AWS_ACCESS_KEY", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("GITHUB_TOKEN", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{30,}\b")),
    ("GITHUB_PAT", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b")),
    ("SLACK_TOKEN", re.compile(r"\bxox[baprs]-[0-9A-Za-z\-]{10,}\b")),
    ("OPENAI_OR_ANTHROPIC_KEY", re.compile(r"\bsk-(?:ant-)?[A-Za-z0-9\-_]{20,}\b")),
    (
        "JWT",
        re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"),
    ),
    (
        "BEARER_TOKEN",
        re.compile(r"(?i)(Authorization\s*:\s*Bearer\s+)([A-Za-z0-9\-._~+/]+=*)"),
    ),
    (
        "GENERIC_ASSIGNMENT",
        re.compile(
            r"(?i)(\b[A-Z0-9_]*(?:API_KEY|SECRET_KEY|ACCESS_TOKEN|REFRESH_TOKEN|CLIENT_SECRET|PRIVATE_KEY|AUTH_TOKEN|FIREBASE_TOKEN|PASSWORD|SECRET)\b['\"]?\s*[:=]\s*['\"]?)([^\s'\"`,;]{8,})(['\"]?)"
        ),
    ),
)


@dataclass
class RedactionResult:
    text: str
    count: int


def is_sensitive_path(relative_path: str, extra_globs: list[str] | None = None) -> bool:
    """경로가 민감 파일이거나 제외 대상 디렉토리인지 판별합니다."""
    normalized = relative_path.replace("\\", "/")
    while normalized.startswith("./"):
        normalized = normalized[2:]
    normalized = normalized.lstrip("/")
    parts = [p for p in normalized.split("/") if p]
    if not parts:
        return True

    for part in parts[:-1]:
        if part in DEFAULT_EXCLUDED_DIRS or part.endswith(".egg-info"):
            return True

    filename = parts[-1]
    if filename in DEFAULT_EXCLUDED_DIRS or filename.endswith(".egg-info"):
        return True

    if any(fnmatch.fnmatch(normalized, pat) or fnmatch.fnmatch(filename, pat)
           for pat in extra_globs or []):
        return True

    # .env.example 은 예외 허용
    if filename == ".env.example":
        return False

    lower_name = filename.lower()
    lower_path = normalized.lower()

    for pattern in SENSITIVE_FILE_GLOBS:
        if fnmatch.fnmatch(lower_name, pattern) or fnmatch.fnmatch(lower_path, pattern):
            return True

    ext = Path(filename).suffix.lower()
    if ext in BINARY_EXTENSIONS:
        return True

    return False


def is_probably_binary(data: bytes) -> bool:
    """널 바이트 존재 여부로 바이너리 파일인지 빠르게 판별합니다."""
    sample = data[:4096]
    return b"\x00" in sample


def redact_secrets(text: str) -> RedactionResult:
    """문자열 내 시크릿 패턴을 [REDACTED:<LABEL>] 형태로 마스킹합니다."""
    if not text:
        return RedactionResult(text="", count=0)

    redacted = text
    total_count = 0

    for label, pattern in SECRET_PATTERNS:
        if label == "BEARER_TOKEN":
            def _replace_bearer(match: re.Match[str]) -> str:
                nonlocal total_count
                total_count += 1
                return f"{match.group(1)}[REDACTED:{label}]"

            redacted = pattern.sub(_replace_bearer, redacted)
        elif label == "GENERIC_ASSIGNMENT":
            def _replace_assignment(match: re.Match[str]) -> str:
                nonlocal total_count
                value = match.group(2)
                if value.startswith("[REDACTED:"):
                    return match.group(0)
                total_count += 1
                return f"{match.group(1)}[REDACTED:{label}]{match.group(3)}"

            redacted = pattern.sub(_replace_assignment, redacted)
        else:
            redacted, n = pattern.subn(f"[REDACTED:{label}]", redacted)
            total_count += n

    return RedactionResult(text=redacted, count=total_count)


def check_export(**documents: str) -> None:
    """Report the document and pattern, never the matched value."""
    marker = re.compile(r"-----(?:BEGIN|END) [A-Z0-9 ]*PRIVATE KEY-----")
    for field, document in documents.items():
        label = ""
        for pattern_name, pattern in SECRET_PATTERNS:
            for match in pattern.finditer(document):
                if pattern_name == "GENERIC_ASSIGNMENT" and match.group(2).startswith("[REDACTED:"):
                    continue
                label = pattern_name
                break
            if label:
                break
        if not label and marker.search(document):
            label = "PRIVATE_KEY_MARKER"
        if label:
            raise ValueError(
                f"민감 정보 감지 ({field}, {label}). 전송을 중단했습니다. "
                "필요하면 extra_exclude_globs로 해당 파일을 제외하세요."
            )
