"""Regression tests for the handoff workflow and local trust boundaries."""

import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

from agy_relay.cli import main
from agy_relay.collector import collect_context, collect_transcript_turns
from agy_relay.config import approval_path, load_config, save_config
from agy_relay.drive_sync import read_pending_inbox
from agy_relay.hooks import HOOK_ENTRY_NAME, install_antigravity_hooks
from agy_relay.models import RelayConfig
from agy_relay.plugin_installer import install_plugin_bundle
from agy_relay.sanitizer import check_export
from agy_relay.watcher import compute_workspace_fingerprint, run_watch_loop


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    for key in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(key, str(tmp_path / "home"))


def link(path, target):
    try:
        path.symlink_to(target, target_is_directory=target.is_dir())
    except OSError:
        pytest.skip("symlink creation unavailable")


@pytest.mark.skipif(os.name == "nt", reason="POSIX shell quoting and filenames")
def test_hooks_do_not_embed_workspace(tmp_path, monkeypatch):
    ws = tmp_path / 'folder with spaces " $() `text`\n'
    ws.mkdir()
    monkeypatch.setattr(sys, "executable", "/path with spaces/python's binary")
    hooks = json.loads(install_antigravity_hooks(ws).read_text(encoding="utf-8"))[HOOK_ENTRY_NAME]
    for name, event in (("Stop", "stop"), ("SessionStart", "session-start")):
        command = hooks[name][0]["command"]
        assert str(ws) not in command
        assert shlex.split(command) == [sys.executable, "-m", "agy_relay.cli", "hook", event]


@pytest.mark.parametrize("kind", ["hook", "plugin", "plugin-dir", "agents-dir"])
def test_linked_install_destinations(tmp_path, kind):
    ws = tmp_path / "ws"
    ws.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    original = outside / "original"
    original.write_text("untouched")
    agents = ws / ".agents"
    plugin = agents / "plugins" / "agy-relay"
    if kind == "agents-dir":
        link(agents, outside)
    elif kind == "hook":
        agents.mkdir()
        link(agents / "hooks.json", original)
    else:
        plugin.mkdir(parents=True)
        if kind == "plugin":
            link(plugin / "hooks.json", original)
        else:
            link(plugin / "assets", outside)
    with pytest.raises(ValueError, match="심볼릭"):
        if kind.startswith("plugin"):
            install_plugin_bundle(scope="workspace", workspace=ws)
        else:
            install_antigravity_hooks(ws)
    assert original.read_text() == "untouched"
    assert list(outside.iterdir()) == [original]
    assert not (plugin / "plugin.json").exists()


def test_alias_above_workspace_and_links_inside(tmp_path):
    parent = tmp_path / "real"
    (parent / "ws" / "notes").mkdir(parents=True)
    link(tmp_path / "alias", parent)
    ws = tmp_path / "alias" / "ws"
    (ws / "notes" / "plan.md").write_text("plan")
    (ws / "demo.py").write_text("ok")
    log = ws / "turns.jsonl"
    log.write_text('{"role":"user","text":"hello"}')
    cfg = RelayConfig("demo", include_code=True, include_conversation=True, include_artifacts=True)
    ctx = collect_context(ws, cfg, transcript_path=log, artifact_dir=ws / "notes")
    assert ctx.recent_turns[0].text == "hello"
    assert ctx.artifacts[0].content == "plan"
    assert [f.relative_path for f in ctx.file_snippets] == ["demo.py"]
    other = tmp_path / "outside"
    other.mkdir()
    (other / "external.md").write_text("external")
    (other / "log.jsonl").write_bytes(log.read_bytes())
    link(ws / "linked", other)
    for directory in (other, ws / "linked"):
        ctx = collect_context(ws, cfg, transcript_path=directory / "log.jsonl", artifact_dir=directory)
        assert not ctx.artifacts and not ctx.recent_turns
    cfg.context_roots = [str(other)]
    ctx = collect_context(ws, cfg, transcript_path=other / "log.jsonl", artifact_dir=other)
    assert ctx.recent_turns and ctx.artifacts


