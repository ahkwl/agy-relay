import io
import sys
from pathlib import Path

import pytest

from agy_relay import onboarding
from agy_relay.config import approval_path, auto_sync_allowed, load_config
from agy_relay.hooks import handle_session_start_hook, handle_stop_hook


@pytest.fixture
def project(tmp_path, monkeypatch):
    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    for file in (".config/agy-relay/token.json", ".gemini/config/plugins/agy-relay/hooks.json"):
        target = home / file
        target.parent.mkdir(parents=True)
        target.write_text("{}")
    ws = home / "new project"
    ws.mkdir()
    return ws


def answer(monkeypatch, ws, text, retry=False):
    stream = io.StringIO(text)
    monkeypatch.setattr(sys, "stdin", stream)
    onboarding.offer(ws, retry=retry)
    return stream.tell()


def test_accept_once_and_dispatch(project, monkeypatch):
    assert answer(monkeypatch, project, "Y\n")
    config = load_config(project)
    assert config.project_name == project.name and config.backend == "google_drive"
    assert config.include_conversation and config.include_code and config.include_artifacts
    assert config.context_roots == [str(Path.home() / ".gemini" / name / "brain")
                                    for name in ("antigravity-cli", "antigravity")]
    assert auto_sync_allowed(project, config)
    assert not answer(monkeypatch, project, "n\n")
    calls = []
    monkeypatch.setattr("agy_relay.hooks.pull_handoff", lambda *a, **kw: calls.append("pull"))
    monkeypatch.setattr("agy_relay.hooks.push_handoff", lambda *a, **kw: calls.append("push"))
    for _ in range(2):
        handle_session_start_hook({"cwd": str(project)})
        handle_stop_hook({"cwd": str(project)})
        (project / ".agy-relay/config.json").write_text('{"project_name":"changed"}')
        assert not answer(monkeypatch, project, "y\n")
    assert calls == ["pull", "push"]
    assert not auto_sync_allowed(project, load_config(project))


@pytest.mark.parametrize("choice", ["n\n", "\n", "아니요\n"])
def test_decline_scoped_and_retry(project, monkeypatch, choice):
    assert answer(monkeypatch, project, choice)
    assert not answer(monkeypatch, project, "y\n")
    assert not list(project.iterdir()) and not approval_path(project).exists()
    second = project.parent / "another"
    second.mkdir()
    assert answer(monkeypatch, second, "n\n")
    assert answer(monkeypatch, project, "yes\n", retry=True)
    assert auto_sync_allowed(project, load_config(project))


@pytest.mark.parametrize("choice", ["", "maybe\n"])
def test_no_implicit_approval(project, monkeypatch, choice):
    answer(monkeypatch, project, choice)
    assert not list(project.iterdir()) and not approval_path(project).exists()
    assert answer(monkeypatch, project, "n\n")


def test_skip_existing_or_untrusted_config(project, monkeypatch):
    assert not answer(monkeypatch, Path.home(), "y\n")
    folder = project / ".agy-relay"
    folder.mkdir()
    path = folder / "config.json"
    path.write_text("untrusted")
    assert not answer(monkeypatch, project, "y\n", retry=True)
    assert path.read_text() == "untrusted" and not approval_path(project).exists()


def test_noninteractive(project, monkeypatch):
    monkeypatch.chdir(project)
    monkeypatch.setattr(sys, "argv", ["agy-relay-onboard"])
    stream = io.StringIO("yes\n")
    monkeypatch.setattr(sys, "stdin", stream)
    assert onboarding.main() == 0 and not stream.tell()
    assert not list(project.iterdir())


def test_concurrent_init(project, monkeypatch):
    class Race:
        def readline(self):
            (project / ".agy-relay").mkdir()
            return "yes\n"
    monkeypatch.setattr(sys, "stdin", Race())
    with pytest.raises(FileExistsError):
        onboarding.offer(project)
    assert not approval_path(project).exists()


def test_missing_prerequisites(project, monkeypatch):
    (Path.home() / ".config/agy-relay/token.json").unlink()
    assert not answer(monkeypatch, project, "y\n")
    assert not list(project.iterdir())
