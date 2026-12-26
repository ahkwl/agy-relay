"""Offline regression tests for outbound data, consent, storage and hooks."""

import json
import os
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from agy_relay.cli import main
from agy_relay.collector import collect_context
from agy_relay.config import auto_sync_allowed, load_config, save_config
from agy_relay.drive_sync import StorageBackendError, authenticate_google_drive, push_handoff
from agy_relay.hooks import handle_session_start_hook, handle_stop_hook
from agy_relay.models import RelayConfig
from agy_relay.sanitizer import redact_secrets


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    for key in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(key, str(tmp_path / "home"))


def test_minimal_default(tmp_path):
    (tmp_path / "main.py").write_text("PRIVATE_CODE")
    (tmp_path / "plan.md").write_text("PRIVATE_PLAN")
    log = tmp_path / "conversation.jsonl"
    log.write_text('{"role":"user","text":"PRIVATE_CHAT"}')
    for code in (False, True):
        cfg = RelayConfig("demo", include_code=code)
        result = push_handoff(tmp_path, cfg, preview=True, transcript_path=log,
                              artifact_dir=tmp_path, last_user_input="PRIVATE_INPUT",
                              error_message="PRIVATE_ERROR", conversation_id="PRIVATE_ID")
        assert ("PRIVATE_CODE" in result.message) == code
        for marker in ("PRIVATE_PLAN", "PRIVATE_CHAT", "PRIVATE_INPUT", "PRIVATE_ERROR", "PRIVATE_ID"):
            assert marker not in result.message


def test_git_filter_including_index_and_renames(tmp_path):
    def git(*args):
        subprocess.run(["git", *args], cwd=tmp_path, check=True, capture_output=True)

    git("init")
    git("config", "user.name", "Test")
    git("config", "user.email", "test@example.org")
    for name in (".env", "private.py", "token.json", "normal file.py"):
        (tmp_path / name).write_text("initial\n")
    git("add", "-f", ".")
    git("commit", "-m", "PRIVATE_SUBJECT")
    cfg = RelayConfig("demo", include_code=True, extra_exclude_globs=["private*.py"])
    assert not collect_context(tmp_path, cfg).file_snippets
    for name in (".env", "private.py", "token.json"):
        (tmp_path / name).write_text("PRIVATE_INDEX\n")
    (tmp_path / "normal file.py").write_text("PUBLIC_INDEX\n")
    git("add", "-u")
    (tmp_path / "private.py").write_text("PRIVATE_WORKTREE\n")
    (tmp_path / "normal file.py").write_text("PUBLIC_WORKTREE\n")
    git("mv", "private.py", "private-renamed.py")
    data = json.loads(push_handoff(tmp_path, cfg, preview=True).message)
    assert "PUBLIC_INDEX" in data["code"] and "PUBLIC_WORKTREE" in data["code"]
    assert not any(value in str(data) for value in ("PRIVATE_", ".env", "private.py", "token.json"))


