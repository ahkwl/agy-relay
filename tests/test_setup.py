import json
import os
from pathlib import Path
import subprocess

import pytest

from agy_relay import setup
from agy_relay.cli import main

INSTALL = ["setup", "--shell", "bash", "--yes", "--skip-auth"]
REMOVE = ["uninstall", "--yes"]


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.delenv("ZDOTDIR", raising=False)
    for key in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(key, str(tmp_path))
    monkeypatch.setattr(setup.shutil, "which", lambda name: str(tmp_path / name))
    monkeypatch.setattr(setup, "diagnose", lambda agy: 0)
    return tmp_path


@pytest.mark.parametrize("shell", setup.SHELLS)
def test_roundtrip(home, shell):
    profile = setup.profile(shell)
    profile.parent.mkdir(exist_ok=True, parents=True)
    original = b"# original\r\n# no final newline"
    profile.write_bytes(original)
    profile.chmod(0o640)
    plugin = setup.resolve_plugin_target()
    plugin.mkdir(parents=True)
    old = plugin / "hooks.json"
    old.write_bytes(b"old")
    extra = plugin / "manual"
    extra.write_bytes(b"custom")
    args = ["setup", "--yes", "--skip-auth", "--shell", shell]
    assert main(args) == main(args) == 0
    assert profile.read_bytes().count(setup.START.encode()) == 1
    assert json.loads(old.read_bytes())["agy-relay-plugin-sync"]["enabled"]
    if os.name != "nt":
        assert (home / ".config/agy-relay/setup.json").stat().st_mode & 0o777 == 0o600
    assert main(REMOVE) == main(REMOVE) == 0
    assert profile.read_bytes() == original
    if os.name != "nt":
        assert profile.stat().st_mode & 0o777 == 0o640
    assert old.read_bytes() == b"old" and extra.read_bytes() == b"custom"
    assert not (plugin / "plugin.json").exists()


def test_preserve_edits(home):
    assert main(INSTALL) == 0
    f = home / ".bashrc"
    f.write_bytes(f.read_bytes() + b"# new\n")
    assert main(REMOVE) == 0
    assert f.read_bytes() == b"# new\n"


@pytest.mark.parametrize("key", ["profile", "hooks.json"])
def test_uninstall_conflict(home, key):
    assert main(INSTALL) == 0
    path = setup.targets("bash")[key]
    path.write_bytes(b"manual edit")
    assert main(REMOVE) == 1
    assert path.read_bytes() == b"manual edit"
    assert (home / ".config/agy-relay/setup.json").exists()
    assert (setup.resolve_plugin_target() / "plugin.json").exists()


def test_failure_rollback(home, monkeypatch):
    write = setup.private_write
    def fail(path, data):
        if path.name == "hooks.json":
            raise OSError("interrupted")
        write(path, data)
    monkeypatch.setattr(setup, "private_write", fail)
    assert main(INSTALL) == 1
    assert not (home / ".bashrc").exists()
    assert not (home / ".config/agy-relay/setup.json").exists()
    assert not (setup.resolve_plugin_target() / "plugin.json").exists()


def test_missing_and_skipped_auth(home, monkeypatch):
    assert main(INSTALL[:-1]) == 1
    assert not (home / ".bashrc").exists()
    assert main(INSTALL) == 0
    assert not (home / ".config/agy-relay/token.json").exists()
    assert main(REMOVE) == 0
    assert not (home / ".bashrc").exists()


def test_oauth_is_global(home, monkeypatch):
    ws = home / "project"
    (ws / ".agy-relay").mkdir(parents=True)
    config = ws / ".agy-relay/config.json"
    config.write_text("untrusted")
    monkeypatch.chdir(ws)
    cred = home / "client.json"
    cred.write_text("{}")
    token = home / ".config/agy-relay/token.json"
    def login(path, dest, *, interactive):
        assert path == cred and dest == token and interactive
        dest.parent.mkdir(parents=True)
        dest.write_text("private")
    monkeypatch.setattr(setup, "authenticate_google_drive", login)
    assert main([*INSTALL[:-1], "--credentials", str(cred)]) == 0
    assert main(REMOVE) == 0
    assert token.read_text() == "private" and config.read_text() == "untrusted"
    assert not (token.parent / "approvals").exists()


def test_reject_symlink(home):
    outside = home / "other"
    outside.write_bytes(b"safe")
    try:
        (home / ".bashrc").symlink_to(outside)
    except OSError:
        pytest.skip("links unavailable")
    assert main(INSTALL) == 1 and outside.read_bytes() == b"safe"


def test_conflict_and_old_wrapper(home):
    profile = home / ".bashrc"
    profile.write_text("agy() { echo hello; }")
    assert main(INSTALL) == 1
    profile.write_text(setup.POSIX)
    assert main(INSTALL) == main(REMOVE) == 0
    assert profile.read_text() == setup.POSIX


def test_no_consent(home, monkeypatch):
    monkeypatch.setattr(setup, "confirm", lambda *a: False)
    assert main(["setup", "--shell", "bash"]) == 0
    assert not list(home.iterdir())


def test_missing_path(home, monkeypatch):
    monkeypatch.setattr(setup.shutil, "which", lambda name: None)
    assert main(INSTALL) == 1 and not list(home.iterdir())


def test_diagnose(monkeypatch):
    for state, code in [("enabled", 0), ("disabled", 1)]:
        proc = subprocess.CompletedProcess([], 0, f"- agy-relay ({state}, 0.1.2)")
        monkeypatch.setattr(subprocess, "run", lambda *a, **k: proc)
        assert setup.diagnose("agy") == code


def test_untrusted_manifest(home):
    assert main(INSTALL) == 0
    manifest = home / ".config/agy-relay/setup.json"
    data = json.loads(manifest.read_text())
    data["files"]["../../unexpected"] = data["files"]["profile"]
    manifest.write_text(json.dumps(data))
    assert main(REMOVE) == 1
    assert (home / ".bashrc").exists()


def test_default_shell_and_reinstall(home, monkeypatch):
    monkeypatch.setattr(setup, "detect_shell", lambda: "zsh")
    monkeypatch.delenv("ZDOTDIR", raising=False)
    assert main(["setup", "--yes", "--skip-auth"]) == 0
    assert (home / ".zshrc").is_file()
    assert main(INSTALL) == 1
    assert main(REMOVE) == 0
    assert not setup.resolve_plugin_target().exists()
    assert main(INSTALL) == main(REMOVE) == 0


def test_oauth_error_redacted(home, monkeypatch, capsys):
    client = home / "client.json"
    client.write_text("{}")

    def reject(*args, **kwargs):
        raise ValueError("fake-secret-for-test")

    monkeypatch.setattr(setup, "authenticate_google_drive", reject)
    assert main([*INSTALL[:-1], "--credentials", str(client)]) == 1
    output = capsys.readouterr()
    assert "fake-secret-for-test" not in output.out + output.err
    assert not (home / ".bashrc").exists()


def test_restore_after_missing_plugin(home):
    assert main(INSTALL) == 0
    setup.targets("bash")["plugin.json"].unlink()
    assert main(INSTALL) == 1
    assert main(REMOVE) == 0
    assert not (home / ".bashrc").exists()
