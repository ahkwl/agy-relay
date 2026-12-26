"""User-level installation. Never read configuration from the current project."""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
from contextlib import suppress
from importlib.resources import files
from pathlib import Path

from agy_relay.config import check_install_path, private_write
from agy_relay.drive_sync import authenticate_google_drive
from agy_relay.plugin_installer import BUNDLE_RELATIVE_FILES, resolve_plugin_target

START = "# >>> agy-relay setup >>>"
END = "# <<< agy-relay setup <<<"
POSIX = """agy() {
    if [[ $- == *i* && $# == 0 && -t 0 && -t 1 && -t 2 ]]; then
        agy-relay-onboard || {
            if [[ $? == 130 ]]; then return 130; fi
        }
    fi
    command agy "$@"
}"""
POWERSHELL = """function global:agy {
    if ($args.Count -eq 0 -and !$MyInvocation.ExpectingInput -and
        ![Console]::IsInputRedirected -and ![Console]::IsOutputRedirected -and
        ![Console]::IsErrorRedirected) {
        & agy-relay-onboard
        if ($LASTEXITCODE -eq 130) { return }
    }
    $exe = (Get-Command agy -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
    if ($MyInvocation.ExpectingInput) { $input | & $exe @args }
    else { & $exe @args }
}"""
SHELLS = ("bash", "zsh", "pwsh", "powershell")


def detect_shell() -> str:
    # SHELL can still be the login shell after starting another shell.
    try:
        if os.name == "nt":
            import ctypes
            handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, os.getppid())
            if handle:
                try:
                    name = ctypes.create_unicode_buffer(32768)
                    size = ctypes.c_ulong(len(name))
                    if ctypes.windll.kernel32.QueryFullProcessImageNameW(handle, 0, name, ctypes.byref(size)):
                        parent = Path(name.value).stem.lower()
                        if parent in SHELLS:
                            return parent
                finally:
                    ctypes.windll.kernel32.CloseHandle(handle)
        else:
            parent = Path(f"/proc/{os.getppid()}/comm")
            name = (parent.read_text() if parent.exists() else subprocess.check_output(
                ["/bin/ps", "-p", str(os.getppid()), "-o", "comm="], text=True, timeout=3))
            shell = Path(name.strip()).name.lstrip("-")
            if shell in SHELLS:
                return shell
    except (OSError, subprocess.SubprocessError):
        pass
    shell = Path(os.environ.get("SHELL", "")).stem.lower()
    if shell in SHELLS:
        return shell
    if os.name == "nt":
        return "pwsh" if shutil.which("pwsh") else "powershell"
    raise ValueError("셸을 확인할 수 없습니다. --shell bash, zsh 또는 pwsh를 지정하세요.")


def profile(shell: str) -> Path:
    home = Path.home()
    if shell in ("bash", "zsh"):
        return home / (".bashrc" if shell == "bash" else ".zshrc")
    if shell not in ("pwsh", "powershell"):
        raise ValueError("지원하지 않는 셸입니다.")
    folder = "WindowsPowerShell" if shell == "powershell" else "PowerShell"
    base = home / "Documents" / folder if os.name == "nt" else home / ".config/powershell"
    return base / "Microsoft.PowerShell_profile.ps1"


def targets(shell: str) -> dict[str, Path]:
    root = resolve_plugin_target()
    return {"profile": profile(shell), **{n: root / n for n in BUNDLE_RELATIVE_FILES}}


def read(path: Path) -> bytes | None:
    check_install_path(Path.home(), path)
    if not path.exists():
        return None
    if not path.is_file():
        raise ValueError(f"일반 파일이 아닙니다: {path!r}")
    return path.read_bytes()


def profile_block(shell: str, old: bytes) -> bytes:
    if b"\0" in old:
        raise ValueError("셸 프로필을 UTF-8로 저장한 뒤 다시 실행하세요.")
    text = old.decode("utf-8-sig")
    if START in text or END in text:
        raise ValueError("기존 setup 블록의 백업을 확인하세요.")
    if re.search(r"(?im)^\s*(?:function\s+(?:global:)?agy\b|agy\s*\(\s*\)|alias\s+agy=|"
                 r"(?:set|new)-alias\s+(?:-name\s+)?agy\b)", text):
        if "agy-relay-onboard" in text and "command agy" in text:
            print("기존 수동 agy 함수를 유지합니다. uninstall에서도 유지됩니다.")
            return b""
        raise ValueError("기존 agy 함수 또는 별칭이 있습니다. 충돌을 먼저 해결하세요.")
    body = POSIX if shell in ("bash", "zsh") else POWERSHELL
    block = f"\n{START}\n{body}\n{END}\n"
    if b"\r\n" in old or (not old and os.name == "nt"):
        block = block.replace("\n", "\r\n")
    return block.encode()


