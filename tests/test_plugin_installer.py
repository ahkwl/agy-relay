"""패키지 내장 Antigravity 플러그인 설치기 테스트."""

import json
from pathlib import Path

from agy_relay.cli import main as cli_main
from agy_relay.plugin_installer import BUNDLE_RELATIVE_FILES, install_plugin_bundle


def test_install_plugin_bundle_to_custom_target(tmp_path: Path) -> None:
    target = tmp_path / "plugins" / "agy-relay"
    dest_root, copied = install_plugin_bundle(target_dir=target)

    assert dest_root == target.resolve()
    assert len(copied) == len(BUNDLE_RELATIVE_FILES)
    for rel in BUNDLE_RELATIVE_FILES:
        assert (dest_root / rel).is_file()

    manifest = json.loads((dest_root / "plugin.json").read_text(encoding="utf-8"))
    assert manifest["name"] == "agy-relay"
    assert manifest["displayName"] == "AGY Relay"
    assert len(manifest["suggestedPrompts"]) == 3


def test_cli_install_plugin_workspace_scope(tmp_path: Path) -> None:
    ws = tmp_path / "sample_ws"
    ws.mkdir()
    rc = cli_main(["install-plugin", "--scope", "workspace", "--workspace", str(ws)])
    assert rc == 0

    installed_dir = ws / ".agents" / "plugins" / "agy-relay"
    assert (installed_dir / "plugin.json").is_file()
    assert (installed_dir / "skills" / "agy-relay" / "SKILL.md").is_file()
    assert (installed_dir / "hooks.json").is_file()
    assert (installed_dir / "assets" / "logo.svg").is_file()
