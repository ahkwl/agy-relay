"""패키지에 동봉된 Antigravity 플러그인 번들을 전역 또는 워크스페이스에 설치합니다."""

from __future__ import annotations

from importlib import resources
from pathlib import Path

from agy_relay.config import check_install_path, private_write

PLUGIN_DIR_NAME = "agy-relay"

BUNDLE_RELATIVE_FILES: tuple[str, ...] = (
    "plugin.json",
    "README.md",
    "hooks.json",
    "assets/logo.svg",
    "skills/agy-relay/SKILL.md",
)


def resolve_plugin_target(
    *,
    scope: str = "global",
    workspace: Path | None = None,
    target_dir: Path | None = None,
) -> Path:
    """설치 대상 플러그인 디렉토리 경로를 계산합니다."""
    if target_dir is not None:
        return target_dir.expanduser().absolute()
    if scope == "workspace":
        base = (workspace or Path.cwd()).resolve()
        return base / ".agents" / "plugins" / PLUGIN_DIR_NAME
    if scope == "global":
        return Path.home() / ".gemini" / "config" / "plugins" / PLUGIN_DIR_NAME
    raise ValueError(f"지원하지 않는 scope입니다: {scope}")


def install_plugin_bundle(
    *,
    scope: str = "global",
    workspace: Path | None = None,
    target_dir: Path | None = None,
) -> tuple[Path, list[Path]]:
    """패키지 내장 플러그인 번들을 대상 경로에 설치하고 (설치 경로, 복사된 파일 목록)을 반환합니다."""
    dest_root = resolve_plugin_target(scope=scope, workspace=workspace, target_dir=target_dir)
    bundle_root = resources.files("agy_relay.plugin_bundle")

    if target_dir is not None:
        anchor = dest_root.parent.resolve()
        if dest_root.parent.is_symlink():
            raise ValueError(f"설치 상위 폴더가 심볼릭 링크입니다: {str(dest_root.parent)!r}")
        dest_root = anchor / dest_root.name
    elif scope == "workspace":
        anchor = (workspace or Path.cwd()).resolve()
    else:
        anchor = Path.home()
    for rel_path in BUNDLE_RELATIVE_FILES:
        check_install_path(anchor, dest_root / rel_path)

    copied: list[Path] = []
    for rel_path in BUNDLE_RELATIVE_FILES:
        src_node = bundle_root
        for part in rel_path.split("/"):
            src_node = src_node.joinpath(part)
        content = src_node.read_bytes()

        dest_file = dest_root / rel_path
        private_write(dest_file, content)
        copied.append(dest_file)

    return dest_root, copied
