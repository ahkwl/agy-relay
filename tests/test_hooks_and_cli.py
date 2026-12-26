"""Antigravity Hooks 및 CLI End-to-End 테스트."""

import json
import os
import subprocess
import sys
from pathlib import Path

from agy_relay.cli import main as cli_main
from agy_relay.config import INBOX_FILE_NAME
from agy_relay.hooks import (
    HOOK_ENTRY_NAME,
    handle_session_start_hook,
    handle_stop_hook,
    install_antigravity_hooks,
)


def test_install_hooks_merges_with_existing_hooks_json(tmp_path: Path) -> None:
    agents_dir = tmp_path / ".agents"
    agents_dir.mkdir()
    hooks_file = agents_dir / "hooks.json"
    hooks_file.write_text(json.dumps({"existing-lint": {"enabled": True}}), encoding="utf-8")

    installed = install_antigravity_hooks(tmp_path, command_prefix="agy-relay")
    data = json.loads(installed.read_text(encoding="utf-8"))

    assert "existing-lint" in data
    assert HOOK_ENTRY_NAME in data
    assert data[HOOK_ENTRY_NAME]["enabled"] is True
    assert isinstance(data[HOOK_ENTRY_NAME]["Stop"], list)
    assert isinstance(data[HOOK_ENTRY_NAME]["SessionStart"], list)
    assert "hook stop" in data[HOOK_ENTRY_NAME]["Stop"][0]["command"]
    assert "hook session-start" in data[HOOK_ENTRY_NAME]["SessionStart"][0]["command"]


def test_stop_and_session_start_hooks_full_roundtrip(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "home"))
    workspace = tmp_path / "proj"
    mirror = tmp_path / "drive"
    workspace.mkdir()
    (workspace / "service.py").write_text("def run():\n    return 42\n", encoding="utf-8")

    # CLI로 초기화
    rc = cli_main(
        [
            "init",
            "--workspace",
            str(workspace),
            "--name",
            "hook-proj",
            "--backend",
            "local_mirror",
            "--mirror-dir",
            str(mirror),
            "--install-hooks",
            "--include-conversation",
            "--allow-auto-sync",
        ]
    )
    assert rc == 0

    # Stop 훅 실행 (토큰 예산 초과 시뮬레이션)
    stop_payload = {
        "conversationId": "conv-123",
        "workspacePaths": [str(workspace)],
        "cwd": str(workspace),
        "modelName": "gemini-4-neon",
        "lastUserInput": "service.py에 예외 처리를 추가해줘",
        "terminationReason": "MAX_TOKEN_BUDGET_EXCEEDED",
        "hookEventName": "Stop",
    }
    stop_out = handle_stop_hook(stop_payload)
    assert stop_out == {"decision": "stop"}

    proj_mirror = mirror / "AI_Workspace_Handoff" / "hook-proj"
    handoff_text = (proj_mirror / "HANDOFF_LATEST.md").read_text(encoding="utf-8")
    assert "MAX_TOKEN_BUDGET_EXCEEDED" in handoff_text
    assert "service.py에 예외 처리를 추가해줘" in handoff_text
    assert list((proj_mirror / "snapshots").glob("*_max_token_budget_exceeded.md"))

    # 웹 Gemini에서 inbox_from_web.md 작성 후 SessionStart 훅 실행
    (proj_mirror / INBOX_FILE_NAME).write_text("예외 처리 시 ValueError만 잡도록 수정해줘.", encoding="utf-8")
    start_out = handle_session_start_hook({"cwd": str(workspace), "hookEventName": "SessionStart"})
    assert start_out == {}
    assert "ValueError" in (workspace / ".agy-relay" / INBOX_FILE_NAME).read_text(encoding="utf-8")
    assert handle_session_start_hook({"cwd": str(workspace)}, pull_remote=False) == {}


def test_cli_push_pull_status_json(tmp_path: Path, capsys: object) -> None:
    workspace = tmp_path / "cli_proj"
    mirror = tmp_path / "cli_drive"
    workspace.mkdir()
    (workspace / "index.py").write_text("print('ok')\n", encoding="utf-8")

    assert cli_main(
        [
            "init",
            "--workspace",
            str(workspace),
            "--backend",
            "local_mirror",
            "--mirror-dir",
            str(mirror),
        ]
    ) == 0

    assert cli_main(["push", "--approve", "--workspace", str(workspace), "--note", "체크포인트 1", "--json"]) == 0
    assert cli_main(["pull", "--workspace", str(workspace), "--json"]) == 0
    assert cli_main(["status", "--workspace", str(workspace), "--json"]) == 0
    assert cli_main(["doctor", "--workspace", str(workspace), "--json"]) == 0


def test_workspace_plugin_bundle_is_valid() -> None:
    repo_root = Path(__file__).resolve().parents[1]
    plugin_dir = repo_root / ".agents" / "plugins" / "agy-relay"
    manifest_path = plugin_dir / "plugin.json"
    assert manifest_path.is_file()

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    allowed_keys = {
        "name",
        "displayName",
        "version",
        "description",
        "logo",
        "suggestedPrompts",
        "author",
        "homepage",
        "repository",
        "disabled",
    }
    assert set(manifest.keys()).issubset(allowed_keys)
    assert manifest["name"] == "agy-relay"
    assert len(manifest["suggestedPrompts"]) == 3
    assert (plugin_dir / manifest["logo"]).is_file()
    assert (plugin_dir / "skills" / "agy-relay" / "SKILL.md").is_file()

    hooks_data = json.loads((plugin_dir / "hooks.json").read_text(encoding="utf-8"))
    assert "agy-relay-plugin-sync" in hooks_data
    assert isinstance(hooks_data["agy-relay-plugin-sync"]["Stop"], list)
    assert isinstance(hooks_data["agy-relay-plugin-sync"]["SessionStart"], list)


def test_cli_help_with_legacy_output_encoding() -> None:
    """Exercise argparse before any subcommand handler, with Windows pipe encoding."""
    env = dict(os.environ, PYTHONIOENCODING="cp1252:strict")
    for args, expected in [
        (["--help"], "Google Drive 기반 Antigravity ↔ Gemini"),
        (["push", "--help"], "외부 요청 없이"),
    ]:
        result = subprocess.run(
            [sys.executable, "-m", "agy_relay.cli", *args],
            env=env,
            capture_output=True,
            check=True,
        )
        assert expected in result.stdout.decode("utf-8")