def encode(value: bytes) -> str:
    return base64.b64encode(value).decode("ascii")


def decode(value: str) -> bytes:
    return base64.b64decode(value, validate=True)


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def plan(shell: str) -> tuple[dict, dict[str, bytes]]:
    records, changes = {}, {}
    dirs = set()
    for key, path in targets(shell).items():
        old = read(path)
        if key == "profile":
            new = (old or b"") + profile_block(shell, old or b"")
        else:
            new = files("agy_relay.plugin_bundle").joinpath(*key.split("/")).read_bytes()
        if new == old:
            continue
        for parent in path.parents:
            if parent == Path.home() or parent.exists():
                break
            dirs.add(parent.relative_to(Path.home()).as_posix())
        records[key] = {
            "before": None if old is None else encode(old),
            "mode": stat.S_IMODE(path.stat().st_mode) & 0o777 if old is not None else 0o600,
            "after": digest(new),
        }
        if key == "profile":
            records[key]["block"] = encode(new[len(old or b""):])
        changes[key] = new
    return {"version": 1, "shell": shell, "files": records, "dirs": sorted(dirs)}, changes


def write(path: Path, content: bytes | None, mode: int) -> None:
    check_install_path(Path.home(), path)
    if content is None:
        path.unlink(missing_ok=True)
    else:
        private_write(path, content)
        if os.name != "nt":
            path.chmod(mode & 0o777)


def restore(state: dict, *, verify: bool = False) -> None:
    """Preflight every file before changing any. Also works after interrupted setup."""
    paths = targets(state["shell"])
    pending = []
    for key, entry in state["files"].items():
        path = paths[key]
        now = read(path)
        old = None if entry["before"] is None else decode(entry["before"])
        mode = entry["mode"]
        if now == old and not verify:
            continue
        if now is not None and digest(now) == entry["after"]:
            result = old
        elif key == "profile" and now is not None and now.count(decode(entry["block"])) == 1:
            result = now.replace(decode(entry["block"]), b"", 1)
            mode = stat.S_IMODE(path.stat().st_mode)
        else:
            raise ValueError(f"설치 후 변경된 파일을 보존했습니다. 백업과 대조하세요: {path!r}")
        pending.append((path, now, result, mode))
    if not verify:
        for path, expected, result, mode in pending:
            if read(path) != expected:
                raise ValueError(f"복구 도중 파일이 변경됐습니다: {path!r}")
            write(path, result, mode)
        # Only remove directories that were absent before setup and remain empty.
        parents = {p for path in paths.values() for p in path.parents if p.is_relative_to(Path.home())}
        for parent in sorted(parents, key=lambda p: len(p.parts), reverse=True):
            if parent.relative_to(Path.home()).as_posix() in state["dirs"]:
                check_install_path(Path.home(), parent)
                with suppress(OSError):
                    parent.rmdir()


def confirm(args: argparse.Namespace, question: str) -> bool:
    if args.yes:
        return True
    if not sys.stdin.isatty():
        raise ValueError("비대화형 실행에는 --yes가 필요합니다.")
    return input(question + " [y/N] ").strip().casefold() in ("y", "yes", "예")


def login(args: argparse.Namespace) -> None:
    if args.skip_auth:
        print("Google Drive 인증을 건너뜁니다. 필요하면 agy-relay auth를 실행하세요.")
        return
    root = Path.home() / ".config/agy-relay"
    token = root / "token.json"
    check_install_path(Path.home(), token)
    creds = Path(args.credentials).expanduser() if args.credentials else root / "client_secret.json"
    if not args.credentials:
        check_install_path(Path.home(), creds)
    if not token.is_file() and not creds.is_file():
        print("Google Cloud에서 Drive API를 켜고 데스크톱 앱 OAuth JSON을 다운로드하세요.\n"
              "https://console.cloud.google.com/apis/credentials")
        if args.yes or not sys.stdin.isatty():
            raise ValueError("--credentials 경로 또는 --skip-auth를 지정하세요.")
        value = input("다운로드한 JSON 경로 (Enter로 취소): ").strip()
        if not value:
            raise ValueError("인증 취소")
        creds = Path(value).expanduser()
    try:
        authenticate_google_drive(creds, token, interactive=True)
    except Exception as exc:
        raise ValueError(f"Google Drive 인증 실패 ({type(exc).__name__}). OAuth 설정을 확인하세요.") from None
    print("Google Drive 인증 완료")


def diagnose(agy: str) -> int:
    try:
        proc = subprocess.run([agy, "plugin", "list"], cwd=Path.home(), capture_output=True,
                              encoding="utf-8", errors="replace", timeout=15)
        if proc.returncode == 0 and re.search(r"(?m)^\s*- agy-relay \(enabled[,)]", proc.stdout):
            print("전역 플러그인 활성화 확인.")
            if (Path.home() / ".config/agy-relay/token.json").is_file():
                print("새 터미널에서 프로젝트 루트로 이동해 agy를 실행하세요.")
            return 0
    except (OSError, subprocess.SubprocessError):
        pass
    print("플러그인 활성화를 확인하지 못했습니다. agy plugin list 및 Antigravity 플러그인 설정을 확인하세요.")
    return 1