def test_approval_and_offline_preview(tmp_path, monkeypatch, capsys):
    args = ["--workspace", str(tmp_path)]
    assert main(["init", *args, "--ai-summary"]) == 0
    capsys.readouterr()
    monkeypatch.setattr("agy_relay.compactor._try_gemini_summary", lambda *_: pytest.fail("AI request"))
    monkeypatch.setattr("agy_relay.drive_sync.create_backend", lambda *_: pytest.fail("storage request"))
    assert main(["push", *args, "--force"]) == 2
    assert main(["push", *args, "--preview", "--note", "review"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert "review" in data["handoff"] and data["ai_summary_on_approval"]
    assert sorted(p.name for p in (tmp_path / ".agy-relay").iterdir()) == ["config.json"]


def test_automatic_consent_bound_to_settings(tmp_path, monkeypatch):
    args = ["init", "--workspace", str(tmp_path), "--backend", "local_mirror"]
    assert main(args + ["--allow-auto-sync"]) == 0
    cfg = load_config(tmp_path)
    assert auto_sync_allowed(tmp_path, cfg)
    cfg.include_code = True
    save_config(tmp_path, cfg)
    assert not auto_sync_allowed(tmp_path, cfg)
    monkeypatch.setattr("agy_relay.hooks.push_handoff", lambda *_a, **_k: pytest.fail("push"))
    monkeypatch.setattr("agy_relay.hooks.pull_handoff", lambda *_a, **_k: pytest.fail("pull"))
    assert handle_stop_hook({"cwd": str(tmp_path)}) == {"decision": "stop"}
    assert handle_session_start_hook({"cwd": str(tmp_path)}) == {}
    assert main(["watch", "--workspace", str(tmp_path)]) == 2
    assert main(args) == 0
    assert not auto_sync_allowed(tmp_path, load_config(tmp_path))


def test_final_scan_precedes_cache_and_upload(tmp_path, monkeypatch):
    monkeypatch.setattr("agy_relay.drive_sync.create_backend", lambda *_: pytest.fail("upload"))
    with pytest.raises(ValueError, match="민감"):
        push_handoff(tmp_path, RelayConfig("demo"), model_name="AIza" + "z" * 35)
    with pytest.raises(ValueError, match="민감"):
        push_handoff(tmp_path, RelayConfig("demo"), manual_note="-----BEGIN " + "PRIVATE KEY-----")
    assert not (tmp_path / ".agy-relay").exists()
    assert "abcdefghijk" not in redact_secrets('{"password":"abcdefghijk"}').text


def test_symlink_and_artifact_filters(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "ignore.md").write_text("PRIVATE")
    outside = tmp_path / "external"
    outside.write_text("PRIVATE")
    try:
        (ws / "ref.py").symlink_to(outside)
    except OSError:
        pytest.skip("symlink creation unavailable")
    cfg = RelayConfig("demo", include_code=True, include_artifacts=True,
                      extra_exclude_globs=["ignore.md"])
    assert "PRIVATE" not in push_handoff(ws, cfg, preview=True, artifact_dir=ws).message


def test_mirror_identity_and_config_change(tmp_path):
    ws = tmp_path / "one"
    other = tmp_path / "two"
    ws.mkdir()
    other.mkdir()
    cfg = RelayConfig("demo", backend="local_mirror", local_mirror_dir=str(tmp_path / "mirror"))
    assert push_handoff(ws, cfg).action == "pushed"
    with pytest.raises(StorageBackendError):
        push_handoff(other, cfg)
    cfg.project_name = "new"
    assert push_handoff(ws, cfg).action == "pushed"
    cfg.project_name = "../outside"
    with pytest.raises(StorageBackendError):
        push_handoff(ws, cfg)


@pytest.mark.parametrize("refresh", [False, True])
def test_private_token_on_create_and_refresh(tmp_path, monkeypatch, refresh):
    token = tmp_path / "config" / "token.json"
    secret = tmp_path / "client.json"
    secret.write_text("{}")
    if refresh:
        token.parent.mkdir()
        token.write_text("{}")
        token.chmod(0o644)
    creds = SimpleNamespace(valid=False, expired=True, refresh_token="dummy",
                            refresh=lambda _: None, to_json=lambda: '{"dummy":true}')
    flow = SimpleNamespace(run_local_server=lambda port: creds)
    libs = (object, SimpleNamespace(from_authorized_user_file=lambda *_: creds),
            SimpleNamespace(from_client_secrets_file=lambda *_: flow), None, None, None)
    monkeypatch.setattr("agy_relay.drive_sync._import_google_drive_libs", lambda: libs)
    authenticate_google_drive(secret, token)
    assert json.loads(token.read_text()) == {"dummy": True}
    if os.name == "posix":
        assert token.stat().st_mode & 0o777 == 0o600


@pytest.mark.skipif(os.name == "nt", reason="Windows directory names cannot contain newlines")
def test_git_root_with_trailing_newline(tmp_path):
    ws = tmp_path / "project\n"
    ws.mkdir()
    subprocess.run(["git", "init"], cwd=ws, check=True, capture_output=True)
    (ws / "example.py").write_text("value = 1")
    context = collect_context(ws, RelayConfig("demo", include_code=True))
    assert [item.relative_path for item in context.file_snippets] == ["example.py"]


def test_preflight_before_optional_summary(tmp_path, monkeypatch):
    monkeypatch.setattr("agy_relay.compactor._try_gemini_summary", lambda *_: pytest.fail("AI request"))
    with pytest.raises(ValueError, match="민감"):
        push_handoff(tmp_path, RelayConfig("demo", use_ai_summary=True),
                     manual_note="-----BEGIN " + "PRIVATE KEY-----")
