"""collector 및 compactor 모듈 통합 테스트."""

import json
import subprocess
from pathlib import Path

from agy_relay.collector import collect_context
from agy_relay.compactor import build_handoff_bundle
from agy_relay.models import RelayConfig


def _init_git_repo(repo: Path) -> None:
    subprocess.run(["git", "init"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "Tester"], cwd=repo, check=True)
    (repo / "app.py").write_text("print('hello')\n", encoding="utf-8")
    subprocess.run(["git", "add", "app.py"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-m", "initial commit"], cwd=repo, check=True, capture_output=True)


def test_collect_and_compact_git_transcript_and_artifacts(tmp_path: Path) -> None:
    _init_git_repo(tmp_path)

    # 정상 코드 수정 + 시크릿 포함 파일 생성
    fake_key = "AIza" + "9" * 35
    (tmp_path / "app.py").write_text(f"API = '{fake_key}'\nprint('updated')\n", encoding="utf-8")
    (tmp_path / ".env").write_text(f"GEMINI_API_KEY={fake_key}\n", encoding="utf-8")

    # 모의 Antigravity 트랜스크립트 및 아티팩트 생성
    transcript = tmp_path / "transcript.jsonl"
    records = [
        {"type": "user_input", "text": "로그인 모듈을 구현해줘", "timestamp": "2026-12-24T07:00:00Z"},
        {"type": "generic", "text": "Command exited with code 0\n" + "log " * 100},
        {"type": "planner_response", "content": f"키 {fake_key} 대신 환경변수를 쓰도록 수정했습니다."},
    ]
    transcript.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in records) + "\n", encoding="utf-8")

    art_dir = tmp_path / "artifacts"
    art_dir.mkdir()
    (art_dir / "plan.md").write_text("# 구현 계획\n- 1단계 완료\n- 2단계 진행 중\n", encoding="utf-8")

    config = RelayConfig(project_name="demo-proj", backend="local_mirror", include_code=True,
                         include_conversation=True, include_artifacts=True)
    ctx = collect_context(
        tmp_path,
        config,
        source_tool="antigravity-hook",
        model_name="gemini-4-neon",
        termination_reason="MAX_TOKEN_BUDGET_EXCEEDED",
        last_user_input="2단계 테스트 작성해줘",
        transcript_path=transcript,
        artifact_dir=art_dir,
    )

    assert ctx.git.is_git_repo
    assert all(".env" not in line for line in ctx.git.status_lines)
    assert any(s.relative_path == "app.py" for s in ctx.file_snippets)
    assert ctx.redaction_count >= 2
    assert len(ctx.recent_turns) == 3
    assert [t.role for t in ctx.recent_turns] == ["user", "tool:generic", "assistant"]
    assert len(ctx.recent_turns[1].text) <= 180
    assert len(ctx.artifacts) == 1

    bundle = build_handoff_bundle(ctx, config)
    assert fake_key not in bundle.handoff_markdown
    assert fake_key not in bundle.context_bundle_markdown
    assert "[REDACTED:GOOGLE_API_KEY]" in bundle.handoff_markdown
    assert "demo-proj" in bundle.handoff_markdown
    assert "MAX_TOKEN_BUDGET_EXCEEDED" in bundle.handoff_markdown
    assert bundle.snapshot_name.endswith("_max_token_budget_exceeded.md")

    parsed_state = json.loads(bundle.state_json)
    assert parsed_state["project_name"] == "demo-proj"
    assert parsed_state["content_hash"] == bundle.content_hash


def test_compactor_respects_budget_limit(tmp_path: Path) -> None:
    (tmp_path / "big.txt").write_text("x" * 5000, encoding="utf-8")
    config = RelayConfig(
        project_name="budget-test",
        backend="local_mirror",
        max_handoff_chars=600,
        max_bundle_chars=500,
    )
    ctx = collect_context(tmp_path, config, manual_note="A" * 2000)
    bundle = build_handoff_bundle(ctx, config)
    assert len(bundle.handoff_markdown) <= 600
    assert len(bundle.context_bundle_markdown) <= 500