def run(args: argparse.Namespace) -> int:
    try:
        return configure(args)
    except (KeyboardInterrupt, EOFError):
        print("설정을 취소했습니다.")
        return 130


def configure(args: argparse.Namespace) -> int:
    backup = Path.home() / ".config/agy-relay/setup.json"
    raw = read(backup)
    state = None
    if raw is not None:
        try:
            state = json.loads(raw)
            if (state["version"] != 1 or not isinstance(state["files"], dict)
                    or not isinstance(state["dirs"], list)):
                raise ValueError("지원하지 않는 백업입니다.")
            paths = targets(state["shell"])
            for key, entry in state["files"].items():
                if key not in paths or not isinstance(entry["mode"], int) or not isinstance(entry["after"], str):
                    raise ValueError("잘못된 백업 항목입니다.")
                if entry["before"] is not None:
                    decode(entry["before"])
                if key == "profile" and not decode(entry["block"]):
                    raise ValueError("잘못된 프로필 백업입니다.")
            if args.command == "setup":
                restore(state, verify=True)
        except (KeyError, TypeError, AttributeError) as exc:
            raise ValueError("설정 백업이 손상됐습니다.") from exc
    if args.command == "uninstall":
        if state is None:
            print("setup으로 설치한 항목이 없습니다.")
            return 0
        print(f"복구 대상: {str(profile(state['shell']))!r}, 전역 플러그인. 인증·프로젝트·패키지는 유지합니다.")
        if confirm(args, "setup 변경을 복구할까요?"):
            restore(state)
            backup.unlink()
            print("복구 완료. 새 터미널을 여세요.")
        return 0

    shell = args.shell or detect_shell()
    if state and shell != state["shell"]:
        raise ValueError("다른 셸을 설정하려면 먼저 agy-relay uninstall을 실행하세요.")
    paths = {name: shutil.which(name) for name in ("agy", "agy-relay", "agy-relay-onboard")}
    for name, path in paths.items():
        print(f"{name}: {path!r}")
    if not all(paths.values()):
        raise ValueError("Antigravity CLI 설치와 PATH를 확인하세요. pipx ensurepath 또는 가상환경 활성화가 필요할 수 있습니다.")
    print(f"셸: {shell}, 프로필: {str(profile(shell))!r}, 플러그인: {str(resolve_plugin_target())!r}")
    if shell == "zsh" and os.environ.get("ZDOTDIR") and Path(os.environ["ZDOTDIR"]).resolve() != Path.home().resolve():
        raise ValueError("사용자 지정 ZDOTDIR은 자동 설정할 수 없습니다. 기본 홈 프로필을 사용하세요.")
    if state is None:
        state, changes = plan(shell)
        print(f"백업: {str(backup)!r}. 기존 플러그인의 같은 이름 파일을 교체합니다. 프로젝트 승인은 별도입니다.")
    else:
        print("기존 setup 설정을 유지합니다.")
        changes = {}
    if not confirm(args, "초기 설정을 진행할까요?"):
        return 0
    login(args)
    if changes:
        check_install_path(Path.home(), backup)
        backup.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        # Exclusive creation prevents a second setup from replacing the only backup.
        fd = os.open(backup, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                json.dump(state, stream)
                stream.flush()
                os.fsync(stream.fileno())
            for key, path in targets(shell).items():
                if key in changes:
                    entry = state["files"][key]
                    old = None if entry["before"] is None else decode(entry["before"])
                    if read(path) != old:
                        raise ValueError(f"설치 도중 파일이 변경됐습니다: {path!r}")
                    write(path, changes[key], entry["mode"])
        except BaseException:
            restore(state)
            backup.unlink()
            raise
    return diagnose(str(Path(paths["agy"]).absolute()))


def register(sub) -> None:
    setup = sub.add_parser("setup", help="전역 플러그인, Google Drive 인증과 셸 연동 설정")
    setup.add_argument("--shell", choices=SHELLS, help="자동 감지 대신 셸 지정")
    setup.add_argument("--credentials", help="Google 데스크톱 앱 OAuth JSON 경로")
    setup.add_argument("--skip-auth", action="store_true", help="Google 인증을 나중에 진행")
    for parser in (setup, sub.add_parser("uninstall", help="setup이 변경한 파일 복구")):
        parser.add_argument("--yes", action="store_true", help="설정 변경 확인 생략 (프로젝트 자동 전송 승인은 별도)")
        parser.set_defaults(func=run)