def test_monorepo_limits_status_diff_and_snippets(tmp_path):
    def git(*args):
        subprocess.run(["git", *args], cwd=tmp_path, check=True, capture_output=True)

    git("init")
    ws = tmp_path / "packages" / "web"
    ws.mkdir(parents=True)
    inside = ws / "README.md"
    outside = tmp_path / "README.md"
    for file in (inside, outside):
        file.write_text("base\n")
    git("add", ".")
    git("-c", "user.name=Test", "-c", "user.email=test@example.org", "commit", "-m", "base")
    inside.write_text("local_stage\n")
    outside.write_text("outside_stage\n")
    git("add", ".")
    inside.write_text("local_edit\n")
    outside.write_text("outside_edit\n")
    for file in ("pyproject.toml", "package.json", "ci.yml", "Dockerfile", "Makefile", "token.json"):
        (ws / file).write_text("test")
    ctx = collect_context(ws, RelayConfig("web", include_code=True))
    assert "local_stage" in ctx.git.diff_text and "local_edit" in ctx.git.diff_text
    assert "outside" not in ctx.git.diff_text
    assert {s.relative_path for s in ctx.file_snippets} == {
        "README.md", "pyproject.toml", "package.json", "ci.yml", "Dockerfile", "Makefile"
    }


@pytest.mark.parametrize("key,value", [
    ("token_path", None), ("token_path", 123), ("extra_exclude_globs", "*.py"),
    ("extra_exclude_globs", [42]), ("include_code", "true"), ("max_recent_turns", False),
    ("watch_debounce_seconds", -1), ("context_roots", [None]),
])
def test_invalid_config_cli(tmp_path, key, value, capsys):
    path = save_config(tmp_path, RelayConfig("demo"))
    path.write_text(json.dumps({"project_name": "demo", key: value}), encoding="utf-8")
    assert main(["status", "--workspace", str(tmp_path)]) == 1
    assert key in capsys.readouterr().err


@pytest.mark.parametrize("action", ["revoke", "change"])
def test_watch_rechecks_permission_before_upload(tmp_path, monkeypatch, action):
    ws = tmp_path / "project"
    ws.mkdir()
    main(["init", "--workspace", str(ws), "--allow-auto-sync"])
    cfg = load_config(ws)
    def mutate(_):
        (ws / "sample.py").write_text("new file")
        if action == "revoke":
            approval_path(ws).unlink()
        else:
            save_config(ws, RelayConfig("different"))
    monkeypatch.setattr("agy_relay.watcher.time.sleep", mutate)
    monkeypatch.setattr("agy_relay.watcher.push_handoff", lambda *a, **kw: pytest.fail("sent"))
    with pytest.raises(ValueError, match="승인"):
        run_watch_loop(ws, cfg, debounce_seconds=0, max_cycles=2)


def test_watch_skips_external_links(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    target = tmp_path / "sample.py"
    target.write_text("a")
    link(ws / "linked.py", target)
    baseline = compute_workspace_fingerprint(ws)
    target.write_text("changed")
    assert baseline == compute_workspace_fingerprint(ws)


def test_preset_and_ack(tmp_path, capsys):
    args = ["--workspace", str(tmp_path)]
    assert main(["init", *args, "--preset", "handoff", "--backend", "local_mirror"]) == 0
    capsys.readouterr()
    for cmd in (["status", "--json"], ["doctor", "--json"], ["push", "--preview"]):
        assert main([*cmd, *args]) == 0
        settings = json.loads(capsys.readouterr().out)["collection"]
        assert settings["include_code"] and settings["include_artifacts"] and settings["include_conversation"]
        assert not settings["use_ai_summary"]
    inbox = tmp_path / ".agy-relay" / "inbox_from_web.md"
    inbox.write_text("first")
    assert main(["ack-inbox", *args]) == 0
    assert not read_pending_inbox(tmp_path)[0]
    inbox.write_text("next")
    assert read_pending_inbox(tmp_path)[0] == "next"


def test_large_transcript_reads_tail(tmp_path, monkeypatch):
    path = tmp_path / "large.jsonl"
    with path.open("wb") as stream:
        stream.seek(4 * 1024 * 1024)
        stream.write(b'\n{"role":"user","text":"last"}\n')
    monkeypatch.setattr(Path, "read_text", lambda *_a, **_k: pytest.fail("full file read"))
    assert collect_transcript_turns(path)[0][0].text == "last"


def test_export_error_omits_matched_value():
    token = "AIza" + "a" * 35
    with pytest.raises(ValueError, match="handoff, GOOGLE_API_KEY") as caught:
        check_export(handoff=token)
    assert token not in str(caught.value)


def test_approve_and_revoke_without_reinitializing(tmp_path):
    from agy_relay.config import auto_sync_allowed

    cfg = RelayConfig("existing", include_code=True, extra_exclude_globs=["private/*"])
    path = save_config(tmp_path, cfg)
    before = path.read_bytes()
    for option in ("--enable", "--disable"):
        assert main(["auto-sync", "--workspace", str(tmp_path), option]) == 0
        assert auto_sync_allowed(tmp_path, cfg) == (option == "--enable")
        assert before == path.read_bytes()


@pytest.mark.parametrize("flag", ["--include-conversation", "--include-artifacts", "--preset"])
def test_context_hint_only_when_needed(tmp_path, capsys, flag):
    common = ["--workspace", str(tmp_path)]
    args = ["init", *common, "--backend", "local_mirror", flag]
    if flag == "--preset":
        args.append("handoff")
    assert main(args) == 0
    output = capsys.readouterr().out
    assert "--context-root" in output and "brain/<conversation-id>" in output
    assert main(["doctor", *common, "--json"]) == 0
    assert "--context-root" in str(json.loads(capsys.readouterr().out)["recommendations"])
    assert main(["doctor", *common]) == 0
    assert "--context-root" in capsys.readouterr().out
    assert main([*args, "--context-root", str(tmp_path / "sessions")]) == 0
    assert "--context-root" not in capsys.readouterr().out
    assert main(["doctor", *common, "--json"]) == 0
    assert "--context-root" not in str(json.loads(capsys.readouterr().out)["recommendations"])


def test_stop_records_denied_context_and_accepts_registered_session(tmp_path, capsys):
    ws = tmp_path / "project"
    ws.mkdir()
    session = tmp_path / "confidential-session"
    session.mkdir()
    transcript = session / "conversation.jsonl"
    transcript.write_text('{"role":"user","text":"sample conversation"}', encoding="utf-8")
    (session / "plan.md").write_text("sample artifact", encoding="utf-8")
    common = ["--workspace", str(ws)]
    init = ["init", *common, "--backend", "local_mirror", "--preset", "handoff", "--allow-auto-sync"]
    assert main(init) == 0
    capsys.readouterr()
    payload = {"cwd": str(ws), "transcriptPath": str(transcript), "artifactDirectoryPath": str(session)}
    from agy_relay.hooks import handle_stop_hook

    assert handle_stop_hook(payload) == {"decision": "stop"}
    relay = ws / ".agy-relay"
    log = relay / "hook_errors.log"
    errors = log.read_text(encoding="utf-8")
    assert "transcriptPath" in errors and "artifactDirectoryPath" in errors
    assert "context_roots" in errors and "confidential-session" not in errors
    doc = relay / "HANDOFF_LATEST.md"
    assert "sample conversation" not in doc.read_text(encoding="utf-8")
    assert "sample artifact" not in doc.read_text(encoding="utf-8")
    assert main(["push", "--preview", *common, "--transcript", str(transcript)]) == 0
    preview = json.loads(capsys.readouterr().out)
    assert "transcriptPath" in str(preview["warnings"])
    assert "confidential-session" not in str(preview["warnings"])
    assert main([*init, "--context-root", str(session)]) == 0
    assert handle_stop_hook(payload) == {"decision": "stop"}
    assert log.read_text(encoding="utf-8") == errors
    content = doc.read_text(encoding="utf-8")
    assert "sample conversation" in content and "sample artifact" in content


def test_workspace_artifacts_keep_markdown_diff(tmp_path):
    def git(*args):
        subprocess.run(["git", *args], cwd=tmp_path, check=True, capture_output=True)

    git("init")
    (tmp_path / "docs").mkdir()
    docs = ["README.md", "ARCHITECTURE.md", "docs/README.md"]
    for name in docs:
        (tmp_path / name).write_text("initial\n", encoding="utf-8")
    git("add", ".")
    git("-c", "user.name=Test", "-c", "user.email=test@example.org", "commit", "-m", "base")
    for name in docs:
        (tmp_path / name).write_text(f"edited {name}\n", encoding="utf-8")
    cfg = RelayConfig("demo", include_code=True, include_artifacts=True)
    ctx = collect_context(tmp_path, cfg, artifact_dir=tmp_path)
    assert {s.relative_path for s in ctx.file_snippets} == set(docs)
    for name in docs:
        assert f"+edited {name}" in ctx.git.diff_text
    assert not ctx.artifacts

    cfg.include_artifacts = False
    (tmp_path / "plan.md").write_text("private plan", encoding="utf-8")
    ctx = collect_context(tmp_path, cfg, artifact_dir=tmp_path)
    assert {s.relative_path for s in ctx.file_snippets} == set(docs)
    assert "plan.md" not in str(ctx.git.status_lines)
    assert "edited README.md" in ctx.git.diff_text


def test_global_link_error_names_blocked_component(tmp_path):
    external = tmp_path / "dotfiles"
    external.mkdir()
    Path.home().mkdir(exist_ok=True)
    linked = Path.home() / ".gemini"
    link(linked, external)
    with pytest.raises(ValueError, match=r"\.gemini"):
        install_plugin_bundle(scope="global")
    assert not list(external.iterdir())
